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
FORCE_INTERACTIVE=0
FORCE_NON_INTERACTIVE=0

for argument in "$@"; do
    case "$argument" in
        --skip-verify) SKIP_VERIFY=1 ;;
        --skip-runtime) SKIP_RUNTIME=1 ;;
        --interactive) FORCE_INTERACTIVE=1 ;;
        -y|--yes|--non-interactive) FORCE_NON_INTERACTIVE=1 ;;
        -h|--help)
            cat <<'USAGE'
用法: ./install-steamdeck.sh [选项]
  --interactive          强制开启交互式中文向导（终端直接运行时默认开启）
  -y, --yes              静默非交互模式（自动更新/脚本调用默认使用）
  --non-interactive      同 --yes
  --skip-verify          跳过 SHA256SUMS.txt 校验
  --skip-runtime         跳过 .NET 8 与 ME3 自动下载
USAGE
            exit 0
            ;;
        *) echo "Unknown option: $argument" >&2; exit 2 ;;
    esac
done

TTY_FD="/dev/tty"
INTERACTIVE=0
if [[ "$FORCE_NON_INTERACTIVE" -eq 0 && ( "$FORCE_INTERACTIVE" -eq 1 || -t 0 ) && -r "$TTY_FD" ]]; then
    INTERACTIVE=1
fi

if [[ -t 1 ]]; then
    C_RESET=$'\033[0m'
    C_BOLD=$'\033[1m'
    C_CYAN=$'\033[36m'
    C_GREEN=$'\033[32m'
    C_YELLOW=$'\033[33m'
    C_RED=$'\033[31m'
else
    C_RESET=""
    C_BOLD=""
    C_CYAN=""
    C_GREEN=""
    C_YELLOW=""
    C_RED=""
fi

