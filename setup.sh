#!/usr/bin/env bash
set -euo pipefail

# HajimiDeck WebUI 一键在线引导安装脚本（国内加速源优先 + 官方 GitHub 兜底）
# 用法（在 Steam Deck 桌面模式 Konsole 粘贴运行）：
#   bash <(curl -fsSL https://cdn.jsdelivr.net/gh/mingqiu0511/nightreign-hajimi-deck-webui@main/setup.sh)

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

MIRROR_PREFIXES=(
    "https://edgeone.gh-proxy.com/"
    "https://hk.gh-proxy.com/"
    "https://gh-proxy.org/"
    ""
)

download_release() {
    local prefix url label
    for prefix in "${MIRROR_PREFIXES[@]}"; do
        url="${prefix}${ASSET_URL}"
        if [[ -n "$prefix" ]]; then
            label="国内加速源 (${prefix#https://})"
            label="${label%/}"
        else
            label="GitHub 官方源"
        fi
        echo "[信息] 正在尝试通过 ${label} 下载最新版 HajimiDeck WebUI..."
        rm -f "$TMP_ARCHIVE"
        if curl -fL --connect-timeout 12 --max-time 120 --speed-limit 20480 --speed-time 20 "$url" -o "$TMP_ARCHIVE"; then
            if tar -tzf "$TMP_ARCHIVE" >/dev/null 2>&1; then
                echo "[完成] 发行包下载完成（来源：${label}）"
                return 0
            fi
            echo "[注意] ${label} 返回的文件校验失败，切换下一个源..." >&2
        else
            echo "[注意] ${label} 下载失败或过慢，切换下一个源..." >&2
        fi
    done
    return 1
}

while true; do
    if download_release; then
        break
    fi
    echo "[注意] 所有下载源均失败，请检查网络连接。" >&2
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
