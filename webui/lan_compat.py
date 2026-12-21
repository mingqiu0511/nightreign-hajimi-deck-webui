"""SteamOS adapter for the launcher's OneClickLanService and its private worker files."""
import base64
import binascii
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import signal
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

FLAGS = {"d": "dhcp", "e": "enableEncryption", "6": "disableIpv6", "l": "latencyFirst",
         "m": "multiThread", "k": "enableKcpProxy", "q": "enableQuicProxy",
         "z": "enableCompression", "w": "enableUdpBroadcastRelay"}
TOOLS = ("easytier-core", "easytier-cli")
# OneClickLanService.MissingTools checks the original distribution manifest even
# when an ILanProcessHost is supplied. Only the two native binaries are executed.
CHECK_FILES = ("Network/EasyTier/wintun.dll", "Network/EasyTier/Packet.dll")
ESL = ("ESL/steamclient64.dll", "ESL/steam_api64.dll", "ESL/EldenNRLanSteam.dll",
       "ESL/steam_settings/configs.user.ini", "ESL/steam_settings/steam_appid.txt")
PORT = 47584


def copy_code(code):
    for command, display in ((["wl-copy"], "WAYLAND_DISPLAY"), (["xclip", "-selection", "clipboard"], "DISPLAY")):
        if os.environ.get(display) and shutil.which(command[0]):
            try:
                subprocess.run(command, input=code.encode(), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3, check=True)
                return
            except (OSError, subprocess.SubprocessError):
                continue
    raise RuntimeError("无法写入剪贴板，请安装 wl-clipboard 或 xclip")


def defaults():
    return dict(schemaVersion=1, nodeId="", nodeMachineName="", playerName="", roomName="",
                roomPassword="", relayServers=[], relayDefaultsRevision=0, manualRelays=False,
                pickedRelayServers=None, noVirtualNic=False,
                **{name: key != "w" for key, name in FLAGS.items()})


def validate_relays(values):
    if not isinstance(values, list) or len(values) > 32:
        raise ValueError()
    for value in values:
        if not isinstance(value, str) or len(value) > 512 or re.search(r'[\s\x00-\x1f]', value):
            raise ValueError()
        uri = urlsplit(value)
        if (uri.scheme not in ("udp", "tcp", "quic", "ws", "wss", "ring", "wg")
                or not uri.hostname or not uri.port or uri.username is not None):
            raise ValueError()
    return values


def encode_room(settings):
    """Preview/offline codec. Real Deck requests use the original LanRoomCodeCodec."""
    cfg = defaults() | settings
    for key in ("roomName", "roomPassword"):
        if not isinstance(cfg[key], str) or not cfg[key].strip() or len(cfg[key]) > 256:
            raise ValueError()
    obj = dict(v=2, n=cfg["roomName"], s=cfg["roomPassword"], p=validate_relays(cfg["relayServers"]))
    for key, name in FLAGS.items():
        if type(cfg[name]) is not bool:
            raise ValueError()
        obj[key] = not cfg[name] if key == "6" else cfg[name]
    code = "ESR://" + base64.b64encode(json.dumps(obj, ensure_ascii=False).encode()).decode()
    if len(code) > 16384:
        raise ValueError()
    return code


def decode_room(code, player="", fallback=None):
    if not isinstance(code, str) or len(code) > 16384 or not code.strip().startswith("ESR://"):
        raise ValueError()
    try:
        obj = json.loads(base64.b64decode(code.strip()[6:], validate=True).decode())
    except (binascii.Error, UnicodeError, RecursionError):
        raise ValueError() from None
    if not isinstance(obj, dict):
        raise ValueError()
    cfg = defaults() | (fallback or {})
    cfg.update(playerName=player, roomName=obj.get("n", obj.get("network_name")),
               roomPassword=obj.get("s", obj.get("network_secret")),
               relayServers=obj.get("p", obj.get("peers", [])))
    for key, name in FLAGS.items():
        if key in obj:
            if type(obj[key]) is not bool:
                raise ValueError()
            cfg[name] = not obj[key] if key == "6" else obj[key]
    encode_room(cfg)
    return cfg


def components(root, game=True):
    names = TOOLS + CHECK_FILES + (ESL if game else ())
    issues = []
    for name in names:
        path = root/name
        if not path.is_file() or path.resolve() != path:
            issues.append(dict(path=name, state="missing"))
        elif name in TOOLS and not os.access(path, os.X_OK):
            issues.append(dict(path=name, state="not-executable"))
    msg = ("请在 ~/HajimiDeck/compat/ 补齐组件并赋予 Linux EasyTier 执行权限：" +
           "、".join(i["path"] for i in issues)) if issues else "组件齐全"
    return dict(checked=len(names), issues=issues, message=msg)


def require_components(root, game=True):
    result = components(root, game)
    if result["issues"]:
        raise RuntimeError(result["message"])


def atomic_write(path, text):
    if path.is_symlink():
        raise RuntimeError("隔离文件路径无效")
    if path.is_file() and path.read_bytes() == text.encode():
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="wb") as f:
        f.write(text.encode())
    os.replace(f.name, path)


