#!/usr/bin/env bash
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
