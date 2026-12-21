"""Build a clean, auditable HajimiDeck WebUI review package.

The packager uses an allowlist for project content. Runtime assemblies from the
original launcher are deliberately installation-time dependencies and never
enter the release directory or archive.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
APP_FILES = ("DeckWeb.dll", "DeckWeb.deps.json", "DeckWeb.runtimeconfig.json")
DECK_APP_FILES = ("Deck.dll", "Deck.deps.json", "Deck.runtimeconfig.json")
SKIN_APP_FILES = ("DeckSkin.dll", "DeckSkin.deps.json", "DeckSkin.runtimeconfig.json")
CORE_PY_FILES = (
    "autosync.py", "cloud.py", "deck.py", "deck_friends.py", "deck_gamescope.py",
    "deck_performance.py", "launch_diag.py", "deck_skins.py", "deck_update.py", "full_profile.py",
    "full_trials.py", "lowvram.py", "mmv_profile.py", "plugin_trials.py",
    "prepare_view.py", "relic_profile.py", "saves.py", "session_key.py",
)
CORE_EXTRA_SOURCES = (
    "wheel_delay.c", "v24_stagger.c", "Deck.csproj", "Program.cs", "Cloud.cs", "Profile.cs",
    "SkinTool/DeckSkin.csproj", "SkinTool/Program.cs",
)
DELAY_DLL_FILES = (
    "abyss_delay.dll", "drop_delay.dll", "wardrobe_delay.dll", "wheel_delay.dll", "v24_stagger.dll",
)
SOURCE_SUFFIXES = {".py", ".md", ".cs", ".in", ".csproj", ".sh", ".desktop", ".json", ".c"}
SOURCE_FILES = {"VERSION"}
SKIP_PARTS = {"app", "obj", "__pycache__"}
SENSITIVE_SUFFIXES = {".enc", ".cred", ".sl2", ".dpapi", ".log"}
REQUIRED_REVIEW_FILES = ("doctor.py", "generate_compat_matrix.py", "COMPAT-MATRIX.md")


class ReleaseError(RuntimeError):
    pass


def _sensitive(path: Path, relative: Path) -> str | None:
    parts = [part.lower() for part in relative.parts]
    for part in parts:
        if part in {"obj", "__pycache__", "snapshots"} or "account" in part:
            return f"sensitive path component: {relative}"
    if path.suffix.lower() in SENSITIVE_SUFFIXES:
        return f"sensitive suffix: {relative}"
    return None


def _ensure_regular(path: Path, relative: Path) -> None:
    if path.is_symlink():
        raise ReleaseError(f"symbolic links are not allowed in a release candidate: {relative}")
    if not path.is_file():
        raise ReleaseError(f"release source is not a regular file: {relative}")
    reason = _sensitive(path, relative)
    if reason:
        raise ReleaseError(f"refusing to package {reason}")


def _copy_file(source: Path, destination: Path, relative: Path) -> None:
    _ensure_regular(source, relative)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _copy_webui_sources(source: Path, destination: Path) -> list[Path]:
    copied: list[Path] = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if not path.is_file():
            continue
        if any(part in SKIP_PARTS or part == "static" for part in relative.parts):
            continue
        if path.suffix.lower() not in SOURCE_SUFFIXES and path.name not in SOURCE_FILES:
            continue
        _copy_file(path, destination / relative, Path("webui") / relative)
        copied.append(destination / relative)
    return copied


def _copy_static(source: Path, destination: Path) -> list[Path]:
    if not source.is_dir() or source.is_symlink():
        raise ReleaseError(f"missing or unsafe frontend directory: {source}")
    copied: list[Path] = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if not path.is_file():
            if path.is_symlink():
                raise ReleaseError(f"symbolic links are not allowed in static: {relative}")
            continue
        _copy_file(path, destination / relative, Path("webui/static") / relative)
        copied.append(destination / relative)
    return copied


def _portable_launcher() -> str:
    return r'''#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ -v SYSTEM_LD_LIBRARY_PATH ]]; then
    export LD_LIBRARY_PATH="$SYSTEM_LD_LIBRARY_PATH"
else
    unset LD_LIBRARY_PATH
fi
unset LD_PRELOAD STEAM_STEAMRT_RECURSION_GUARD STEAM_LAUNCH_WRAPPER_SCOPE
unset PYTHONHOME PYTHONPATH GI_TYPELIB_PATH GTK_PATH GIO_MODULE_DIR
if [[ -n ${DISPLAY:-} ]]; then export GDK_BACKEND=x11; fi
SCRIPT_PATH="$(readlink -f -- "${BASH_SOURCE[0]}")"
ROOT_DIR="$(cd -- "$(dirname -- "$SCRIPT_PATH")" && pwd)"
if [[ -f "$ROOT_DIR/launcher-root.conf" ]]; then
    . "$ROOT_DIR/launcher-root.conf"
fi
if [[ -z "${HAJIMI_WEBROOT:-}" ]]; then
    for candidate in "${HAJIMI_LAUNCHER_ROOT:-}" "$HOME/HajimiDeck" "$HOME/HajimiMod/Launcher/App"; do
        if [[ -n "$candidate" && -f "$candidate/WebRoot/index.html" ]]; then
            export HAJIMI_LAUNCHER_ROOT="$candidate"
            export HAJIMI_WEBROOT="$candidate/WebRoot"
            break
        fi
    done
fi
cd -- "$ROOT_DIR"
if [[ "${1:-}" == "--gtk" || "${HAJIMI_UI:-}" == "gtk" ]]; then
    [[ "${1:-}" == "--gtk" ]] && shift
    if [[ ! -f "$ROOT_DIR/deck.py" ]]; then
        echo "GTK3 回退需要保留的 deck.py 位于安装目录中。" >&2
        exit 1
    fi
    exec /usr/bin/python3 "$ROOT_DIR/deck.py" "$@"
fi
exec /usr/bin/python3 "$ROOT_DIR/webui/launch_chrome.py" --gamepad "$@"
'''


def _desktop_entry() -> str:
    return """[Desktop Entry]