info() { printf '%s[信息]%s %s\n' "$C_CYAN" "$C_RESET" "$*"; }
ok()   { printf '%s[完成]%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
warn() { printf '%s[注意]%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
err()  { printf '%s[错误]%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }

ask_yes_no() {
    local prompt="$1"
    local default="${2:-y}"
    local hint="[Y/n]"
    [[ "$default" == "n" ]] && hint="[y/N]"
    if [[ "$INTERACTIVE" -eq 0 ]]; then
        [[ "$default" == "y" ]]
        return
    fi
    local reply=""
    while true; do
        printf '%s%s %s: %s' "$C_BOLD" "$prompt" "$hint" "$C_RESET" > "$TTY_FD"
        if ! IFS= read -r reply < "$TTY_FD"; then
            [[ "$default" == "y" ]]
            return
        fi
        reply="${reply#"${reply%%[![:space:]]*}"}"
        reply="${reply%"${reply##*[![:space:]]}"}"
        if [[ -z "$reply" ]]; then
            [[ "$default" == "y" ]]
            return
        fi
        case "${reply,,}" in
            y|yes|是) return 0 ;;
            n|no|否) return 1 ;;
            *) printf '请输入 y 或 n。\n' > "$TTY_FD" ;;
        esac
    done
}

prompt_line() {
    local prompt="$1"
    local reply=""
    printf '%s%s%s' "$C_BOLD" "$prompt" "$C_RESET" > "$TTY_FD"
    if ! IFS= read -r reply < "$TTY_FD"; then
        return 1
    fi
    reply="${reply#"${reply%%[![:space:]]*}"}"
    reply="${reply%"${reply##*[![:space:]]}"}"
    if [[ ( "$reply" == \'*\' && "${#reply}" -ge 2 ) || ( "$reply" == \"*\" && "${#reply}" -ge 2 ) ]]; then
        reply="${reply:1:${#reply}-2}"
    fi
    reply="${reply%/}"
    if [[ "$reply" == "~" ]]; then
        reply="$HOME"
    elif [[ "$reply" == "~/"* ]]; then
        reply="$HOME/${reply:2}"
    fi
    printf '%s\n' "$reply"
}

resolve_launcher_candidate() {
    local base="$1"
    local sub
    [[ -n "$base" ]] || return 1
    for sub in "$base" "$base/Launcher/App" "$base/App"; do
        if [[ -f "$sub/WebRoot/index.html" ]]; then
            (cd "$sub" && pwd)
            return 0
        fi
    done
    return 1
}

discover_original_roots() {
    python3 - "$HOME" "$TARGET" <<'PY' 2>/dev/null || true
import os, pathlib, sys

home = pathlib.Path(sys.argv[1]).expanduser()
target = pathlib.Path(sys.argv[2]).expanduser()
seen = set()
results = []

def check(path: pathlib.Path, priority: int):
    try:
        resolved = path.resolve()
    except OSError:
        return
    if resolved in seen:
        return
    if (resolved / "WebRoot" / "index.html").is_file():
        has_dlls = (
            (resolved / "NightreignModLauncher.Core.dll").is_file()
            and (resolved / "NightreignModLauncher.Infrastructure.dll").is_file()
        )
        seen.add(resolved)
        results.append((0 if has_dlls else 1, priority, str(resolved)))

# Priority 0: direct standard paths
for idx, cand in enumerate([
    target,
    home / "HajimiDeck",
    home / "HajimiMod" / "Launcher" / "App",
    home / "HajimiMod",
]):
    check(cand, idx)

# Bounded scan of common user folders (+ /run/media on real Linux /home/*)
scan_roots = [
    home / "Desktop",
    home / "桌面",
    home / "Downloads",
    home / "下载",
    home,
]
if str(home).startswith("/home/") and pathlib.Path("/run/media").is_dir():
    scan_roots.append(pathlib.Path("/run/media"))

skip_names = {
    ".cache", ".local", ".steam", ".var", ".config", ".git",
    "node_modules", "__pycache__", ".Trash-1000", "snap",
}

for root_idx, root in enumerate(scan_roots, start=10):
    if not root.is_dir():
        continue
    root_depth = len(root.parts)
    for dirpath, dirnames, _ in os.walk(root, followlinks=False):
        p = pathlib.Path(dirpath)
        depth = len(p.parts) - root_depth
        dirnames[:] = [
            d for d in dirnames
            if d not in skip_names and not d.startswith(".") and ".backup-" not in d
        ]
        if (p / "WebRoot" / "index.html").is_file():
            check(p, root_idx)
            dirnames[:] = []
            continue
        if depth >= 4:
            dirnames[:] = []

results.sort()
for _, _, path_str in results[:10]:
    print(path_str)
PY
}

if [[ "$INTERACTIVE" -eq 1 ]]; then
    printf '\n%s====================================================%s\n' "$C_CYAN" "$C_RESET"
    printf '%s   黑夜君临 · HajimiDeck WebUI 一键交互式安装向导%s\n' "$C_BOLD" "$C_RESET"
    printf '%s====================================================%s\n\n' "$C_CYAN" "$C_RESET"
fi

if [[ "$SKIP_VERIFY" -eq 0 && -f "$PACKAGE_DIR/SHA256SUMS.txt" ]] && command -v sha256sum >/dev/null 2>&1; then
    info "正在校验发行包完整性 (SHA256SUMS.txt)..."
    (cd "$PACKAGE_DIR" && sha256sum -c --quiet SHA256SUMS.txt)
    ok "发行包完整性校验通过"
elif [[ "$SKIP_VERIFY" -eq 0 && -f "$PACKAGE_DIR/SHA256SUMS.txt" ]]; then
    warn "sha256sum 不可用，跳过发行包校验"
fi

find_original_root() {
    local candidate
    for candidate in "${HAJIMI_LAUNCHER_ROOT:-}" "$TARGET" "$HOME/HajimiDeck" "$HOME/HajimiMod/Launcher/App" "$HOME/HajimiMod"; do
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

select_original_root_interactive() {
    local -a found=()
    local line
    while IFS= read -r line; do
        [[ -n "$line" ]] && found+=("$line")
    done < <(discover_original_roots)

    if [[ "${#found[@]}" -eq 1 ]]; then
        info "自动搜索到原版基米包目录：${found[0]}"
        if ask_yes_no "是否直接使用该目录？" "y"; then
            ORIGINAL_ROOT="${found[0]}"
            return 0
        fi
    elif [[ "${#found[@]}" -gt 1 ]]; then
        info "自动搜索到多个可能的原版基米包目录："
        local i
        for i in "${!found[@]}"; do
            printf '  [%d] %s\n' "$((i + 1))" "${found[$i]}" > "$TTY_FD"
        done
        printf '  [0] 手动输入或选择其他目录\n' > "$TTY_FD"
        local choice=""
        while true; do
            choice="$(prompt_line "请输入编号 [1-${#found[@]}，默认 1]: ")" || return 1
            [[ -z "$choice" ]] && choice="1"
            if [[ "$choice" == "0" ]]; then
                break
            elif [[ "$choice" =~ ^[0-9]+$ && "$choice" -ge 1 && "$choice" -le "${#found[@]}" ]]; then
                ORIGINAL_ROOT="${found[$((choice - 1))]}"
                return 0
            fi
            warn "输入无效，请输入 0 到 ${#found[@]} 之间的数字。"
        done
    else
        warn "未在常见位置（~/HajimiMod、桌面、下载目录、SD 卡）找到原版基米包。"
    fi

    while true; do
        local picked=""
        if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] && (command -v kdialog >/dev/null 2>&1 || command -v zenity >/dev/null 2>&1); then
            printf '\n请选择原版基米包目录（包含 WebRoot 或 Launcher/App 的文件夹）：\n' > "$TTY_FD"
            printf '  [1] 弹出图形窗口选择文件夹（推荐）\n' > "$TTY_FD"
            printf '  [2] 手动输入路径（可直接把文件夹拖进终端）\n' > "$TTY_FD"
            printf '  [0] 退出安装\n' > "$TTY_FD"
            local mode=""
            mode="$(prompt_line "请选择 [1/2/0，默认 1]: ")" || return 1
            [[ -z "$mode" ]] && mode="1"
            case "$mode" in
                0) return 1 ;;
                1)
                    if command -v kdialog >/dev/null 2>&1; then
                        picked="$(kdialog --getexistingdirectory "$HOME" --title "请选择原版基米包目录（HajimiMod 或 Launcher/App）" 2>/dev/null || true)"
                    else
                        picked="$(zenity --file-selection --directory --title="请选择原版基米包目录（HajimiMod 或 Launcher/App）" 2>/dev/null || true)"
                    fi
                    ;;
                2)
                    picked="$(prompt_line "请拖入文件夹或输入路径（输入 q 退出）: ")" || return 1
                    [[ "${picked,,}" == "q" ]] && return 1
                    ;;
                *)
                    warn "无效选择，请重新输入。"
                    continue
                    ;;
            esac
        else
            printf '\n提示：你可以直接把文件管理器里的 HajimiMod（或 Launcher/App）文件夹拖进终端窗口，然后按回车。\n' > "$TTY_FD"
            picked="$(prompt_line "请输入原版基米包路径（输入 q 退出）: ")" || return 1
            [[ "${picked,,}" == "q" ]] && return 1
        fi

        if [[ -z "$picked" ]]; then
            warn "未选择目录，请重试。"
            continue
        fi
        local resolved=""
        resolved="$(resolve_launcher_candidate "$picked" || true)"
        if [[ -n "$resolved" ]]; then
            ORIGINAL_ROOT="$resolved"
            ok "已识别原版基米包目录：$ORIGINAL_ROOT"
            return 0
        fi
        warn "该目录下未找到 WebRoot/index.html：$picked（请确认选的是原版基米包根目录或其 Launcher/App 目录）"
    done
}

ORIGINAL_ROOT="${HAJIMI_LAUNCHER_ROOT:-}"
if [[ -n "$ORIGINAL_ROOT" ]]; then
    ORIGINAL_ROOT="$(resolve_launcher_candidate "$ORIGINAL_ROOT" || true)"
fi
if [[ -z "$ORIGINAL_ROOT" ]]; then
    ORIGINAL_ROOT="$(find_original_root || true)"
fi
if [[ -z "$ORIGINAL_ROOT" && "$INTERACTIVE" -eq 1 ]]; then
    select_original_root_interactive || {
        err "已取消安装。请先准备好原版基米包（2.8.1）后重试。"
        exit 1
    }
fi
if [[ -z "$ORIGINAL_ROOT" ]]; then
    err "未找到原版基米包 WebRoot。请先将原版基米包放入 ~/HajimiMod（含 Launcher/App 与 Data）或设置 HAJIMI_LAUNCHER_ROOT 后重试。"
    exit 1
fi
ORIGINAL_DATA="$(find_original_data || true)"

# Check pack version compatibility (stable 2.8.1 line rejects both 2.8.2 preview and < 2.8.1 / < 1.2.9 old packs)
VERSION_CHECK_MSG="$(python3 - "$ORIGINAL_ROOT" "$ORIGINAL_DATA" "$TARGET" <<'PY' 2>/dev/null || true
import json, pathlib, re, sys
orig = pathlib.Path(sys.argv[1])
data = pathlib.Path(sys.argv[2]) if sys.argv[2] else None
target = pathlib.Path(sys.argv[3])

def parse_ver(raw: str):
    nums = [int(x) for x in re.findall(r"\d+", raw or "")]
    return tuple((nums + [0, 0, 0])[:3]) if nums else None

ui_path = orig / "WebRoot" / "assets" / "ui-build.json"
ui_ver = ""
if ui_path.is_file():
    try:
        ui_ver = str(json.loads(ui_path.read_text("utf-8-sig")).get("version") or "")
    except Exception:
        pass
rel_info = {}
for cand in [
    data / "Runtime" / "release-version.json" if data else None,
    target / "Data" / "Runtime" / "release-version.json",
    target / "release-version.json",
]:
    if cand and cand.is_file():
        try:
            rel_info = json.loads(cand.read_text("utf-8-sig"))
            break
        except Exception:
            pass
channel = str(rel_info.get("channel") or "stable")
release_id = str(rel_info.get("releaseId") or "")
content_ver = str(rel_info.get("contentVersion") or "")
if channel == "preview" or release_id.startswith("2.8.2") or ui_ver.startswith("1.3."):
    print(f"检测到原版基米包版本为 {release_id or '2.8.2 测试版'}（启动器 {ui_ver or '1.3.x'}），当前正式版掌机壳子仅兼容 2.8.1（启动器 1.2.9）。混装会导致「无法连接账号服务」和「启动条件未满足」，请换用 2.8.1 原版基米包后重试。")
elif content_ver and parse_ver(content_ver) and parse_ver(content_ver) < (2, 8, 1):
    print(f"检测到原版基米包内容版本过旧：{content_ver}（要求 2.8.1 正式版）。使用旧版会导致账号组件崩溃且无法生成 V24.me3，请先下载或更新到 2.8.1 完整原版包后重试。")
elif ui_ver and parse_ver(ui_ver) and parse_ver(ui_ver) < (1, 2, 9):
    print(f"检测到原版启动器版本过旧：{ui_ver}（要求 >= 1.2.9，对应 2.8.1 正式版）。请换用 2.8.1 完整原版包后重试。")
PY
)"
if [[ -n "$VERSION_CHECK_MSG" ]]; then
    err "$VERSION_CHECK_MSG"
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
    err "未找到原版核心 DLL（NightreignModLauncher.Core.dll / Infrastructure.dll）。请确认选择了完整的 Launcher/App 目录，或设置 HAJIMI_LAUNCHER_DLL_DIR 后重试。"
    exit 1
fi
for dll in NightreignModLauncher.Core.dll NightreignModLauncher.Infrastructure.dll; do
    if [[ ! -f "$DLL_DIR/$dll" ]]; then
        err "Original runtime DLL is missing $dll: $DLL_DIR/$dll"
        exit 1
    fi
done
DLL_VER_MSG="$(python3 - "$DLL_DIR/NightreignModLauncher.Infrastructure.dll" <<'PY' 2>/dev/null || true
import pathlib, struct, sys
p = pathlib.Path(sys.argv[1])
data = p.read_bytes()
if data.startswith(b"MZ"):
    idx = data.find(b"\xbd\x04\xef\xfe")
    if idx >= 0 and idx + 20 <= len(data):
        ms, ls = struct.unpack_from("<II", data, idx + 8)
        ver = (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
        if ver[:3] < (1, 2, 9):
            vstr = ".".join(map(str, ver))
            print(f"检测到原版核心组件 NightreignModLauncher.Infrastructure.dll 版本过旧（当前 {vstr}，要求 >= 1.2.9.0）。继续安装会导致账号、大厅与角色名全部报错，请换用 2.8.1 完整原版基米包后重试。")
PY
)"
if [[ -n "$DLL_VER_MSG" ]]; then
    err "$DLL_VER_MSG"
    exit 1
fi
if [[ ! -f "$PACKAGE_DIR/webui/app/DeckWeb.dll" ]]; then
    err "发行包缺少 webui/app/DeckWeb.dll"
    exit 1
fi

if [[ "$INTERACTIVE" -eq 1 ]]; then
    MODE_LABEL="首次冷装"
    if [[ -e "$TARGET/HajimiSteam.sh" || -d "$TARGET/webui" ]]; then
        MODE_LABEL="原地升级（自动备份旧版到 $BACKUP）"
    fi
    printf '\n%s--- 安装摘要 ---%s\n' "$C_CYAN" "$C_RESET"
    printf '  安装模式  : %s\n' "$MODE_LABEL"
    printf '  原版基米包: %s\n' "$ORIGINAL_ROOT"
    printf '  Data 目录 : %s\n' "${ORIGINAL_DATA:-（将复用目标目录已有 Data）}"
    printf '  安装位置  : %s\n' "$TARGET"
    printf '%s----------------%s\n\n' "$C_CYAN" "$C_RESET"
    if ! ask_yes_no "确认开始安装？" "y"; then
        info "已取消安装。"
        exit 0
    fi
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
        info "保留旧版 lsteamclient_shim.dll"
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

info "正在部署 HajimiDeck 核心文件到 $TARGET ..."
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
    info "正在复制原版基米包 Data 目录到 $TARGET/Data ..."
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

install_dotnet_once() {
    local installer
    installer="$(mktemp)"
    local success=0
    if curl -fsSL --retry 2 --retry-delay 2 --connect-timeout 15 --max-time 120 "https://dot.net/v1/dotnet-install.sh" -o "$installer"; then
        if bash "$installer" --channel 8.0 --runtime dotnet --install-dir "$TARGET/dotnet" --no-path && [[ -x "$TARGET/dotnet/dotnet" ]]; then
            success=1
        fi
    fi
    rm -f "$installer"
    [[ "$success" -eq 1 ]]
}

install_me3_once() {
    local archive
    archive="$(mktemp)"
    local me3_url="https://github.com/garyttierney/me3/releases/download/v0.13.0/me3-linux-amd64.tar.gz"
    local me3_sha256="f31579deebf75b4702059694b664bdd8917c4773ab0c266715ca8f92e1e93fc1"
    local -a prefixes=(
        "https://edgeone.gh-proxy.com/"
        "https://hk.gh-proxy.com/"
        "https://gh-proxy.org/"
        ""
    )
    local prefix url label actual success=0
    for prefix in "${prefixes[@]}"; do
        url="${prefix}${me3_url}"
        if [[ -n "$prefix" ]]; then
            label="国内加速源 (${prefix#https://})"
            label="${label%/}"
        else
            label="GitHub 官方源"
        fi
        info "正在通过 ${label} 下载 ME3 v0.13.0..."
        if curl -fL --connect-timeout 12 --max-time 120 --speed-limit 20480 --speed-time 20 "$url" -o "$archive"; then
            if command -v sha256sum >/dev/null 2>&1; then
                actual="$(sha256sum "$archive" | awk '{print $1}')"
                if [[ "$actual" != "$me3_sha256" ]]; then
                    warn "${label} 下载的 ME3 校验不匹配，自动切换下一个源..."
                    continue
                fi
            fi
            mkdir -p "$TARGET/me3"
            if tar -xzf "$archive" -C "$TARGET/me3" && [[ -f "$TARGET/me3/bin/me3" ]]; then
                chmod +x "$TARGET/me3/bin/me3"
                success=1
                break
            fi
        else
            warn "${label} 下载超时或过慢，自动切换下一个源..."
        fi
    done
    rm -f "$archive"
    [[ "$success" -eq 1 ]]
}

ensure_runtime_with_retry() {
    local label="$1"
    local fn="$2"
    local impact="$3"
    while true; do
        info "正在下载并安装 ${label}..."
        if "$fn"; then
            ok "${label} 安装完成"
            return 0
        fi
        warn "${label} 下载或安装失败！${impact}"
        if [[ "$INTERACTIVE" -eq 0 ]]; then
            return 1
        fi
        printf '  [1] 立即重试\n  [2] 临时设置 HTTP 代理后重试（如 http://127.0.0.1:7890）\n  [3] 暂时跳过（稍后手动补装）\n' > "$TTY_FD"
        local choice=""
        choice="$(prompt_line "请选择 [1/2/3，默认 1]: ")" || return 1
        [[ -z "$choice" ]] && choice="1"
        case "$choice" in
            1) continue ;;
            2)
                local proxy=""
                proxy="$(prompt_line "请输入代理地址（如 http://127.0.0.1:7890）: ")" || continue
                if [[ -n "$proxy" ]]; then
                    export https_proxy="$proxy" http_proxy="$proxy" HTTPS_PROXY="$proxy" HTTP_PROXY="$proxy"
                fi
                continue
                ;;
            3) return 1 ;;
            *) warn "无效选项，请重新选择。" ;;
        esac
    done
}

