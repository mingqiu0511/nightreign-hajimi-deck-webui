#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="${HAJIMI_DECK_DIR:-$HOME/HajimiDeck}"
if [[ ! -f "$ROOT_DIR/webui/launch_chrome.py" && -f "$HOME/HajimiMod/Launcher/App/webui/launch_chrome.py" ]]; then
    ROOT_DIR="$HOME/HajimiMod/Launcher/App"
fi
cd "$ROOT_DIR"
exec python3 "$ROOT_DIR/webui/launch_chrome.py" "$@"
