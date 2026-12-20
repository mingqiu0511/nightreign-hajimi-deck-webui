#!/usr/bin/env bash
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