# Auto-install .NET 8 runtime & ME3 v0.13.0 on fresh Steam Deck
if [[ "$SKIP_RUNTIME" -eq 0 ]]; then
    if [[ ! -x "$TARGET/dotnet/dotnet" ]]; then
        ensure_runtime_with_retry ".NET 8 运行时" install_dotnet_once "缺少 .NET 8 会导致「无法连接账号服务」、联机大厅与皮肤接口异常。" || true
    fi
    if [[ ! -x "$TARGET/me3/bin/me3" ]]; then
        ensure_runtime_with_retry "ME3 v0.13.0" install_me3_once "缺少 ME3 会导致点开始游戏提示「启动条件未满足」。" || true
    fi
fi

# Auto-initialize Proton mapping & V15/V24 profiles when Data & game are ready
if [[ -f "$TARGET/profile-v1.json" && -d "$TARGET/Data" ]]; then
    (
        cd "$TARGET"
        [[ -f "$TARGET/prepare_view.py" ]] && python3 "$TARGET/prepare_view.py" || warn "Proton 映射暂未就绪（请确认《黑夜君临》已安装在内盘并至少启动过一次原版游戏）。"
        if [[ -x "$TARGET/me3/bin/me3" && -f "$TARGET/deck.py" ]]; then
            python3 "$TARGET/deck.py" --prepare || warn "基础 ME3 配置未自动生成，可稍后运行 python3 ~/HajimiDeck/deck.py --prepare"
        fi
        if [[ -f "$TARGET/hajimi.me3" ]]; then
            [[ -f "$TARGET/mmv_profile.py" ]] && python3 "$TARGET/mmv_profile.py" --prepare || true
            [[ -f "$TARGET/relic_profile.py" ]] && python3 "$TARGET/relic_profile.py" --prepare || true
            [[ -f "$TARGET/full_profile.py" ]] && python3 "$TARGET/full_profile.py" --prepare || warn "V24 延迟配置未自动生成（需游戏 Proton 前缀已初始化），可稍后运行 python3 ~/HajimiDeck/full_profile.py --prepare"
        fi
    )