def settings_dir(root):
    folder = root/"ESL/steam_settings"
    if folder.resolve() != folder:
        raise RuntimeError("ESL 必须位于隔离目录内")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def sync_broadcasts(root, peers, local=""):
    """The stock discovery file contains bare IPv4 addresses, one per line."""
    ips = []
    for peer in peers:
        addr = peer.get("virtualIp", "") if isinstance(peer, dict) else peer
        if not isinstance(addr, str):
            continue
        try:
            ip = ipaddress.IPv4Interface(addr).ip
        except (ValueError, TypeError):
            continue
        if (ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_reserved
                or not ip.is_private or str(ip) == local.split("/")[0] or str(ip) in ips):
            continue
        ips.append(str(ip))
    atomic_write(settings_dir(root)/"custom_broadcasts.txt", "".join(a+"\n" for a in ips))
    return ips


def prepare_esl(root):
    folder = settings_dir(root)
    main = folder/"configs.main.ini"
    if main.is_symlink():
        raise RuntimeError("ESL 配置不能是符号链接")
    content = main.read_text("utf-8-sig") if main.exists() else ""
    if re.search(r"(?im)^\s*listen_port\s*=", content):
        content = re.sub(r"(?im)^[ \t]*listen_port\s*=.*$", f"listen_port={PORT}", content)
    elif "[main::connectivity]" in content:
        content = content.replace("[main::connectivity]", f"[main::connectivity]\nlisten_port={PORT}")
    else:
        content += f"\n[main::connectivity]\nlisten_port={PORT}\n"
    atomic_write(main, content)
    broadcasts = folder/"custom_broadcasts.txt"
    if not broadcasts.exists():
        sync_broadcasts(root, [])
    for name in ("custom_broadcasts.txt", "configs.user.ini", "configs.overlay.ini"):
        if (folder/name).is_symlink():
            raise RuntimeError("ESL 配置不能是符号链接")


def steam_id(steam):
    """Only use Steam's selected account, never a caller-supplied lobby identity."""
    try:
        users = (steam/"config/loginusers.vdf").read_text("utf-8-sig")
        for uid, block in re.findall(r'"(7656119\d{10})"\s*\{([^{}]*)\}', users):
            if re.search(r'"MostRecent"\s*"1"', block, re.I):
                return uid
    except (OSError, UnicodeError):
        pass
    return ""


def preferences(settings):
    """Keep LAN preferences, never room names, secrets or URL credentials."""
    options = {k:settings[k] for k in (*FLAGS.values(), "noVirtualNic") if type(settings.get(k)) is bool}
    for key in ("nodeId", "playerName"):
        if isinstance(settings.get(key), str) and 0 < len(settings[key]) <= 48:
            options[key] = settings[key]
    if settings.get("manualRelays") is True:
        try:
            servers = validate_relays(settings.get("relayServers"))
            if servers and all(re.fullmatch(r"[\w]+://[\w.:\[\]-]+/?", server) for server in servers):
                options.update(manualRelays=True, relayServers=servers, pickedRelayServers=servers)
        except ValueError:
            pass
    return options


def save_preferences(root, settings):
    if root.resolve() != root:
        raise RuntimeError("LAN 运行目录无效")
    root.mkdir(mode=0o700 if os.name == "posix" else 0o777, exist_ok=True)
    atomic_write(root/"lan-options.json", json.dumps(preferences(settings)))


def bind_session(home, env, root, steam):
    env.update(HAJIMI_COMPAT=str(root), HAJIMI_LAN_SCRIPT=str(Path(__file__).resolve()),
               HAJIMI_STEAM=str(steam), HAJIMI_STEAM_ID=steam_id(steam))
    options = root/"lan-options.json"
    try:
        if options.is_file() and options.resolve() == options and options.stat().st_size <= 32768:
            saved = json.loads(options.read_text("utf8"))
            if isinstance(saved, dict):
                env["HAJIMI_LAN_OPTIONS"] = json.dumps(preferences(saved))
    except (ValueError, OSError, RecursionError):
        pass
    tools = home/"Network/EasyTier"
    tools.mkdir(parents=True)
    (home/"EldenNRLanHost.exe").symlink_to(Path(__file__).resolve())
    for name in TOOLS:
        if os.access(root/name, os.X_OK) and (root/name).resolve() == root/name:
            (tools/(name+".exe")).symlink_to(root/name)
    for name in (*CHECK_FILES, "Network/EasyTier/WinDivert64.sys"):
        if (root/name).is_file() and (root/name).resolve() == root/name:
            (home/name).symlink_to(root/name)
    if not components(root)["issues"]:
        try:
            prepare_esl(root)
        except (OSError, RuntimeError, UnicodeError):
            # A broken LAN installation must not block Steam rooms and account RPCs.
            return
        (home/"Compatibility").mkdir()
        (home/"Compatibility/ESL").symlink_to(root/"ESL", target_is_directory=True)


def steam_environment(env):
    return {k: v for k, v in env.items() if not k.upper().startswith("ELDENNR_LAN_")}


