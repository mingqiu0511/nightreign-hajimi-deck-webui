#!/usr/bin/env bash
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