fi

# Offer to install Flatpak Chrome interactively if missing
if command -v flatpak >/dev/null 2>&1 && ! flatpak info com.google.Chrome >/dev/null 2>&1; then
    if [[ "$INTERACTIVE" -eq 1 ]]; then
        warn "未检测到 Flatpak Google Chrome（HajimiDeck WebUI 界面依赖它来显示）。"
        if ask_yes_no "是否现在自动安装 Flatpak Google Chrome？" "y"; then
            flatpak install -y flathub com.google.Chrome || warn "Flatpak Chrome 安装未完成，可稍后手动运行：flatpak install -y flathub com.google.Chrome"
        fi
    fi
fi

if [[ "$INTERACTIVE" -eq 1 && -d "$HOME/Desktop" && ! -f "$HOME/Desktop/HajimiDeck.desktop" ]]; then
    if ask_yes_no "是否在桌面也放置一个 HajimiDeck 快捷方式？" "n"; then
        cp -p "$HOME/.local/share/applications/HajimiDeck.desktop" "$HOME/Desktop/HajimiDeck.desktop"
        chmod +x "$HOME/Desktop/HajimiDeck.desktop"
        ok "已创建桌面快捷方式：$HOME/Desktop/HajimiDeck.desktop"
    fi
fi

# Collect actionable readiness summary (catches SD card, missing Proton 11, missing .NET/ME3/Chrome)
declare -a PENDING_ITEMS=()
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
    if ! command -v dotnet >/dev/null 2>&1; then
        PENDING_ITEMS+=("缺少 .NET 8 运行时（会导致「无法连接账号服务」）：请联网后重新运行安装脚本。")
    fi
