"""Run the WebRoot app in a dedicated Chrome profile, or just print the preview URL."""
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import threading
import time

if __package__:
    from .server import Server, parser
else:
    from server import Server, parser


KEYS = {304: "confirm", 305: "back", 307: "x", 308: "y", 310: "lb", 311: "rb",
        312: "lt", 313: "rt", 314: "select", 315: "start",
        544: "up", 545: "down", 546: "left", 547: "right"}
AXES = {0: ("left", "right"), 1: ("up", "down"), 4: ("r_up", "r_down"),
        16: ("left", "right"), 17: ("up", "down"), 2: (None, "lt"), 5: (None, "rt")}
EVENT = struct.Struct("@llHHi")
REPEAT = {"up", "down", "left", "right", "r_up", "r_down"}


def button(kind, code, value, prev_cmd=None):
    if kind == 1:
        return KEYS.get(code) if value else None
    if kind == 3 and code in AXES:
        if code in (2, 5):
            # Trigger hysteresis: press >190 to activate, release <60 to reset
            if prev_cmd:
                return prev_cmd if value >= 60 else None
            return AXES[code][1] if value > 190 else None
        threshold = 0 if code in (16, 17) else 19000
        if abs(value) > threshold:
            return AXES[code][int(value > 0)]
    return None


def gamepad(stop, emit, active):
    """Optional evdev fallback for controllers unavailable to Chrome. Never grab the device."""
    while not stop.is_set():
        devices = list(Path("/dev/input/by-id").glob("*-event-joystick"))
        devices.extend(Path("/dev/input")/p.name for p in Path("/sys/class/input").glob("js*/device/event*"))
        for device in devices:
            if stop.is_set():
                return
            try:
                fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            held = {}
            last_emit = {}
            try:
                while not stop.is_set():
                    if select.select([fd], [], [], 0.05)[0]:
                        buf = os.read(fd, EVENT.size * 32)
                        if not buf:
                            break
                        for _, _, kind, code, value in EVENT.iter_unpack(buf):
                            key = (kind, code)
                            prev = held.get(key, (None,))[0]
                            cmd = button(kind, code, value, prev)
                            if not cmd:
                                held.pop(key, None)
                            elif prev != cmd:
                                now_t = time.monotonic()
                                held[key] = cmd, now_t + 0.4
                                min_gap = 0.24 if cmd in ("lb", "rb", "lt", "rt") else 0.08
                                if active() and now_t - last_emit.get(cmd, 0.0) >= min_gap:
                                    last_emit[cmd] = now_t
                                    emit("deck.gamepad", dict(cmd=cmd, repeat=False))
                    tick = time.monotonic()
                    for key, (cmd, deadline) in list(held.items()):
                        if cmd in REPEAT and tick >= deadline:
                            held[key] = cmd, tick + 0.11
                            if active():
                                emit("deck.gamepad", dict(cmd=cmd, repeat=True))
            except OSError:
                pass  # disconnected
            finally:
                os.close(fd)
        stop.wait(1)


def ensure_chrome_prefs(profile):
    """Disable Chrome translate prompt and set Chinese locale in profile Preferences."""
    try:
        default_dir = profile / "Default"
        default_dir.mkdir(parents=True, exist_ok=True)
        prefs_file = default_dir / "Preferences"
        prefs = {}
        if prefs_file.exists():
            try:
                prefs = json.loads(prefs_file.read_text(encoding="utf-8"))
            except Exception:
                prefs = {}
        prefs.setdefault("translate", {})["enabled"] = False
        prefs["translate_blocked_languages"] = ["zh-CN", "zh", "en"]
        prefs.setdefault("intl", {})["accept_languages"] = "zh-CN,zh"
        prefs.setdefault("browser", {})["check_default_browser"] = False
        prefs_file.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def chrome_args(url):
    profile = Path.home()/".var/app/com.google.Chrome/config/hajimi-deck"
    ensure_chrome_prefs(profile)
    return [
        "flatpak", "run", "com.google.Chrome",
        "--app="+url,
        "--new-window",
        "--window-size=1280,800",
        "--start-fullscreen",
        "--lang=zh-CN",
        "--accept-lang=zh-CN,zh",
        "--disable-gpu",
        "--disable-gpu-compositing",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--disable-background-mode",
        "--disable-component-update",
        "--simulate-outdated-no-au=Tue, 31 Dec 2099 23:59:59 GMT",
        "--disable-features=Translate,TranslateUI,MediaRouter,OptimizationGuideModelDownloading",
        "--class=HajimiDeck",
        "--user-data-dir="+str(profile),
    ]


def main():
    cli = parser()
    cli.add_argument("--gamepad", action="store_true", help="Linux evdev fallback for the browser gamepad API")
    options = vars(cli.parse_args())
    pad = options.pop("gamepad")
    stop = threading.Event()
    if options.get("port", 0) == 0:
        try:
            srv = Server(**dict(options, port=18765), on_close=stop.set)
        except OSError:
            srv = Server(**options, on_close=stop.set)
    else:
        srv = Server(**options, on_close=stop.set)
    with srv as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        worker.start()
        reader = process = None
        try:
            server.announce()
            if server.bridge.preview or sys.platform != "linux":
                while not stop.wait(0.25):
                    pass
                return 0
            if pad:
                reader = threading.Thread(target=gamepad, args=(
                    stop, server.events.publish, lambda: server.bridge.phase != "running"), daemon=True)
                reader.start()
            process = subprocess.Popen(chrome_args(server.url))
            while process.poll() is None and not stop.wait(0.25):
                pass
            return process.returncode or 0
        except KeyboardInterrupt:
            return 0
        finally:
            stop.set()
            server.shutdown()
            worker.join()
            if reader:
                reader.join(timeout=2)
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