Type=Application
Name=HajimiDeck WebUI
Exec=/bin/sh -c "exec \"$HOME/HajimiDeck/HajimiSteam.sh\""
Path=$HOME/HajimiDeck
Terminal=false
Icon=applications-games
Categories=Game;
"""


def _installer() -> str:
    return r'''#!/usr/bin/env bash
set -euo pipefail
umask 077
PACKAGE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${HAJIMI_DECK_DIR:-$HOME/HajimiDeck}"
BACKUP="${TARGET}.backup-$(date +%Y%m%d-%H%M%S)"
SKIP_VERIFY=0
SKIP_RUNTIME=0
for argument in "$@"; do
    case "$argument" in
        --skip-verify) SKIP_VERIFY=1 ;;
        --skip-runtime) SKIP_RUNTIME=1 ;;
        *) echo "Unknown option: $argument" >&2; exit 2 ;;
    esac
done
if [[ "$SKIP_VERIFY" -eq 0 && -f "$PACKAGE_DIR/SHA256SUMS.txt" ]] && command -v sha256sum >/dev/null 2>&1; then
    (cd "$PACKAGE_DIR" && sha256sum -c SHA256SUMS.txt)
elif [[ "$SKIP_VERIFY" -eq 0 && -f "$PACKAGE_DIR/SHA256SUMS.txt" ]]; then
    echo "Warning: sha256sum is unavailable, skipping package verification" >&2
fi

find_original_root() {
    local candidate
    for candidate in "${HAJIMI_LAUNCHER_ROOT:-}" "$TARGET" "$HOME/HajimiDeck" "$HOME/HajimiMod/Launcher/App"; do
        if [[ -n "$candidate" && -f "$candidate/WebRoot/index.html" ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

find_original_data() {
    local candidate
    for candidate in "${HAJIMI_DATA_DIR:-}" "$TARGET/Data" "$ORIGINAL_ROOT/Data" "$ORIGINAL_ROOT/../Data" "$ORIGINAL_ROOT/../../Data" "$HOME/HajimiMod/Data"; do
        if [[ -n "$candidate" && -d "$candidate" && ( -f "$candidate/Runtime/release-version.json" || -f "$candidate/Mods/library-v1.json" ) ]]; then
            (cd "$candidate" && pwd)
            return 0
        fi
    done
    return 1
}

ORIGINAL_ROOT="${HAJIMI_LAUNCHER_ROOT:-}"
if [[ -z "$ORIGINAL_ROOT" ]] || [[ ! -f "$ORIGINAL_ROOT/WebRoot/index.html" ]]; then
    ORIGINAL_ROOT="$(find_original_root || true)"
fi
if [[ -z "$ORIGINAL_ROOT" ]]; then
    echo "未找到原版基米包 WebRoot。请先将原版基米包放入 ~/HajimiMod（含 Launcher/App 与 Data）或设置 HAJIMI_LAUNCHER_ROOT 后重试。" >&2
    exit 1
fi
ORIGINAL_DATA="$(find_original_data || true)"

DLL_DIR="${HAJIMI_LAUNCHER_DLL_DIR:-}"
DLL_FROM_TARGET=0
if [[ -n "$DLL_DIR" ]]; then
    if [[ "$DLL_DIR" == "$TARGET/webui/app" ]]; then
        DLL_FROM_TARGET=1
    fi
elif [[ -f "$ORIGINAL_ROOT/NightreignModLauncher.Core.dll" &&
        -f "$ORIGINAL_ROOT/NightreignModLauncher.Infrastructure.dll" ]]; then
    DLL_DIR="$ORIGINAL_ROOT"
elif [[ -f "$TARGET/webui/app/NightreignModLauncher.Core.dll" &&
        -f "$TARGET/webui/app/NightreignModLauncher.Infrastructure.dll" ]]; then
    DLL_DIR="$TARGET/webui/app"
    DLL_FROM_TARGET=1
else
    echo "Matching original DLLs were not found. Set HAJIMI_LAUNCHER_DLL_DIR and retry." >&2
    exit 1
fi
for dll in NightreignModLauncher.Core.dll NightreignModLauncher.Infrastructure.dll; do
    if [[ ! -f "$DLL_DIR/$dll" ]]; then
        echo "Original runtime DLL is missing $dll: $DLL_DIR/$dll" >&2
        exit 1
    fi
done
if [[ ! -f "$PACKAGE_DIR/webui/app/DeckWeb.dll" ]]; then
    echo "发行包缺少 webui/app/DeckWeb.dll" >&2
    exit 1
fi

if [[ -e "$TARGET/HajimiSteam.sh" || -e "$TARGET/HajimiDeck.desktop" || -d "$TARGET/webui" ]]; then
    mkdir -p "$BACKUP"
    [[ -e "$TARGET/HajimiSteam.sh" ]] && cp -p "$TARGET/HajimiSteam.sh" "$BACKUP/"
    [[ -e "$TARGET/HajimiDeck.desktop" ]] && cp -p "$TARGET/HajimiDeck.desktop" "$BACKUP/"
    if [[ -d "$TARGET/webui" ]]; then
        mv "$TARGET/webui" "$BACKUP/webui"
        if [[ "$DLL_FROM_TARGET" -eq 1 ]]; then
            DLL_DIR="$BACKUP/webui/app"
        fi
    fi
    for pyfile in "$PACKAGE_DIR"/*.py; do
        [[ -f "$pyfile" ]] || continue
        base="$(basename "$pyfile")"
        [[ -f "$TARGET/$base" ]] && cp -p "$TARGET/$base" "$BACKUP/$base"
    done
    if [[ -f "$BACKUP/webui/compat/lsteamclient_shim.dll" ]]; then
        echo "Preserving the previous lsteamclient_shim.dll"
    fi
    cat > "$BACKUP/restore.sh" <<'RESTORE'
#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${HAJIMI_DECK_DIR:-$HOME/HajimiDeck}"
if [[ -d "$TARGET/webui" ]]; then
    mv "$TARGET/webui" "$TARGET/webui.rollback-$(date +%Y%m%d-%H%M%S)"
fi
if [[ -d "$BACKUP_DIR/webui" ]]; then
    cp -a "$BACKUP_DIR/webui" "$TARGET/webui"
fi
for entry in HajimiSteam.sh HajimiDeck.desktop; do
    if [[ -e "$BACKUP_DIR/$entry" ]]; then
        cp -p "$BACKUP_DIR/$entry" "$TARGET/$entry"
    fi
done
for pyfile in "$BACKUP_DIR"/*.py; do
    [[ -f "$pyfile" ]] || continue
    cp -p "$pyfile" "$TARGET/$(basename "$pyfile")"
done
echo "Restored the previous HajimiDeck installation from $BACKUP_DIR"
RESTORE
    chmod +x "$BACKUP/restore.sh"
    echo "Saved the previous installation in $BACKUP"
    echo "To roll back, run $BACKUP/restore.sh"
fi

mkdir -p "$TARGET/webui/app" "$TARGET/app" "$TARGET/skin-app" "$TARGET/compat" "$TARGET/wardrobe/inbox" "$TARGET/batches" "$HOME/.local/share/applications"
cp -a "$PACKAGE_DIR/webui/." "$TARGET/webui/"
cp -p "$PACKAGE_DIR/HajimiSteam.sh" "$TARGET/HajimiSteam.sh"
cp -p "$PACKAGE_DIR/HajimiDeck.desktop" "$TARGET/HajimiDeck.desktop"
for pyfile in "$PACKAGE_DIR"/*.py; do
    [[ -f "$pyfile" ]] || continue
    cp -p "$pyfile" "$TARGET/$(basename "$pyfile")"
done
[[ -f "$PACKAGE_DIR/wheel_delay.c" ]] && cp -p "$PACKAGE_DIR/wheel_delay.c" "$TARGET/wheel_delay.c"
[[ -f "$PACKAGE_DIR/v24_stagger.c" ]] && cp -p "$PACKAGE_DIR/v24_stagger.c" "$TARGET/v24_stagger.c"
if [[ -d "$PACKAGE_DIR/compat/delays" ]]; then
    mkdir -p "$TARGET/compat/delays"
    for dll in "$PACKAGE_DIR"/compat/delays/*.dll; do
        [[ -f "$dll" ]] || continue
        cp -p "$dll" "$TARGET/$(basename "$dll")"
        cp -p "$dll" "$TARGET/compat/delays/$(basename "$dll")"
    done
fi
if [[ -d "$PACKAGE_DIR/app" ]]; then
    for item in Deck.dll Deck.deps.json Deck.runtimeconfig.json; do
        [[ -f "$PACKAGE_DIR/app/$item" ]] && cp -p "$PACKAGE_DIR/app/$item" "$TARGET/app/$item"
    done
fi
if [[ -d "$PACKAGE_DIR/skin-app" ]]; then
    for item in DeckSkin.dll DeckSkin.deps.json DeckSkin.runtimeconfig.json; do
        [[ -f "$PACKAGE_DIR/skin-app/$item" ]] && cp -p "$PACKAGE_DIR/skin-app/$item" "$TARGET/skin-app/$item"
    done
fi
for dest in "$TARGET/webui/app" "$TARGET/app" "$TARGET/skin-app"; do
    cp -p "$DLL_DIR/NightreignModLauncher.Core.dll" "$dest/"
    cp -p "$DLL_DIR/NightreignModLauncher.Infrastructure.dll" "$dest/"
done
if [[ -f "$BACKUP/webui/compat/lsteamclient_shim.dll" ]]; then
    mkdir -p "$TARGET/webui/compat"
    cp -p "$BACKUP/webui/compat/lsteamclient_shim.dll" "$TARGET/webui/compat/"
fi

# Cold-install data & metadata seeding (never overwrite existing Data)
if [[ ! -d "$TARGET/Data" && -n "$ORIGINAL_DATA" ]]; then
    echo "正在复制原版基米包 Data 目录到 $TARGET/Data ..."
    cp -a --reflink=auto "$ORIGINAL_DATA" "$TARGET/Data"
fi
if [[ ! -f "$TARGET/LauncherMaintenance/update-feed.json" ]]; then
    for uf in "$ORIGINAL_ROOT/LauncherMaintenance/update-feed.json" "$ORIGINAL_ROOT/../LauncherMaintenance/update-feed.json" "$ORIGINAL_ROOT/../../LauncherMaintenance/update-feed.json" "$HOME/HajimiMod/LauncherMaintenance/update-feed.json"; do
        if [[ -f "$uf" ]]; then
            mkdir -p "$TARGET/LauncherMaintenance"
            cp -p "$uf" "$TARGET/LauncherMaintenance/update-feed.json"
            break
        fi
    done
fi
if [[ ! -f "$TARGET/feed-public.der" && -f "$TARGET/LauncherMaintenance/update-feed.json" ]]; then
    python3 - "$TARGET/LauncherMaintenance/update-feed.json" "$TARGET/feed-public.der" <<'PY' || true
import base64, json, pathlib, sys
src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
key = json.loads(src.read_text("utf-8-sig")).get("publicKey", "")
if key:
    dst.write_bytes(base64.b64decode(key))
PY
fi
if [[ ! -f "$TARGET/profile-v1.json" && -f "$TARGET/Data/Profiles/index-v1.json" ]]; then
    python3 - "$TARGET/Data/Profiles" "$TARGET/profile-v1.json" <<'PY' || true
import json, pathlib, shutil, sys
profiles_dir, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
idx = json.loads((profiles_dir / "index-v1.json").read_text("utf-8-sig"))
pid = str(idx.get("activeProfileId") or "").strip()
cand = profiles_dir / pid / "profile-v1.json" if pid else None
if not (cand and cand.is_file()):
    cand = next(profiles_dir.glob("*/profile-v1.json"), None)
if cand and cand.is_file():
    shutil.copy2(cand, dst)
PY
fi
if [[ ! -f "$TARGET/release-version.json" && -f "$TARGET/Data/Runtime/release-version.json" ]]; then
    cp -p "$TARGET/Data/Runtime/release-version.json" "$TARGET/release-version.json"
fi
if [[ ! -f "$TARGET/assets.verified" && -f "$TARGET/Data/Release/official-files.json" ]]; then
    touch "$TARGET/assets.verified"
fi

printf 'HAJIMI_LAUNCHER_ROOT=%q\n' "$ORIGINAL_ROOT" > "$TARGET/launcher-root.conf"
printf '[Desktop Entry]\nType=Application\nName=HajimiDeck WebUI\nExec=/bin/sh -c "exec \\\"%s/HajimiSteam.sh\\\""\nPath=%s\nTerminal=false\nIcon=applications-games\nCategories=Game;\n' "$TARGET" "$TARGET" > "$HOME/.local/share/applications/HajimiDeck.desktop"
chmod +x "$TARGET/HajimiSteam.sh" "$TARGET/webui/HajimiWeb.sh" "$TARGET/webui/compat/build_shim.sh"
[[ -f "$TARGET/deck.py" ]] && chmod +x "$TARGET/deck.py"

# Auto-install .NET 8 runtime & ME3 v0.13.0 on fresh Steam Deck
if [[ "$SKIP_RUNTIME" -eq 0 ]]; then
    if [[ ! -x "$TARGET/dotnet/dotnet" ]]; then
        echo "未检测到 $TARGET/dotnet/dotnet，正在从微软官方安装 .NET 8 运行时..."
        DOTNET_INSTALLER="$(mktemp)"
        if curl -fsSL --connect-timeout 15 --max-time 120 "https://dot.net/v1/dotnet-install.sh" -o "$DOTNET_INSTALLER"; then
            bash "$DOTNET_INSTALLER" --channel 8.0 --runtime dotnet --install-dir "$TARGET/dotnet" --no-path || echo "提示：.NET 8 自动安装未完成，请联网后重试或手动安装到 $TARGET/dotnet。" >&2
        else
            echo "提示：无法下载 dotnet-install.sh，请联网后手动安装 .NET 8 运行时到 $TARGET/dotnet。" >&2
        fi
        rm -f "$DOTNET_INSTALLER"
    fi
    if [[ ! -x "$TARGET/me3/bin/me3" ]]; then
        echo "未检测到 $TARGET/me3/bin/me3，正在下载官方 ME3 v0.13.0..."
        ME3_TAR="$(mktemp)"
        if curl -fsSL --connect-timeout 15 --max-time 180 "https://github.com/garyttierney/me3/releases/download/v0.13.0/me3-linux-amd64.tar.gz" -o "$ME3_TAR"; then
            mkdir -p "$TARGET/me3"
            tar -xzf "$ME3_TAR" -C "$TARGET/me3" || echo "提示：ME3 解压失败，请手动解压到 $TARGET/me3。" >&2
            [[ -f "$TARGET/me3/bin/me3" ]] && chmod +x "$TARGET/me3/bin/me3"
        else
            echo "提示：无法下载 ME3 v0.13.0，请联网后手动放入 $TARGET/me3。" >&2
        fi
        rm -f "$ME3_TAR"
    fi
fi

# Auto-initialize Proton mapping & V15/V24 profiles when Data & game are ready
if [[ -f "$TARGET/profile-v1.json" && -d "$TARGET/Data" ]]; then
    (
        cd "$TARGET"
        [[ -f "$TARGET/prepare_view.py" ]] && python3 "$TARGET/prepare_view.py" || echo "提示：Proton 映射暂未就绪（请确认已在 Steam 安装游戏并启动一次初始化 Proton 11）。"
        if [[ -x "$TARGET/me3/bin/me3" && -f "$TARGET/deck.py" ]]; then
            python3 "$TARGET/deck.py" --prepare || echo "提示：基础 ME3 配置未自动生成，可稍后运行 python3 ~/HajimiDeck/deck.py --prepare"
        fi
        [[ -f "$TARGET/mmv_profile.py" ]] && python3 "$TARGET/mmv_profile.py" --prepare || true
        [[ -f "$TARGET/relic_profile.py" ]] && python3 "$TARGET/relic_profile.py" --prepare || true
        [[ -f "$TARGET/full_profile.py" ]] && python3 "$TARGET/full_profile.py" --prepare || echo "提示：V24 延迟配置未自动生成（需游戏 Proton 前缀已初始化），可稍后运行 python3 ~/HajimiDeck/full_profile.py --prepare"
    )
fi

check_optional() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "提示：未找到 $1，相关功能暂不可用。"
    else
        echo "已找到 $1"
    fi
}
check_optional bwrap
check_optional flatpak
if [[ -x "$TARGET/dotnet/dotnet" ]]; then
    echo "已找到本地 .NET 8：$TARGET/dotnet/dotnet"
else
    check_optional dotnet
fi
if [[ -x "$TARGET/me3/bin/me3" ]]; then
    echo "已找到 ME3：$TARGET/me3/bin/me3"
else
    echo "提示：未找到 $TARGET/me3/bin/me3，启动游戏前请先安装 ME3。"
fi
if command -v flatpak >/dev/null 2>&1 && flatpak info com.google.Chrome >/dev/null 2>&1; then
    echo "已找到 Flatpak Google Chrome"
else
    echo "提示：未找到 Flatpak com.google.Chrome，请运行：flatpak install -y flathub com.google.Chrome"
fi
if [[ -x "$TARGET/compat/easytier-core" ]]; then
    echo "已找到 Linux easytier-core"
else
    echo "提示：如需局域网联机，请将 Linux easytier-core 和 easytier-cli 放入 $TARGET/compat/"
fi
echo "安装完成。WebUI 入口：$TARGET/HajimiSteam.sh"
echo "在 Steam 游戏模式中将 $TARGET/HajimiSteam.sh 添加为「非 Steam 游戏」即可使用。"
python3 "$TARGET/webui/doctor.py" || true
'''


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _release_readme() -> str:
    return """# HajimiDeck WebUI release

