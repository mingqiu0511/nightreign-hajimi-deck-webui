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
for argument in "$@"; do
    case "$argument" in
        --skip-verify) SKIP_VERIFY=1 ;;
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
    for candidate in "${HAJIMI_LAUNCHER_ROOT:-}" "$HOME/HajimiDeck" "$HOME/HajimiMod/Launcher/App"; do
        if [[ -n "$candidate" && -f "$candidate/WebRoot/index.html" ]]; then
            printf '%s\n' "$candidate"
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
    echo "未找到原版基米包 WebRoot。请设置 HAJIMI_LAUNCHER_ROOT 后重试。" >&2
    exit 1
fi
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
echo "Restored the previous HajimiDeck installation from $BACKUP_DIR"
RESTORE
    chmod +x "$BACKUP/restore.sh"
    echo "Saved the previous installation in $BACKUP"
    echo "To roll back, run $BACKUP/restore.sh"
fi

mkdir -p "$TARGET/webui/app" "$TARGET/compat" "$HOME/.local/share/applications"
cp -a "$PACKAGE_DIR/webui/." "$TARGET/webui/"
cp -p "$PACKAGE_DIR/HajimiSteam.sh" "$TARGET/HajimiSteam.sh"
cp -p "$PACKAGE_DIR/HajimiDeck.desktop" "$TARGET/HajimiDeck.desktop"
cp -p "$DLL_DIR/NightreignModLauncher.Core.dll" "$TARGET/webui/app/"
cp -p "$DLL_DIR/NightreignModLauncher.Infrastructure.dll" "$TARGET/webui/app/"
if [[ -f "$BACKUP/webui/compat/lsteamclient_shim.dll" ]]; then
    mkdir -p "$TARGET/webui/compat"
    cp -p "$BACKUP/webui/compat/lsteamclient_shim.dll" "$TARGET/webui/compat/"
fi
printf 'HAJIMI_LAUNCHER_ROOT=%q\n' "$ORIGINAL_ROOT" > "$TARGET/launcher-root.conf"
printf '[Desktop Entry]\nType=Application\nName=HajimiDeck WebUI\nExec=/bin/sh -c "exec \\\"%s/HajimiSteam.sh\\\""\nPath=%s\nTerminal=false\nIcon=applications-games\nCategories=Game;\n' "$TARGET" "$TARGET" > "$HOME/.local/share/applications/HajimiDeck.desktop"
chmod +x "$TARGET/HajimiSteam.sh" "$TARGET/webui/HajimiWeb.sh" "$TARGET/webui/compat/build_shim.sh"

check_optional() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "提示：未找到 $1，相关功能暂不可用。"
    else
        echo "已找到 $1"
    fi
}
check_optional bwrap
check_optional flatpak
check_optional dotnet
if command -v flatpak >/dev/null 2>&1 && flatpak info com.google.Chrome >/dev/null 2>&1; then
    echo "已找到 Flatpak Google Chrome"
else
    echo "提示：未找到 Flatpak com.google.Chrome，浏览器窗口无法启动。"
fi
if [[ -x "$TARGET/compat/easytier-core" ]]; then
    echo "已找到 Linux easytier-core"
else
    echo "提示：请将 Linux easytier-core 和 easytier-cli 放入 $TARGET/compat/"
fi
if [[ -x "$TARGET/compat/easytier-cli" ]]; then
    echo "Found Linux easytier-cli"
else
    echo "Warning: add Linux easytier-cli to $TARGET/compat/"
fi
if command -v setcap >/dev/null 2>&1; then
    echo "如需 TUN 权限，请按系统策略执行：sudo setcap cap_net_admin+ep $TARGET/compat/easytier-core"
fi
echo "安装完成。WebUI 入口：$TARGET/HajimiSteam.sh"
echo "保留 GTK3 回退：$TARGET/HajimiSteam.sh --gtk"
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
        raise ReleaseError("dotnet is required to refresh webui/app/DeckWeb.dll")
    subprocess.run([dotnet, "build", str(root / "webui/DeckWeb.csproj"), "-c", "Release", "--nologo"],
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