fi
if [[ -x "$TARGET/me3/bin/me3" ]]; then
    echo "已找到 ME3：$TARGET/me3/bin/me3"
else
    echo "提示：未找到 $TARGET/me3/bin/me3，启动游戏前请先安装 ME3。"
    PENDING_ITEMS+=("缺少 ME3 v0.13.0（会导致「启动条件未满足」）：请联网后重新运行安装脚本。")
fi
if command -v flatpak >/dev/null 2>&1 && flatpak info com.google.Chrome >/dev/null 2>&1; then
    echo "已找到 Flatpak Google Chrome"
else
    echo "提示：未找到 Flatpak com.google.Chrome，请运行：flatpak install -y flathub com.google.Chrome"
    PENDING_ITEMS+=("缺少 Flatpak Google Chrome：请在终端运行 flatpak install -y flathub com.google.Chrome")
fi
if [[ -x "$TARGET/compat/easytier-core" ]]; then
    echo "已找到 Linux easytier-core"
else
    echo "提示：如需局域网联机，请将 Linux easytier-core 和 easytier-cli 放入 $TARGET/compat/"
fi

if [[ -d "$HOME/.local/share/Steam/steamapps" ]]; then
    while IFS= read -r steam_issue; do
        [[ -n "$steam_issue" ]] && PENDING_ITEMS+=("$steam_issue")
    done < <(python3 - "$HOME" <<'PY' 2>/dev/null || true
import pathlib, re, sys
home = pathlib.Path(sys.argv[1])
steamapps = home / ".local/share/Steam/steamapps"
internal_acf = steamapps / "appmanifest_2622380.acf"
if not internal_acf.is_file():
    vdf = steamapps / "libraryfolders.vdf"
    external_hit = False
    if vdf.is_file():
        for raw in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text("utf-8", errors="ignore")):
            lib = pathlib.Path(raw.replace("\\\\", "/")) / "steamapps" / "appmanifest_2622380.acf"
            if lib.is_file() and lib.resolve() != internal_acf.resolve():
                external_hit = True
                break
    if external_hit:
        print("检测到《黑夜君临》安装在外置存储（如 SD 卡）：当前版本仅支持内盘 Steam 库，请在 Steam 存储管理中将游戏移至内盘，否则会提示「启动条件未满足/找不到文件」。")
    else:
        print("内盘 Steam 库未找到《黑夜君临》：请先在 Steam 内盘安装正版《黑夜君临》。")
