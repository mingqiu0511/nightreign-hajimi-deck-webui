#!/usr/bin/env bash
set -euo pipefail

# HajimiDeck WebUI 一键在线引导安装脚本
# 用法（在 Steam Deck 桌面模式 Konsole 粘贴运行）：
#   bash <(curl -fsSL https://raw.githubusercontent.com/mingqiu0511/nightreign-hajimi-deck-webui/main/setup.sh)

REPO="mingqiu0511/nightreign-hajimi-deck-webui"
ASSET_URL="https://github.com/${REPO}/releases/latest/download/HajimiDeck-WebUI-Release.tar.gz"
TMP_ARCHIVE="/tmp/HajimiDeck-WebUI-Release.tar.gz"
TMP_DIR="/tmp/HajimiDeck-WebUI-Release"
TTY_FD="/dev/tty"

INTERACTIVE=0
if [[ -r "$TTY_FD" ]]; then
    INTERACTIVE=1
fi

printf '\n====================================================\n'
printf '   黑夜君临 · HajimiDeck WebUI 一键在线安装引导\n'
printf '====================================================\n\n'

download_release() {
    curl -fL --retry 2 --retry-delay 2 --connect-timeout 15 --max-time 240 "$ASSET_URL" -o "$TMP_ARCHIVE"
}

while true; do
    echo "[信息] 正在从 GitHub 下载最新版 HajimiDeck WebUI 发行包..."
    if download_release; then
        echo "[完成] 发行包下载完成：$TMP_ARCHIVE"
        break
    fi
    echo "[注意] 下载失败（可能是直连 GitHub 超时）。" >&2
    if [[ "$INTERACTIVE" -eq 0 ]]; then
        exit 1
    fi
    printf '  [1] 立即重试\n  [2] 临时设置 HTTP 代理后重试（如 http://127.0.0.1:7890）\n  [0] 退出\n' > "$TTY_FD"
    printf '请选择 [1/2/0，默认 1]: ' > "$TTY_FD"
    choice=""
    IFS= read -r choice < "$TTY_FD" || exit 1
    [[ -z "$choice" ]] && choice="1"
    case "$choice" in
        1) continue ;;
        2)
            printf '请输入代理地址（如 http://127.0.0.1:7890）: ' > "$TTY_FD"
            proxy=""
            IFS= read -r proxy < "$TTY_FD" || continue
            if [[ -n "$proxy" ]]; then
                export https_proxy="$proxy" http_proxy="$proxy" HTTPS_PROXY="$proxy" HTTP_PROXY="$proxy"
            fi
            continue
            ;;
        0) exit 1 ;;
        *) echo "无效选项。" > "$TTY_FD" ;;
    esac
done

rm -rf "$TMP_DIR"
echo "[信息] 正在解压发行包..."
tar -xzf "$TMP_ARCHIVE" -C /tmp
cd "$TMP_DIR"
chmod +x ./install-steamdeck.sh
EXTRA_ARGS=()
if [[ "$INTERACTIVE" -eq 1 ]]; then
    HAS_MODE_FLAG=0
    for arg in "$@"; do
        case "$arg" in
            -y|--yes|--non-interactive|--interactive) HAS_MODE_FLAG=1 ;;
        esac
    done
    [[ "$HAS_MODE_FLAG" -eq 0 ]] && EXTRA_ARGS+=(--interactive)
fi
exec ./install-steamdeck.sh "${EXTRA_ARGS[@]}" "$@"