def launch_environment(root, env, uid, shim=False):
    if not re.fullmatch(r"76\d{15}", uid):
        raise ValueError()
    require_components(root)
    prepare_esl(root)
    result = steam_environment(env)
    esl = "Z:" + str(root/"ESL").replace("/", "\\")
    proxy = root/"ESL/lsteamclient.dll"
    if shim and (not proxy.is_file() or proxy.resolve() != proxy):
        raise RuntimeError("缺少可选的 lsteamclient.dll 代理")
    run_id = secrets.token_hex(16)
    work = root/"runs"/run_id
    if work.resolve() != work:
        raise RuntimeError("LAN 运行目录无效")
    work.mkdir(mode=0o700 if os.name == "posix" else 0o777, parents=True)
    result.update(WINEDLLOVERRIDES="steam_api64=n;steamclient64=n;lsteamclient=" + ("n" if shim else "d"),
                  WINEPATH=esl + (";"+env["WINEPATH"] if env.get("WINEPATH") else ""),
                  ELDENNR_LAN_MODE="esl", ELDENNR_LAN_STEAMID=uid,
                  ELDENNR_LAN_TOKEN=secrets.token_hex(32).upper(), ELDENNR_LAN_RUN_ID=run_id,
                  ELDENNR_LAN_RUN_ROOT="Z:" + str(work).replace("/", "\\"),
                  ELDENNR_LAN_BACKEND_DLL=esl+"\\steamclient64.dll")
    return result


def overlay_command(game, root, command, shim=False):
    # A disposable mount namespace supplies DLLs adjacent to the game executable.
    # bwrap resolves --ro-bind sources in the parent namespace before pivot_root.
    esl = root/"ESL"
    entries = {item.name: item for item in game.iterdir()}
    for name in ["steam_api64.dll", "steamclient64.dll", "steam_settings"] + (["lsteamclient.dll"] if shim else []):
        entries[name] = esl/name
    args = ["/usr/bin/bwrap", "--dev-bind", "/", "/", "--tmpfs", game]
    for name, source in entries.items():
        args.extend(["--ro-bind", source, game/name])
    return [*args, "--", *command]


def play(deck, choice, root, uid):
    # Give the unmodified launcher's final Popen a private adapter. Other threads
    # and the GTK fallback never see a patched module or a modified os.environ.
    spec = importlib.util.spec_from_file_location("_deck_lan_launch", deck.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    game = deck.STEAM/"common/ELDEN RING NIGHTREIGN/Game"
    shim = (root/"ESL/lsteamclient.dll").is_file()

    def spawn(cmd, *, cwd, env, **streams):
        child = launch_environment(root, env, uid, shim)
        return subprocess.Popen(overlay_command(game, root, cmd, shim), cwd=cwd, env=child, **streams)

    private.subprocess = SimpleNamespace(Popen=spawn)
    return private.play(choice, friends=False)


def runtime_config(source, port):
    config, count = re.subn(r'(?m)^rpc_portal\s*=.*$', f'rpc_portal = "127.0.0.1:{port}"', source)
    if count != 1 or not (0 < port < 65536):
        raise ValueError()
    return config


def run_worker(token, port):
    """Consume OneClickLanService's private TOML and ready/stop/restart protocol."""
    if sys.platform != "linux" or not re.fullmatch("[a-f0-9]{32}", token):
        return 2
    os.umask(0o077)
    home = Path(os.environ["HAJIMI_SESSION"])
    root = Path(os.environ["HAJIMI_COMPAT"])
    net = home/"Data/Network"
    parent = os.getppid()
    ready = net/f"ready-{token}.json"
    stop = net/f"stop-{token}.signal"
    restart = net/f"restart-{token}.signal"
    config = net/f"linux-{token}.toml"
    quitting = False

    def shutdown(*_):
        nonlocal quitting
        quitting = True

    def alive():
        return (not quitting and parent > 1 and os.getppid() == parent and home.is_dir()
                and not (home/"stop-deck").exists() and not stop.exists())

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        require_components(root, game=False)
        while alive():
            source = (net/f"runtime-{token}.toml").read_text("utf-8-sig")
            atomic_write(config, runtime_config(source, port))
            # CAP_NET_ADMIN belongs only to the native core. No sudo or shell.
            with subprocess.Popen([root/"easytier-core", "-c", config], cwd=net,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) as core:
                try:
                    if restart.exists():
                        restart.unlink()
                    atomic_write(ready, '{"restart":1}')
                    while alive() and not restart.exists():
                        if core.poll() is not None:
                            raise RuntimeError()
                        time.sleep(.15)
                finally:
                    if core.poll() is None:
                        core.terminate()
                        try:
                            core.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            core.kill()
        return 0
    except (OSError, RuntimeError, ValueError):
        if net.is_dir():
            atomic_write(net/f"error-{token}.txt", "EasyTier 启动失败，请检查 Linux 版本、TUN 和 CAP_NET_ADMIN")
        return 1
    finally:
        if (root/"ESL/steam_settings").is_dir():
            sync_broadcasts(root, [])
        config.unlink(missing_ok=True)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--worker":
        sys.exit(2)
    sys.exit(run_worker(sys.argv[2], int(sys.argv[3])))