if not (steamapps / "common/Proton 11.0/proton").is_file():
    print("内盘未检测到 Proton 11.0：请在 Steam 库的「工具」中安装 Proton 11.0（否则会提示「启动条件未满足」）。")
if not (steamapps / "compatdata/2622380/pfx").is_dir():
    print("尚未初始化游戏 Proton 前缀：请先在 Steam 直接启动一次原版《黑夜君临》进入主菜单再退出，随后重跑本安装脚本。")
PY
    )
fi

printf '\n'
if [[ "${#PENDING_ITEMS[@]}" -eq 0 ]]; then
    ok "安装完成，所有关键组件均已就绪！"
else
    warn "核心文件已部署到 $TARGET，但以下项尚未就绪（处理前可能无法启动游戏或登录账号）："
    for item in "${PENDING_ITEMS[@]}"; do
        printf '  - %s\n' "$item"
    done
fi
echo "WebUI 入口：$TARGET/HajimiSteam.sh"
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
    installer_desktop = project_root / "Install-HajimiDeck.desktop"
    if installer_desktop.is_file():
        dst_desktop = output / "Install-HajimiDeck.desktop"
        _copy_file(installer_desktop, dst_desktop, Path("Install-HajimiDeck.desktop"))
        dst_desktop.chmod(0o755)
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