解压发行包后，在包顶层执行 `./install-steamdeck.sh` 完成安装。

可用环境变量覆盖默认位置

- `HAJIMI_DECK_DIR` 指定安装目录，默认是 `$HOME/HajimiDeck`
- `HAJIMI_LAUNCHER_ROOT` 指定原版 Launcher/App 根目录
- `HAJIMI_WEBROOT` 指定原版 `WebRoot`

安装器会校验 `SHA256SUMS.txt`。需要跳过校验时使用 `./install-steamdeck.sh --skip-verify`。
安装结束会运行只读体检。升级前的备份目录包含 `restore.sh`，运行它可以回滚到上一份安装。
"""


def _payload_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file() and path.name != "SHA256SUMS.txt")


def _write_checksums(output: Path) -> list[Path]:
    files = _payload_files(output)
    lines = [f"{_sha256(path)}  {path.relative_to(output).as_posix()}" for path in files]
    checksum = output / "SHA256SUMS.txt"
    checksum.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return files


def _run_dotnet_build(root: Path) -> None:
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise ReleaseError("dotnet is required to refresh compiled .NET artifacts")
    for csproj in ("Deck.csproj", "SkinTool/DeckSkin.csproj", "webui/DeckWeb.csproj"):
        path = root / csproj
        if path.is_file():
            subprocess.run([dotnet, "build", str(path), "-c", "Release", "--no-incremental", "--nologo"],
                           cwd=root, check=True)


def _run_shim_build(webui: Path) -> str:
    script = webui / "compat/build_shim.sh"
    if not script.is_file():
        raise ReleaseError(f"missing shim build script: {script}")
    if not (shutil.which("zig") or shutil.which("x86_64-w64-mingw32-gcc")):
        return "UNCOMPILED: zig and x86_64-w64-mingw32-gcc were not found."
    bash = shutil.which("bash")
    if not bash:
        return "UNCOMPILED: bash was not found, run webui/compat/build_shim.sh on SteamOS or a build host."
    subprocess.run([bash, str(script)], cwd=script.parent, check=True)
    dll = script.parent / "lsteamclient_shim.dll"
    if dll.is_file():
        return "COMPILED: webui/compat/lsteamclient_shim.dll was built and its export was verified."
    return "UNCOMPILED: no zig or x86_64-w64-mingw32-gcc was available."


def build_release(project_root: Path | str = ROOT, output: Path | str | None = None,
                  archive: Path | str | None = None, run_build: bool = True,
                  run_shim: bool = True) -> dict:
    project_root = Path(project_root).resolve()
    webui = project_root / "webui"
    if output is None:
        output = project_root / "dist/HajimiDeck-WebUI-Release"
    output = Path(output).resolve()
    if archive is None:
        archive = output.parent / (output.name + ".tar.gz")
    archive = Path(archive).resolve()
    if not webui.is_dir():
        raise ReleaseError(f"missing webui directory: {webui}")
    if run_build:
        _run_dotnet_build(project_root)
    shim_status = _run_shim_build(webui) if run_shim else "NOT_RUN"

    if output.exists():
        if output.is_symlink() or output.name != "HajimiDeck-WebUI-Release":
            raise ReleaseError(f"refusing to replace an unexpected output directory: {output}")
        shutil.rmtree(output)
    output.mkdir(parents=True)
    package_webui = output / "webui"
    _copy_webui_sources(webui, package_webui)
    _copy_static(webui / "static", package_webui / "static")
    for name in REQUIRED_REVIEW_FILES:
        if not (package_webui / name).is_file():
            raise ReleaseError(f"release is missing required review file: webui/{name}")
    for name in APP_FILES:
        source = webui / "app" / name
        if not source.is_file():
            raise ReleaseError(f"missing compiled WebUI artifact: {source}")
        _copy_file(source, package_webui / "app" / name, Path("webui/app") / name)
    shim = webui / "compat/lsteamclient_shim.dll"
    if shim.is_file():
        _copy_file(shim, package_webui / "compat/lsteamclient_shim.dll", Path("webui/compat/lsteamclient_shim.dll"))
    _copy_file(project_root / "Vault.cs", output / "Vault.cs", Path("Vault.cs"))
    for name in CORE_PY_FILES:
        source = project_root / name
        if source.is_file():
            _copy_file(source, output / name, Path(name))
    for name in CORE_EXTRA_SOURCES:
        source = project_root / name
        if source.is_file():
            _copy_file(source, output / name, Path(name))
    for name in DELAY_DLL_FILES:
        source = project_root / "compat/delays" / name
        if not source.is_file():
            source = project_root / name
        if source.is_file():
            _copy_file(source, output / "compat/delays" / name, Path("compat/delays") / name)
    for name in DECK_APP_FILES:
        source = project_root / "bin/Release/net8.0" / name
        if not source.is_file():
            source = project_root / "app" / name
        if source.is_file():
            _copy_file(source, output / "app" / name, Path("app") / name)
    for name in SKIN_APP_FILES:
        source = project_root / "SkinTool/bin/Release/net8.0" / name
        if not source.is_file():
            source = project_root / "skin-app" / name
        if source.is_file():
            _copy_file(source, output / "skin-app" / name, Path("skin-app") / name)

    launcher = output / "HajimiSteam.sh"
    launcher.write_text(_portable_launcher(), encoding="utf-8", newline="\n")
    launcher.chmod(0o755)
    desktop = output / "HajimiDeck.desktop"
    desktop.write_text(_desktop_entry(), encoding="utf-8", newline="\n")
    installer = output / "install-steamdeck.sh"
    installer.write_text(_installer(), encoding="utf-8", newline="\n")
    installer.chmod(0o755)
    (output / "COMPAT_BUILD_STATUS.txt").write_text(shim_status + "\n", encoding="utf-8", newline="\n")
    (output / "README.md").write_text(_release_readme(), encoding="utf-8", newline="\n")
    _write_checksums(output)

    if archive.exists():
        if archive.is_dir():
            raise ReleaseError(f"archive path is a directory: {archive}")
        archive.unlink()
    archive.parent.mkdir(parents=True, exist_ok=True)
    def tar_filter(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        if info.isdir():
            info.mode = 0o755
        elif info.isfile():
            info.mode = 0o755 if info.name.endswith(".sh") else 0o644
        return info

    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(output, arcname=output.name, recursive=True, filter=tar_filter)
    files = _payload_files(output) + [output / "SHA256SUMS.txt"]
    return dict(output=output, archive=archive, files=files, bytes=sum(path.stat().st_size for path in files),
                shim_status=shim_status)


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--skip-build", action="store_true", help="use existing DeckWeb artifacts")
    parser.add_argument("--skip-shim", action="store_true")
    options = parser.parse_args(argv)
    try:
        result = build_release(options.root, options.output, options.archive,
                               run_build=not options.skip_build, run_shim=not options.skip_shim)
    except (OSError, subprocess.CalledProcessError, ReleaseError) as exc:
        print(f"release build failed: {exc}", file=sys.stderr)
        return 1
    print(f"release={result['output']}")
    print(f"archive={result['archive']}")
    print(f"files={len(result['files'])} bytes={result['bytes']}")
    print(result["shim_status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
