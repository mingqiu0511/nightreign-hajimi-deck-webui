"""RPC adapters. Windows always uses the isolated, in-memory preview."""
import base64
import copy
from datetime import datetime, timezone
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, unquote, urljoin, urlsplit
import uuid
import weakref

if __package__:
    from . import collect_logs, lan_compat
else:
    import collect_logs
    import lan_compat

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ("zh", "en", "zh-TW", "ja")
CONFIGS = {
    "nighter": dict(unlockDeepNight=False, deepNightLevel=1, bypassOnlineCheck=False, superNightLordList=[]),
    "seamless": dict(healthScaling=100, damageScaling=100, postureScaling=100),
    "revenant.logging": dict(enabled=False),
    "fpsfov": dict(fpsEnabled=False, fpsLimit=60, fovEnabled=False, fovValue=0),
    "damagemeter.effects": dict(hideSelf=0, hideTeam=0, fadeSelf=0, fadeTeam=0),
    "redirector": dict(serverUrl="", password="", customShardName="", useAltSave=False),
}

# These are launcher-data files. They are deliberately rooted below Data and
# never resolved through the game directory or a profile save directory.
MOD_FILE_CANDIDATES = {
    "nighter": (
        "Runtime/Native/Nighter/settings.ini",
        "Runtime/Native/Nighter/nighter_settings.ini",
        "Runtime/Native/NightreignMod/settings.ini",
    ),
    "seamless": ("Runtime/Native/SeamlessCoop/nrsc_settings.ini",),
    "revenant.logging": (
        "Runtime/Native/RevenantFix/RevenantFix.ini",
        "Runtime/Native/Revenant/Revenant.ini",
        "Runtime/Native/Revenant/logging.json",
    ),
    "fpsfov": (
        "Runtime/Native/FPSFOV/NightreignFPSFOV/config.ini",
        "Runtime/Native/FPSFOV/config.ini",
    ),
    "damagemeter.effects": (
        "Runtime/Native/DamageMeter/DamageMeter.ini",
        "Runtime/Native/DamageMeter/effects.json",
        "Runtime/Native/DamageMeter/config.json",
    ),
    "redirector": (
        "Runtime/Native/ServerRedirector/config.json",
        "Runtime/Native/ServerRedirector/settings.json",
    ),
    "hud.layout": (
        "Runtime/Native/HudLayout/config.json",
        "Runtime/Native/HUD/config.json",
    ),
    "coop.guard": (
        "Runtime/Native/CoopGuard/config.json",
        "Runtime/Native/CoopGuard/settings.json",
    ),
}

STORAGE_TARGETS = {
    "storage.clearCache": "RuntimeCache",
    "storage.clearLogs": "Logs",
    "storage.clearStickers": "Lobby/Stickers",
    "storage.clearExports": "Diagnostics",
    "storage.clearCrashDumps": "CrashDumps",
}


class CommandError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def unsupported(message="此功能暂不支持 Steam Deck"):
    raise CommandError("NOT_SUPPORTED_ON_DECK", message)


def require(test, message="参数无效"):
    if not test:
        raise CommandError("INVALID_ARGUMENT", message)


def now():
    return datetime.now(timezone.utc).isoformat()


def document(path, fallback):
    if path.is_file() and not path.is_symlink():
        return json.loads(path.read_bytes())
    return fallback


def local_urls(value):
    if isinstance(value, str):
        if value.startswith("data:"):
            return value
        return re.sub(r"https://(theme|skinshow)\.nightreign\.local/",
                      lambda m: "/__"+m[1].lower()+"__/", value, flags=re.I)
    if isinstance(value, list):
        return [local_urls(x) for x in value]
    if isinstance(value, dict):
        return {k: local_urls(v) for k, v in value.items()}
    return value


def camel(value):
    if isinstance(value, list):
        return [camel(x) for x in value]
    if isinstance(value, dict):
        return {k[:1].lower()+k[1:]: camel(v) for k, v in value.items()}
    return value


def size(path):
    if path.is_symlink() or not path.is_dir():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if not f.is_symlink() and f.is_file())


def _safe_child(root, relative):
    """Return a regular path below root without following a symlink."""
    root = Path(root)
    try:
        if root.is_symlink():
            return None
        current = root
        for part in Path(relative).parts:
            current = current/part
            if current.is_symlink():
                return None
        try:
            current.resolve(strict=False).relative_to(root.resolve(strict=False))
        except ValueError:
            return None
        return current
    except (OSError, ValueError):
        return None


def _decode_text(raw):
    encodings = ("utf-8-sig", "utf-16", "gb18030", "utf-8") if raw.startswith(
        b"\xef\xbb\xbf") else ("utf-8", "utf-16", "gb18030")
    for encoding in encodings:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace"), "utf-8"


def _atomic_bytes(path, data):
    path = Path(path)
    if path.is_symlink():
        raise CommandError("INVALID_ARGUMENT", "配置文件不能是符号链接")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name+".tmp-", delete=False) as temp:
        temp.write(data)
        temporary = Path(temp.name)
    try:
        if os.name == "posix" and (path.name == "webui-config.json" or
                                    path.suffix.lower() in {".enc", ".cred", ".dpapi"}):
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _ini_value(value):
    value = value.strip()
    lower = value.lower()
    if lower in ("true", "false"):
        return lower == "true"
    try:
        return int(value)
    except ValueError:
        return value


def _format_ini(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(map(str, value))
    return str(value)


SKIN_QUERIES = {
    "skins.list", "skins.library", "skins.library.check", "skins.user.list", "skins.portable.list",
    "skins.shop", "skins.art", "skins.motion", "skins.credits", "skins.netdisk",
}
ONLINE_SKIN_READS = {"skins.hdSize"}
ONLINE_SKIN_WRITES = {"skins.get", "skins.portable.get", "skins.portable.remove"}
REDEEM_COMMANDS = {"skins.redeem.start", "skins.redeem.status", "skins.redeem.cancel"}
SELF_UPDATE_COMMANDS = {"deck.selfUpdate.check", "deck.selfUpdate.apply", "deck.selfUpdate.status"}
SELF_UPDATE_ASSET = "HajimiDeck-WebUI-Release.tar.gz"
SELF_UPDATE_API = "https://api.github.com/repos/mingqiu0511/nightreign-hajimi-deck-webui/releases/latest"
SELF_UPDATE_HOSTS = {
    "api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
}
SOCIAL = ("account.", "lobby.", "records.", "sponsor.", "lan.", "special.", "deck.",
          "ratings.", "surveys.", "feedback.")
ROOM_COMMANDS = {
    "lobby.host", "lobby.update", "lobby.close", "lobby.kick", "lobby.host.give", "lobby.room",
    "lobby.join", "lobby.join.status", "lobby.join.cancel", "lobby.chat", "lobby.chat.send",
    "lobby.match.start", "lobby.match.status", "lobby.match.answer", "lobby.match.cancel",
    "lobby.tags.set", "lobby.tags.mine", "lobby.fixed.save", "lobby.fixed.enter",
    "lobby.player.run", "lobby.avatar.set", "lobby.voice.set", "lobby.shout",
    "lobby.group.create", "lobby.group.join", "lobby.group.members", "lobby.group.act",
    "lobby.emote.upload", "lobby.emote.delete", "lobby.report", "lobby.taken",
    "lobby.appeal", "lobby.banappeal",
}
LAN_COMMANDS = {
    "lan.status", "lan.save", "lan.room.copy", "lan.room.import", "lan.start", "lan.stop", "lan.route",
    "lan.relays.catalog", "lan.relays.load", "lan.relays.probe", "lan.components.check", "lan.party.status",
    "special.status", "special.enter", "special.exit", "special.identity.save", "special.resume",
    "special.prepareGame",
}
CACHED = {
    "account.status", "account.friends", "account.inbox", "account.messages", "lobby.list",
    "lobby.me", "lobby.hall.channels", "lobby.emotes", "lobby.mates", "sponsor.claims",
    "sponsor.picks", "storage.status", "saves.cloud.status",
} | (SKIN_QUERIES - {"skins.library.check"})
READS = CACHED | SKIN_QUERIES | ONLINE_SKIN_READS | {"skins.redeem.status", "skins.redeem.cancel"} | {
    "lobby.hall", "lobby.player", "lobby.feedbackPass",
    "lobby.room", "lobby.chat", "lan.components.check", "lan.relays.catalog", "lan.relays.load",
    "lobby.fixed", "lobby.blocks", "lobby.presence", "lobby.tags.mine", "records.list", "records.read",
    "skins.launchCheck", "skins.inspect", "skins.user.inspect",
    "saves.characters", "updates.settings", "updates.overview", "updates.components",
    "updates.servers.check", "updates.launcher.auto", "settings.get", "themes.list", "themes.title", "logs.list",
    "integrity.quick", "surveys.context", "launch.preflight", "launch.preview",
    "launch.runningProcesses", "launch.dllPolicy", "launch.regulationCheck",
    "ratings.query", "ratings.board", "feedback.tracker", "feedback.config",
} | {"deck.selfUpdate.check", "deck.selfUpdate.status"}

ACCOUNT_SOCIAL = {
    "account.friends.add", "account.friends.act", "account.friends.invite", "account.friends.note",
    "account.invite.dismiss", "account.dms.send", "account.messages.read", "account.messages.delete",
}
SOCIAL_READS = {"ratings.query", "ratings.board", "surveys.context", "feedback.tracker", "feedback.config"}
SOCIAL_WRITES = {"ratings.rate", "surveys.submit"}


def read_only(command, payload):
    if command == "account.dms":
        return not payload.get("read")
    if command == "lobby.tags":
        return payload.get("tags") is None
    if command == "account.messages.read":
        return False
    return command in READS or command.endswith((".status", ".read"))


def file_version(path):
    try:
        st = path.lstat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_mode
    except FileNotFoundError:
        return None


def runtime_root():
    runtime = Path("/run/user")/str(os.getuid())
    require(runtime.stat().st_uid == os.getuid() and not runtime.is_symlink())
    return runtime


def prepare_home(home, release):
    data = home/"Data"
    (data/"Runtime").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(release, data/"Runtime/release-version.json")
    feed = ROOT/"LauncherMaintenance/update-feed.json"
    if feed.is_file() and not feed.is_symlink():
        (home/"LauncherMaintenance").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(feed, home/"LauncherMaintenance/update-feed.json")
    return dict(PATH="/usr/bin:/bin", HOME=str(home), XDG_CONFIG_HOME=str(home/"config"),
                HAJIMI_SESSION=str(home), LANG="C.UTF-8", DOTNET_CLI_TELEMETRY_OPTOUT="1")


class DeckWorker:
    """One private runtime and one ordered JSON-lines stream per vault generation."""
    startup_backoff = 0
    process_group = False
    call_timeout = 65

    def __init__(self):
        self.process = self.directory = self.version = None
        self.failed_start = None
        self.serial = 0
        self.warm_pending = True
        self.lock = threading.RLock()

    def kill(self, proc):
        # bwrap can be a supervisor. On timeout its child may still hold the
        # response pipe open, so stop the private group, never the server's.
        if self.process_group and sys.platform == "linux":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()

    def stop(self):
        with self.lock:
            self.warm_pending = False
            self.failed_start = None
            self.version = None
            proc, self.process = self.process, None
            if proc is not None:
                try:
                    proc.stdin.close()
                    proc.wait(timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    self.kill(proc)
                    proc.wait()
                finally:
                    proc.stdout.close()
            if self.directory:
                self.directory.cleanup()
                self.directory = None

    def generation(self, bridge):
        return bridge.session_version()

    def start(self, bridge, version):
        self.directory = tempfile.TemporaryDirectory(prefix="hajimi-worker-", dir=runtime_root())
        home = Path(self.directory.name)
        env = prepare_home(home, bridge.update.release())
        lan_compat.bind_session(home, env, bridge.compat, bridge.deck.STEAM.parent)
        records = bridge.deck.RECORDS
        require(records.resolve() == records)
        local = home/"Data/Runtime/Native/DamageMeter"
        local.mkdir(parents=True)
        (local/"Records").symlink_to(records, target_is_directory=True)
        self.spawn(bridge, version, home, env, [ROOT/"dotnet/dotnet", bridge.extra, "--worker"])

    def spawn(self, bridge, version, home, env, command):
        key = ""
        if not bridge.preview and bridge.signed():
            from session_key import get
            key = get(ROOT)
            shutil.copyfile(bridge.deck.VAULT, home/"account.enc")
        require(self.generation(bridge) == version, "账号或皮肤库已变化，请刷新重试")
        self.process = subprocess.Popen(command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=home, env=env, text=True, encoding="utf8", bufsize=1,
            start_new_session=self.process_group and sys.platform == "linux")
        self.process.stdin.write(json.dumps(dict(key=key))+"\n")
        self.version = version

    def call(self, bridge, command, payload):
        with self.lock:
            for attempt in range(2):
                version = self.generation(bridge)
                if self.failed_start and self.failed_start[0] == version and time.monotonic() < self.failed_start[1]:
                    raise CommandError("WORKER_UNAVAILABLE", "皮肤服务启动失败，稍后自动重试")
                starting = self.process is None or self.process.poll() is not None or self.version != version
                if starting:
                    self.stop()
                    try:
                        self.start(bridge, version)
                    except Exception:
                        self.stop()
                        if self.startup_backoff:
                            self.failed_start = version, time.monotonic()+self.startup_backoff
                        raise
                proc = self.process
                self.serial += 1
                request = dict(id=self.serial, command=command, payload=payload)
                timer = threading.Timer(self.call_timeout, self.kill, (proc,))
                timer.daemon = True
                timer.start()
                try:
                    proc.stdin.write(json.dumps(request)+"\n")
                    proc.stdin.flush()
                    reply = json.loads(proc.stdout.readline().lstrip("\ufeff"))
                    if not isinstance(reply, dict) or reply.get("id") != self.serial:
                        raise ValueError
                    if reply.get("ok") is True:
                        return reply["data"]
                    if reply.get("code") == "NOT_SUPPORTED_ON_DECK":
                        unsupported()
                    raise CommandError("COMMAND_FAILED", "原版组件未完成操作，请检查版本、输入及连接")
                except (OSError, ValueError, KeyError):
                    self.stop()
                    # Retry a broken live pipe once, but never launch another
                    # cold worker per page query if the executable cannot start.
                    if starting and self.startup_backoff:
                        self.failed_start = version, time.monotonic()+self.startup_backoff
                        raise CommandError("WORKER_UNAVAILABLE", "皮肤服务启动失败，请检查掌机组件") from None
                    # A lost response may mean a write was already committed.
                    if attempt or not read_only(command, payload) or not timer.is_alive():
                        raise CommandError("COMMAND_FAILED", "掌机服务连接中断，请刷新状态") from None
                finally:
                    timer.cancel()


class PreviewDirectory:
    """Inherit the Windows temp folder's ACL (explicit 0700 can exclude a sandbox)."""
    def __init__(self):
        folder = Path(tempfile.gettempdir())/("hajimi-skins-"+uuid.uuid4().hex)
        folder.mkdir()
        self.name = str(folder)

    def cleanup(self):
        shutil.rmtree(self.name)


class SkinWorker(DeckWorker):
    """Read the active inventory through the original launcher, away from the live installation."""
    startup_backoff = 5
    process_group = True

    def generation(self, bridge):
        # Only watch the inputs. The service writes catalog/media into its private
        # directory and those writes must never invalidate its own process.
        source = bridge.skin_source()
        return (bridge.session_version(), source, file_version(source), file_version(source/"installed.json"),
                file_version(source/"catalog.json"), file_version(source/"_user/user-skins.json"),
                file_version(bridge.data/"Skins/catalog.json"), file_version(source/".show"),
                file_version(bridge.data/"Skins/.show") if source != bridge.data/"Skins" else None,
                file_version(source/"licenses"), file_version(source/"_portable"),
                file_version(bridge.panel/"outfits"))

    @staticmethod
    def copy_file(src, target):
        if src.is_file() and not src.is_symlink() and not src.parent.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)

    def start(self, bridge, version):
        source = version[1]
        require(not source.is_symlink())
        self.directory = (PreviewDirectory() if bridge.preview else
                          tempfile.TemporaryDirectory(prefix="hajimi-skins-", dir=runtime_root()))
        home = Path(self.directory.name)
        data = home/"Data"
        dest = data/"Skins"
        (dest/".show").mkdir(parents=True)
        # The launcher may refresh its signed catalog and preview cache. Only these
        # private copies are writable. Do not stage loose .nrskin drop files.
        for base in dict.fromkeys((bridge.data/"Skins", source)):
            if base.is_symlink():
                continue
            self.copy_file(base/"catalog.json", dest/"catalog.json")
            for media in (base/".show").glob("*"):
                if media.suffix.lower() in (".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".mp4", ".webm"):
                    self.copy_file(media, dest/".show"/media.name)
        for file in source.glob("*.json"):
            if file.name != "catalog.json":
                self.copy_file(file, dest/file.name)
        self.copy_file(bridge.data/"skin-colorway-size-v1.json", data/"skin-colorway-size-v1.json")
        if bridge.preview:
            # No account, network, game launch or imports in the Windows preview.
            env = dict(os.environ, HAJIMI_SESSION=str(home), HAJIMI_PREVIEW_DATA=str(bridge.data.resolve()))
            for name in ("release-version.json", "runtime-manifest.json"):
                self.copy_file(bridge.data/"Runtime"/name, data/"Runtime"/name)
            for pattern in ("outfits/*.json", "art/*.webp", "icons/*.png", "revoked.txt", "accessories.json"):
                for file in bridge.panel.glob(pattern):
                    self.copy_file(file, data/file.relative_to(bridge.data))
            command = ["dotnet", bridge.extra, "--skin-preview"]
        else:
            env = prepare_home(home, bridge.update.release())
            self.copy_file(bridge.data/"Runtime/runtime-manifest.json", data/"Runtime/runtime-manifest.json")
            # PR_SET_PDEATHSIG tracks the *thread* that spawned bwrap. HTTP
            # handlers and the warmup thread are short-lived. DeckRpc instead
            # exits on stdin EOF when the server stops or the parent exits.
            (data/"Runtime/Native").mkdir()
            command = ["/usr/bin/bwrap", "--ro-bind", "/", "/",
                       "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--bind", home, home,
                       "--ro-bind", bridge.skins.NATIVE, data/"Runtime/Native"]
            for folder in source.glob("*"):
                if folder.name != ".show" and not folder.is_symlink() and folder.is_dir():
                    (dest/folder.name).mkdir()
                    command.extend(["--ro-bind", folder, dest/folder.name])
            command.extend(["--chdir", home, ROOT/"dotnet/dotnet", bridge.extra, "--skins"])
        self.spawn(bridge, version, home, env, command)


class RedeemWorker(DeckWorker):
    """Online skin service with the staged wardrobe as its only writable data."""
    startup_backoff = 5
    process_group = True
    call_timeout = 310

    def __init__(self, slot):
        super().__init__()
        self.slot = Path(slot)

    def generation(self, bridge):
        return bridge.session_version(), str(self.slot), file_version(self.slot)

    def start(self, bridge, version):
        require(not bridge.preview and self.slot.is_dir() and not self.slot.is_symlink())
        staged_skins = self.slot/"Skins"
        require(staged_skins.is_dir() and not staged_skins.is_symlink())
        self.directory = tempfile.TemporaryDirectory(prefix="hajimi-redeem-", dir=runtime_root())
        home = Path(self.directory.name)
        data = home/"Data"
        (data/"Runtime/Native").mkdir(parents=True)
        (data/"Skins").mkdir()
        env = prepare_home(home, bridge.update.release())
        lan_compat.bind_session(home, env, bridge.compat, bridge.deck.STEAM.parent)
        records = bridge.deck.RECORDS
        require(records.resolve() == records)
        local = data/"Runtime/Native/DamageMeter"
        local.mkdir(parents=True)
        (local/"Records").symlink_to(records, target_is_directory=True)
        # Omit --die-with-parent: PR_SET_PDEATHSIG fires when the short-lived
        # _redeem_start thread exits on Linux. process_group=True handles cleanup.
        command = ["/usr/bin/bwrap", "--ro-bind", "/", "/",
                   "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
                   "--bind", home, home,
                   "--bind", staged_skins, data/"Skins",
                   "--ro-bind", bridge.skins.NATIVE, data/"Runtime/Native",
                   "--ro-bind", bridge.update.release(), data/"Runtime/release-version.json",
                   "--chdir", home, ROOT/"dotnet/dotnet", bridge.extra, "--skins-online"]
        # Deliberately keep the network namespace shared. The service must reach
        # the original feed and account endpoints while its files stay staged.
        self.spawn(bridge, version, home, env, command)


class _NoUpdateRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(request.full_url, code, "redirect disabled", headers, fp)


def _update_version(value):
    value = str(value or "0.0.0").strip()
    value = re.sub(r"^[vV]", "", value)
    numbers = re.findall(r"\d+", value)
    return tuple(int(item) for item in numbers) if numbers else (0,)


def _update_version_text(path):
    try:
        value = path.read_text("utf-8").strip()
    except (OSError, UnicodeError):
        value = "0.0.0"
    return value or "0.0.0"


def _update_mirror_url(url):
    mirror = os.environ.get("HAJIMI_UPDATE_MIRROR", "").strip()
    if not mirror:
        return url
    parts = urlsplit(mirror)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("HAJIMI_UPDATE_MIRROR must be an HTTPS URL")
    return mirror.rstrip("/") + "/" + url.lstrip("/")


def _allowed_update_url(raw):
    if not isinstance(raw, str) or len(raw) > 4096:
        return False
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return False
    try:
        if parts.port not in (None, 443):
            return False
    except ValueError:
        return False
    hostname = parts.hostname.lower().rstrip(".")
    if hostname in SELF_UPDATE_HOSTS:
        return True
    mirror = os.environ.get("HAJIMI_UPDATE_MIRROR", "").strip()
    if mirror:
        mirror_parts = urlsplit(mirror)
        return (mirror_parts.scheme == "https" and bool(mirror_parts.hostname) and
                hostname == mirror_parts.hostname.lower().rstrip("."))
    return False


def _allowed_update_api_url(raw):
    """Allow an HTTPS API override while keeping credentials and odd ports out."""
    try:
        parsed = urlsplit(str(raw))
    except ValueError:
        return False
    return (parsed.scheme == "https" and bool(parsed.hostname) and
            not parsed.username and not parsed.password and
            parsed.port in (None, 443))


def _safe_update_tar_extract(archive, destination):
    destination = Path(destination).resolve()
    with tarfile.open(archive, "r:gz") as bundle:
        members = []
        for member in bundle.getmembers():
            name = member.name.replace("\\", "/")
            path = Path(name)
            if not name or path.is_absolute() or ".." in path.parts:
                raise ValueError("release archive contains an unsafe path")
            if member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                raise ValueError("release archive contains an unsafe entry")
            target = (destination / path).resolve()
            if not target.is_relative_to(destination):
                raise ValueError("release archive escapes its temporary directory")
            members.append(member)
        for member in sorted(members, key=lambda item: (not item.isdir(), item.name.count("/"))):
            target = destination / Path(member.name.replace("\\", "/"))
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                try:
                    target.chmod(0o755)
                except OSError:
                    pass
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = bundle.extractfile(member)
            if source is None:
                raise ValueError("release archive contains an unreadable file")
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            try:
                target.chmod(0o644)
            except OSError:
                pass


def _checksum_entries(path):
    entries = []
    for line in Path(path).read_text("utf-8").splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+[* ](.+?)\s*$", line)
        if match:
            entries.append((match.group(1).lower(), match.group(2).replace("\\", "/")))
    return entries


_GITHUB_API_LATEST_RE = re.compile(
    r"^https://api\.github\.com/repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases/latest/?$"
)


def _github_repo_from_api(api_url):
    match = _GITHUB_API_LATEST_RE.match(str(api_url or "").strip())
    if not match:
        return None
    repo = match.group(1)
    if ".." in repo.split("/"):
        return None
    return repo


class _GitHubReleasePageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.published_at = ""
        self._in_title = False
        self._title_parts = []
        self._in_body = False
        self._body_depth = 0
        self._skip_depth = 0
        self._body_parts = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if not self.published_at and tag == "relative-time" and attr.get("datetime"):
            self.published_at = attr["datetime"].strip()
        if not self.title and not self._in_title and tag == "h1" and attr.get("data-view-component") == "true":
            self._in_title = True
            self._title_parts = []
            return
        if self._in_body:
            if tag in ("script", "style"):
                self._skip_depth += 1
                return
            if tag == "div":
                self._body_depth += 1
            elif tag == "br":
                self._body_parts.append("\n")
            elif tag == "li":
                self._body_parts.append("\n- ")
            elif tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "tr"):
                self._body_parts.append("\n")
            return
        if not self._body_parts and tag == "div" and "markdown-body" in classes:
            self._in_body = True
            self._body_depth = 1

    def handle_endtag(self, tag):
        if self._in_title and tag == "h1":
            self._in_title = False
            self.title = re.sub(r"\s+", " ", "".join(self._title_parts)).strip()
            return
        if not self._in_body:
            return
        if tag in ("script", "style") and self._skip_depth:
            self._skip_depth -= 1
            return
        if tag == "div":
            self._body_depth -= 1
            if self._body_depth <= 0:
                self._in_body = False
            return
        if tag in ("p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "ul", "ol", "tr"):
            self._body_parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)
        elif self._in_body and not self._skip_depth:
            self._body_parts.append(data)

    def notes_text(self):
        lines = [line.rstrip() for line in "".join(self._body_parts).replace("\r\n", "\n").splitlines()]
        compact = []
        blank = False
        for line in lines:
            if not line.strip():
                if compact and not blank:
                    compact.append("")
                blank = True
            else:
                compact.append(line)
                blank = False
        return "\n".join(compact).strip()[:8000]


class Bridge:
    def __init__(self, webroot, preview=False, emit=lambda *_: None, close=lambda: None):
        self.preview = preview or sys.platform != "linux"
        self.webroot = Path(webroot)
        self.data = self.webroot.parent/"Data" if self.preview else ROOT/"Data"
        self.themes = self.data/"Themes"
        self.preview_game = Path("Game")
        self.emit, self.close = emit, close
        self.lock = threading.RLock()
        self.profile_lock = threading.RLock()
        self.feed_lock = threading.Lock()
        self.feed_ready = None
        self.update_options = dict(keepBackup=True, downloadDirectory="", autoDeleteDownloads=False)
        self.gate = threading.Lock()
        self.cancel = threading.Event()
        self.phase = "idle"
        self.proc = None
        self.start_time = 0
        self.message = ""
        self.logs = []
        self.zoom = 1.0
        self.choice = "V24"
        self.language = "zh"
        self.low = False
        self.config = {}
        self.webui_config_path = Path.home()/"HajimiDeck"/"webui-config.json"
        self.webui_config = self._load_webui_config()
        self.options = dict(autoSync=False, autoUpdate=False, friends=False)
        self.preview_user = ""
        self.account_preview = {}
        self.lobby_tags_preview = {"tags": {}, "mine": [], "ties": [], "picks": 0,
                                   "title": "", "titleMin": 0, "metDays": 0}
        self.lobby_fixed_preview = {"name": "", "password": ""}
        self.cloud_revision = None
        self.worker = DeckWorker()
        self.compat = ROOT/"compat"
        self.room_kind = ""
        self.lan_preview = lan_compat.defaults()
        weakref.finalize(self, self.worker.stop)
        self.social_lock = threading.RLock()
        self.cache_lock = threading.Lock()
        self.skin_worker = SkinWorker()
        weakref.finalize(self, self.skin_worker.stop)
        self.redeem_lock = threading.RLock()
        self.redeem_worker = None
        self.redeem_stage = None
        self.redeem_slot = None
        self.redeem_previous = None
        self.redeem_thread = None
        self.redeem_request_finished = False
        self.redeem_state = self._redeem_idle()
        weakref.finalize(self, self._stop_redeem)
        self.self_update_lock = threading.RLock()
        self.self_update_thread = None
        self.self_update_status = dict(
            state="idle", message="", bytesDone=0, bytesTotal=0,
            currentVersion=_update_version_text(ROOT/"webui/VERSION"),
            targetVersion="", error="", canRestart=False,
        )
        self.cache = {}
        self.epoch = 0
        self.recent_errors = []
        self._error_lock = threading.Lock()
        self.inventory_cache = None
        self.profile_cache = None
        self.extra = ROOT/"webui/app/DeckWeb.dll"
        if not self.preview:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            import deck, deck_update, autosync, lowvram, saves, cloud, deck_skins
            self.deck, self.update, self.auto, self.vram = deck, deck_update, autosync, lowvram
            self.saves, self.cloud, self.skins = saves, cloud, deck_skins
            self.options.update(autoSync=autosync.enabled(), autoUpdate=deck_update.enabled())
        self.release = document(self.data/"Runtime/release-version.json" if self.preview else self.update.release(),
                                dict(contentVersion="2.8.1", version="2.8.1", channel="stable",
                                     previewSequence=0, releaseId="2.8.1-stable-0"))
        self.version = document(self.webroot/"assets/ui-build.json", {}).get("version", "1.2.9")
        self.start_warmup()

    def _load_webui_config(self):
        if self.preview or self.webui_config_path.is_symlink() or not self.webui_config_path.is_file():
            return {}
        try:
            value = json.loads(self.webui_config_path.read_text("utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, UnicodeError):
            return {}

    def _save_webui_config(self):
        if self.preview:
            return
        _atomic_bytes(self.webui_config_path,
                      json.dumps(self.webui_config, ensure_ascii=False, indent=2).encode("utf-8"))

    def _config_section(self, name, default=None):
        value = self.webui_config.get(name, default if default is not None else {})
        return copy.deepcopy(value) if isinstance(value, dict) else copy.deepcopy(default or {})

    def _set_config_section(self, name, value):
        require(isinstance(value, dict))
        self.webui_config[name] = copy.deepcopy(value)
        self._save_webui_config()

    def start_warmup(self):
        if self.preview or not self.extra.is_file():
            return
        # Yield to Server's socket setup and the initial page request.
        task = threading.Timer(0.15, self._warmup)
        task.name = "deck-warmup"
        task.daemon = True
        task.start()
        return task

    def _warmup(self):
        if sys.platform == "linux":
            try:
                tid = threading.get_native_id()
                os.setpriority(os.PRIO_PROCESS, tid, max(5, os.getpriority(os.PRIO_PROCESS, tid)))
            except OSError:
                pass
        for worker in (self.skin_worker, self.worker):
            if not worker.lock.acquire(blocking=False):
                continue
            try:
                # A foreground call or server_close may already have won.
                if not worker.warm_pending:
                    continue
                worker.warm_pending = False
                worker.call(self, "deck.warmup", {})
                if worker is self.skin_worker:
                    for command in ("skins.list", "skins.user.list", "skins.library"):
                        self.handle_command(command, {})
            except Exception as exc:
                # Never echo credentials, payloads or subprocess output.
                print(f"{type(worker).__name__} warmup: {type(exc).__name__}", file=sys.stderr)
            finally:
                worker.lock.release()

    def skin_source(self):
        slot = None if self.preview else self.skins.active()
        return (slot or self.data)/"Skins"

    @property
    def skinshow(self):
        # Never expose the slot itself, manifests, licenses or the private account.
        worker = self.skin_worker
        directory, version = worker.directory, worker.version
        if directory and version and version[1] == self.skin_source():
            return Path(directory.name)/"Data/Skins/.show"
        show = self.skin_source()/".show"
        if not show.is_dir():
            show = self.data/"Skins/.show"
        return show

    @property
    def panel(self):
        return self.data/"Runtime/Native/WardrobePanel/WardrobePanel"

    def profiles(self):
        if not self.profile_cache:
            path = ROOT/"profile-v1.json"
            if self.preview:
                folder = self.data/"Profiles"
                ident = document(folder/"index-v1.json", {}).get("activeProfileId", "")
                path = folder/(ident if re.fullmatch("[a-zA-Z0-9_-]+", ident) else "_")/"profile-v1.json"
            src = document(path, dict(schemaVersion=1, name="HajimiDeck", mode="standard",
                                      expertArgumentTemplate="", canDetachBundles=False,
                                      nativePlugins=[], contentMods=[]))
            items = []
            for code in ("V24",):
                row = copy.deepcopy(src)
                row.update(id=code, name=f"{src['name']} · {code}")
                if not self.preview:
                    try:
                        names = self.deck.names_for(self.deck.PROFILE.read_text(), code)
                    except (OSError, ValueError, KeyError):
                        names = ()
                    for entry in row["nativePlugins"]:
                        entry["enabled"] = Path(entry["managedRelativePath"].replace("\\", "/")).name in names
                        entry["locked"] = True
                items.append(row)
            self.profile_cache = items
        active = next(p for p in self.profile_cache if p["id"] == self.choice)
        return dict(activeProfile=active, profiles=self.profile_cache)

    def runtime(self):
        issues = [] if self.preview else self.deck.readiness()
        return dict(canLaunch=not issues, message="，".join(issues), components=[])

    def game_path(self):
        game = self.preview_game if self.preview else self.deck.STEAM/"common/ELDEN RING NIGHTREIGN/Game"
        return dict(gameDirectory=str(game), exists=self.preview or (game/"nightreign.exe").is_file(),
                    executablePath=str(game/"nightreign.exe"), message="", setupCompleted=True)

    def snapshot(self):
        mods = document(self.data/"Mods/library-v1.json", {}).get("mods", [])
        return dict(profiles=self.profiles(), runtime=self.runtime(), gamePath=self.game_path(),
                    mods=dict(mods=mods, fileResolutions=[], recoveryNotices=[]), logs=list(self.logs),
                    dataRoot=str(self.data), appVersion=self.version, notices=[])

    def handle_command(self, command, payload):
        try:
            require(isinstance(command, str) and isinstance(payload, dict))
            if command == "launch.cancelPreparation":
                with self.gate:
                    if self.phase == "preparing":
                        self.cancel.set()
                        return dict(message="已请求取消", cancelled=True)
                    if self.phase == "waiting-game":
                        self.cancel.set()
                        self._stop_launch_processes()
                        return dict(message="已请求终止本次启动", cancelled=True)
                return dict(message="没有正在准备的启动", cancelled=False)
            if command == "launch.status":
                return self.status()
            if command == "diagnostics.collectReport":
                return self.collect_diagnostic_report(payload)
            if command.startswith("window."):
                return self.window(command, payload)
            # Rendering the shell must not wait for a cloud transfer or account lookup.
            if command in ("app.initialize", "mods.list"):
                with self.profile_lock:
                    return local_urls(self.dispatch(command, payload))
            if command in ("storage.status", "backups.list", "maintenance.status", "logs.list",
                           "themes.list", "proxy.read", "diagnostics.settings.read"):
                if command in CACHED:
                    return self.cached(command, payload, self.profile_lock)
                return local_urls(self.dispatch(command, payload))
            if command == "updates.feed.check":
                return local_urls(self.updates(command, payload))
            if command in ("account.login", "account.logout", "account.syncRecords"):
                # Vault replacement and cloud/game operations must not overlap.
                with self.lock, self.social_lock:
                    return local_urls(self.write(command, payload))
            guard = self.social_lock if command.startswith(SOCIAL) else self.lock
            if command in SKIN_QUERIES:
                guard = self.skin_worker.lock
            if command in CACHED:
                return self.cached(command, payload, guard)
            with guard:
                if command == "skins.library.check":
                    # Refresh the account snapshot inside the SAME SkinLibrary.
                    try:
                        return local_urls(self.dispatch(command, payload))
                    finally:
                        self.invalidate(skins_only=True)
                if command.startswith("profiles."):
                    with self.profile_lock:
                        return local_urls(self.write(command, payload))
                if read_only(command, payload):
                    return local_urls(self.dispatch(command, payload))
                return local_urls(self.write(command, payload))
        except CommandError as exc:
            if exc.code not in ("UNSUPPORTED", "NOT_FOUND"):
                self._record_error(command, exc.code, str(exc))
            raise
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError) as exc:
            self._record_error(command, exc, str(exc))
            raise CommandError("INVALID_ARGUMENT", "参数或本地数据格式不正确") from None
        except Exception as exc:
            # Do not echo subprocess output, private messages or credentials.
            self._record_error(command, exc, str(exc))
            message = str(exc) if type(exc) is RuntimeError else "操作未完成，请检查掌机组件及网络状态"
            raise CommandError("COMMAND_FAILED", message) from None

    def session_version(self):
        if self.preview:
            return self.preview_user
        return file_version(self.deck.VAULT), file_version(ROOT/"session.cred"), file_version(self.extra)

    def invalidate(self, skins_only=False):
        with self.cache_lock:
            if skins_only:
                for key in list(self.cache):
                    if key[0] in SKIN_QUERIES or key[0] == "sponsor.picks":
                        del self.cache[key]
            else:
                self.cache.clear()
            self.inventory_cache = None
            self.epoch += 1

    def write(self, command, payload):
        self.invalidate()
        try:
            return self.dispatch(command, payload)
        finally:
            if command == "account.logout":
                self.worker.stop()
            if command in ("account.login", "account.logout"):
                self.room_kind = ""
            # These two operations switch slots and already read the replacement
            # inventory before returning. Keep that freshly staged worker alive.
            reloaded = command in ("skins.install", "skins.setEnabled")
            if ((command.startswith("skins.") and not reloaded) or command.startswith("sponsor.")
                    or command in ("account.logout", "account.login")):
                self.skin_worker.stop()
            self.invalidate()

    def cached(self, command, payload, guard):
        # Look up hits before waiting for another service's network request.
        rooms = command == "lobby.list" and payload.get("cached")
        args = payload if command in SKIN_QUERIES or command == "sponsor.picks" else {}
        key = command, json.dumps(args, sort_keys=True)
        miss = object()

        def version():
            if command.startswith("skins.") or (command == "sponsor.picks" and not self.preview):
                return self.phase, self.skin_worker.generation(self)
            return self.session_version()

        def lookup(stamp):
            with self.cache_lock:
                item = self.cache.get(key)
                if item and item[0] > time.monotonic() and item[1] == stamp:
                    return item[2]
                return miss

        stamp = version()
        value = lookup(stamp)
        if rooms:
            return dict(list=None if value is miss else copy.deepcopy(value))
        if value is miss:
            with guard:
                stamp = version()
                value = lookup(stamp)
                if value is miss:
                    with self.cache_lock:
                        epoch = self.epoch
                    value = local_urls(self.dispatch(command, payload))
                    with self.cache_lock:
                        if self.epoch == epoch and not (command in SKIN_QUERIES and self.skin_worker.failed_start):
                            if len(self.cache) >= 64:
                                self.cache.pop(next(iter(self.cache)))
                            self.cache[key] = time.monotonic()+10, stamp, value
        return copy.deepcopy(value)

    def window(self, cmd, p):
        if cmd == "window.zoom":
            if "factor" in p:
                factor = p["factor"]
                require(type(factor) in (int, float) and 0.5 <= factor <= 2)
                self.zoom = factor
                self.emit("window.zoomChanged", dict(factor=factor))
            return dict(factor=self.zoom, min=0.5, max=2.0)
        if cmd == "window.close":
            threading.Timer(0.15, self.close).start()
        elif cmd not in ("window.maximize", "window.minimize", "window.drag", "window.resize"):
            unsupported()
        state = dict(maximized=True, fullscreen=True)
        if cmd in ("window.maximize", "window.minimize"):
            self.emit("window.stateChanged", state)
        return state

    def integrity_quick(self):
        """Inspect launcher-owned metadata without opening the game or save tree."""
        checked = []
        issues = []
        candidates = (
            "Runtime/release-version.json",
            "Profiles/index-v1.json",
            "Runtime/Native/SeamlessCoop/nrsc_settings.ini",
            "Runtime/Native/Nighter/settings.ini",
        )
        for relative in candidates:
            path = _safe_child(self.data, relative)
            if path is None:
                issues.append({"path": relative, "code": "SYMLINK_OR_ESCAPE"})
                continue
            if not path.exists():
                continue
            if path.is_symlink() or not path.is_file():
                issues.append({"path": relative, "code": "UNSAFE_PATH"})
                continue
            checked.append(relative)
            if path.name == "nrsc_settings.ini":
                text, _ = _decode_text(path.read_bytes())
                match = re.search(r"(?mi)^\s*save_file_extension\s*=\s*([^#;\s]+)", text)
                if match and match.group(1).lower() != "sixp218":
                    issues.append({"path": relative, "code": "SAVE_EXTENSION", "expected": "sixp218"})
        status = "ok" if not issues else "warning"
        return dict(status=status, ok=not issues, count=len(issues), checked=len(checked),
                    checkedFiles=checked, issues=issues, repairing=False, done=0,
                    saveExtension="sixp218", warnings=[])

    def export_quick_diagnostics(self):
        """Export a small allow-listed summary. Credentials, saves and logs are excluded."""
        summary = {
            "schema": "HajimiDeck.QuickDiagnostics.v1",
            "createdAt": now(),
            "preview": self.preview,
            "platform": sys.platform,
            "release": {key: self.release.get(key, "") for key in ("contentVersion", "releaseId")},
            "phase": self.phase,
            "profile": self.choice,
            "integrity": self.integrity_quick(),
        }
        result = dict(status="ok", written=False, path="", bytes=0, warnings=[], summary=summary)
        if self.preview:
            return result
        folder = _safe_child(self.data, "Diagnostics")
        require(folder is not None and (not folder.exists() or not folder.is_symlink()), "诊断目录不可用")
        folder.mkdir(parents=True, exist_ok=True)
        require(not folder.is_symlink(), "诊断目录不可为符号链接")
        path = _safe_child(folder, "quick-"+uuid.uuid4().hex+".json")
        require(path is not None)
        data = json.dumps(summary, ensure_ascii=False, indent=2).encode("utf-8")
        _atomic_bytes(path, data)
        result.update(written=True, path=str(path), bytes=len(data))
        return result

    def _record_error(self, command, exc, detail="", returncode=None):
        exc_name = type(exc).__name__ if isinstance(exc, BaseException) else str(exc)
        if self.preview:
            clean = collect_logs.sanitize_text(str(detail or "")).replace("\r", " ").replace("\n", " | ")[:240]
            stamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
            line = f"{stamp} cmd={command} err={exc_name}" + (f" rc={returncode}" if returncode is not None else "") + (f" detail={clean}" if clean else "")
        else:
            line = collect_logs.record_bridge_error(ROOT, command, exc_name, detail=detail, returncode=returncode)
        with self._error_lock:
            self.recent_errors.append(line)
            if len(self.recent_errors) > 50:
                del self.recent_errors[:-50]

    def collect_diagnostic_report(self, payload=None):
        payload = payload if isinstance(payload, dict) else {}
        with self._error_lock:
            mem = list(self.recent_errors)
        return collect_logs.collect_and_save(
            ROOT,
            self.webroot,
            preview=self.preview,
            copy_to_desktop=bool(payload.get("copyToDesktop", True)),
            memory_errors=mem,
        )

    def _self_update_status_view(self):
        with self.self_update_lock:
            return dict(self.self_update_status)

    def _set_self_update_status(self, **changes):
        with self.self_update_lock:
            self.self_update_status.update(changes)
            value = dict(self.self_update_status)
        try:
            self.emit("deck.selfUpdate.status", value)
        except Exception:
            pass
        return value

    def _self_update_game_running(self):
        saves = getattr(self, "saves", None)
        try:
            saving = bool(saves and saves.running())
        except (AttributeError, OSError, RuntimeError):
            saving = True
        return self.phase != "idle" or saving

    def _self_update_base_result(self, current):
        return dict(currentVersion=current, latestVersion=current, hasUpdate=False,
                    tagName="v" + current.lstrip("vV"), title="", notes="",
                    publishedAt="", assetName=SELF_UPDATE_ASSET, assetUrl="",
                    assetSize=0, checksumUrl="", htmlUrl="",
                    gameRunning=self._self_update_game_running(), error="")

    def _self_update_open(self, url, headers=None, api=False, follow_redirects=True,
                          timeout=10, max_redirects=5):
        validator = _allowed_update_api_url if api else _allowed_update_url
        current_url = url
        opener = urllib.request.build_opener(_NoUpdateRedirect())
        for _ in range(max_redirects + 1):
            if not validator(current_url):
                raise ValueError("update URL is not allow-listed")
            request = urllib.request.Request(current_url, headers=headers or {})
            try:
                response = opener.open(request, timeout=timeout)
            except urllib.error.HTTPError as exc:
                if follow_redirects and exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location") if exc.headers else ""
                    exc.close()
                    if not location:
                        raise
                    next_url = urljoin(current_url, location)
                    if not validator(next_url):
                        raise ValueError("update redirect URL is not allow-listed")
                    current_url = next_url
                    continue
                raise
            final_url = getattr(response, "geturl", lambda: current_url)()
            if not validator(final_url):
                response.close()
                raise ValueError("update response URL is not allow-listed")
            return response
        raise ValueError("too many update redirects")

    def _self_update_from_api_release(self, release, current):
        require(isinstance(release, dict), "release response is invalid")
        tag = str(release.get("tag_name") or "").strip()
        latest = tag.lstrip("vV") or current
        assets = release.get("assets")
        require(isinstance(assets, list), "release assets are invalid")
        asset = next((item for item in assets if isinstance(item, dict) and
                      item.get("name") == SELF_UPDATE_ASSET), None)
        require(asset is not None, f"release asset missing: {SELF_UPDATE_ASSET}")
        asset_url = str(asset.get("browser_download_url") or "")
        require(_allowed_update_url(asset_url), "release asset URL is not allow-listed")
        asset_url = _update_mirror_url(asset_url)
        checksum = next((item for item in assets if isinstance(item, dict) and
                         item.get("name") == "SHA256SUMS.txt"), None)
        checksum_url = str(checksum.get("browser_download_url") or "") if checksum else ""
        if checksum_url:
            require(_allowed_update_url(checksum_url), "checksum URL is not allow-listed")
            checksum_url = _update_mirror_url(checksum_url)
        return dict(
            latestVersion=latest, hasUpdate=_update_version(latest) > _update_version(current),
            tagName=tag or "v" + latest, title=str(release.get("name") or tag or latest),
            notes=str(release.get("body") or "")[:8000],
            publishedAt=str(release.get("published_at") or ""), assetUrl=asset_url,
            assetSize=int(asset.get("size") or 0), checksumUrl=checksum_url,
            htmlUrl=str(release.get("html_url") or ""),
        )

    def _self_update_check_github_web(self, repo, current):
        """Fallback to github.com HTML endpoints when api.github.com is rate-limited."""
        headers = {"User-Agent": "HajimiDeck-SelfUpdate/1.0", "Accept": "text/html"}
        latest_url = f"https://github.com/{repo}/releases/latest"
        with self._self_update_open(latest_url, headers, api=False, timeout=10) as response:
            final_url = getattr(response, "geturl", lambda: "")()
            page_html = response.read(4 * 1024 * 1024).decode("utf-8", "replace")
        match = re.search(r"/releases/tag/([^/?#]+)", final_url)
        require(match is not None, "未能从 GitHub 发布页解析最新版本号")
        tag = unquote(match.group(1)).strip()
        require(bool(tag) and "/" not in tag and ".." not in tag, "GitHub 发布标签无效")
        latest = tag.lstrip("vV") or current
        parser = _GitHubReleasePageParser()
        parser.feed(page_html)
        parser.close()
        assets_url = f"https://github.com/{repo}/releases/expanded_assets/{quote(tag, safe='')}"
        with self._self_update_open(assets_url, headers, api=False, timeout=10) as response:
            assets_html = response.read(2 * 1024 * 1024).decode("utf-8", "replace")
        links = {}
        for href in re.findall(r'href="([^"]+/releases/download/[^"]+)"', assets_html):
            full = urljoin("https://github.com", html.unescape(href))
            name = unquote(urlsplit(full).path.rsplit("/", 1)[-1])
            if name and name not in links:
                links[name] = full
        asset_url = links.get(SELF_UPDATE_ASSET, "")
        require(bool(asset_url), f"release asset missing: {SELF_UPDATE_ASSET}")
        require(_allowed_update_url(asset_url), "release asset URL is not allow-listed")
        asset_url = _update_mirror_url(asset_url)
        checksum_url = links.get("SHA256SUMS.txt", "")
        if checksum_url:
            require(_allowed_update_url(checksum_url), "checksum URL is not allow-listed")
            checksum_url = _update_mirror_url(checksum_url)
        return dict(
            latestVersion=latest, hasUpdate=_update_version(latest) > _update_version(current),
            tagName=tag, title=parser.title or tag,
            notes=parser.notes_text(), publishedAt=parser.published_at,
            assetUrl=asset_url, assetSize=0, checksumUrl=checksum_url,
            htmlUrl=f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}",
        )

    def _self_update_check(self, payload):
        del payload
        current = _update_version_text(ROOT/"webui/VERSION")
        self._set_self_update_status(state="checking", message="正在检查更新", error="",
                                     currentVersion=current, targetVersion="", canRestart=False)
        result = self._self_update_base_result(current)
        if self.preview:
            result.update(title="预览模式", error="")
            self._set_self_update_status(state="idle", message="预览模式未联网",
                                         currentVersion=current, targetVersion=current,
                                         canRestart=False)
            return result
        try:
            api = os.environ.get("HAJIMI_SELF_UPDATE_API", SELF_UPDATE_API).strip() or SELF_UPDATE_API
            if not _allowed_update_api_url(api):
                raise ValueError("update API URL is not allow-listed")
            repo = _github_repo_from_api(api)
            parsed = None
            try:
                with self._self_update_open(api, {
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "HajimiDeck-SelfUpdate/1.0",
                }, api=True, timeout=8) as response:
                    release = json.loads(response.read(8 * 1024 * 1024).decode("utf-8"))
                parsed = self._self_update_from_api_release(release, current)
            except urllib.error.HTTPError as exc:
                code = exc.code
                exc.close()
                if repo and code in (403, 429, 500, 502, 503, 504):
                    parsed = self._self_update_check_github_web(repo, current)
                else:
                    raise
            except (ValueError, CommandError):
                if repo:
                    parsed = self._self_update_check_github_web(repo, current)
                else:
                    raise
            result.update(parsed)
            self._set_self_update_status(state="idle", message="", currentVersion=current,
                                         targetVersion=result["latestVersion"] if result["hasUpdate"] else current,
                                         canRestart=False)
            return result
        except Exception as exc:
            message = str(exc) or "检查更新失败"
            result["error"] = message[:500]
            result["hasUpdate"] = False
            self._set_self_update_status(state="failed", message=message[:500], error=message[:500],
                                         currentVersion=current, targetVersion="", canRestart=False)
            return result

    def _download_self_update(self, url, destination, total=0):
        with self._self_update_open(url, {"User-Agent": "HajimiDeck-SelfUpdate/1.0"},
                                    timeout=30) as response:
            if not total:
                try:
                    total = int(response.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    total = 0
            done = 0
            with Path(destination).open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    done += len(chunk)
                    self._set_self_update_status(bytesDone=done, bytesTotal=total)
        return done, total

    def _verify_self_update_checksums(self, checksum_file, archive, extracted):
        entries = _checksum_entries(checksum_file)
        require(entries, "SHA256SUMS.txt is invalid")
        archive_matches = [expected for expected, name in entries
                           if Path(name).name == archive.name]
        if archive_matches:
            digest = hashlib.sha256(Path(archive).read_bytes()).hexdigest()
            require(digest == archive_matches[0], "release archive checksum mismatch")
        else:
            root = Path(extracted).resolve()
            for expected, name in entries:
                rel = Path(name)
                require(not rel.is_absolute() and ".." not in rel.parts,
                        f"checksum file path is unsafe: {name}")
                path = (root / rel).resolve()
                require(path.is_relative_to(root), f"checksum file escapes root: {name}")
                require(path.is_file() and not (root / rel).is_symlink(),
                        f"checksum file entry missing: {name}")
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                require(digest == expected, f"package checksum mismatch: {name}")

    def _self_update_worker(self, payload):
        temporary = None
        current = _update_version_text(ROOT/"webui/VERSION")
        target = str(payload.get("targetVersion") or payload.get("latestVersion") or
                     payload.get("tagName") or payload.get("version") or "").lstrip("vV")
        try:
            if self.preview:
                time.sleep(0.01)
                self._set_self_update_status(state="installed", message="预览模式未执行安装",
                                             currentVersion=current, targetVersion=target or current,
                                             bytesDone=0, bytesTotal=0, error="", canRestart=False)
                return
            temporary = Path(tempfile.mkdtemp(prefix="hajimi-self-update-"))
            archive = temporary / SELF_UPDATE_ASSET
            self._set_self_update_status(state="downloading", message="正在下载更新", error="")
            self._download_self_update(payload["assetUrl"], archive, int(payload.get("assetSize") or 0))
            checksum_url = str(payload.get("checksumUrl") or "")
            checksum_file = None
            if checksum_url:
                checksum_file = temporary / "SHA256SUMS.txt"
                self._download_self_update(checksum_url, checksum_file)
                self._set_self_update_status(
                    bytesDone=archive.stat().st_size,
                    bytesTotal=int(payload.get("assetSize") or archive.stat().st_size))
            self._set_self_update_status(state="verifying", message="正在校验更新包")
            extracted = temporary / "extracted"
            extracted.mkdir()
            _safe_update_tar_extract(archive, extracted)
            installers = [item for item in extracted.rglob("install-steamdeck.sh")
                          if item.is_file() and not item.is_symlink()]
            require(len(installers) == 1, "install-steamdeck.sh is missing or ambiguous")
            package_root = installers[0].parent
            if checksum_file:
                self._verify_self_update_checksums(checksum_file, archive, package_root)
            else:
                internal = next((item for item in package_root.rglob("SHA256SUMS.txt")
                                 if item.is_file() and not item.is_symlink()), None)
                if internal:
                    self._verify_self_update_checksums(internal, archive, internal.parent)
            bash = shutil.which("bash") or "/bin/bash"
            self._set_self_update_status(state="installing", message="正在安装更新")
            completed = subprocess.run([bash, str(installers[0])], cwd=package_root,
                                       check=False, capture_output=True, text=True, timeout=300)
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip().splitlines()
                tail = ("：" + detail[-1][:200]) if detail else ""
                require(False, f"更新安装脚本执行失败（退出码 {completed.returncode}）{tail}")
            self._set_self_update_status(state="installed", message="更新已安装，请重启掌机壳子",
                                         currentVersion=current, targetVersion=target or current,
                                         error="", canRestart=True)
        except Exception as exc:
            message = str(exc) or "update failed"
            self._set_self_update_status(state="failed", message=message[:500], error=message[:500],
                                         currentVersion=current, targetVersion=target, canRestart=False)
        finally:
            if temporary:
                shutil.rmtree(temporary, ignore_errors=True)

    def self_update(self, command, payload):
        if command == "deck.selfUpdate.status":
            return self._self_update_status_view()
        if command == "deck.selfUpdate.check":
            return self._self_update_check(payload)
        if command == "deck.selfUpdate.apply":
            require(not self._self_update_game_running(), "请先退出游戏后再更新")
            if self.preview:
                with self.self_update_lock:
                    if self.self_update_thread and self.self_update_thread.is_alive():
                        raise CommandError("UPDATE_IN_PROGRESS", "更新正在进行")
                    current = _update_version_text(ROOT/"webui/VERSION")
                    self._set_self_update_status(
                        state="downloading", message="预览模式更新任务已开始", bytesDone=0,
                        bytesTotal=0, currentVersion=current, targetVersion=current,
                        error="", canRestart=False)
                    self.self_update_thread = threading.Thread(
                        target=self._self_update_worker, args=(dict(payload),),
                        name="hajimi-self-update", daemon=True)
                    self.self_update_thread.start()
                return self._self_update_status_view()
            asset_url = payload.get("assetUrl")
            require(payload.get("assetName", SELF_UPDATE_ASSET) == SELF_UPDATE_ASSET,
                    "更新包名称无效")
            require(_allowed_update_url(asset_url), "更新下载地址不在白名单中")
            checksum_url = payload.get("checksumUrl", "")
            require(not checksum_url or _allowed_update_url(checksum_url),
                    "校验文件地址不在白名单中")
            with self.self_update_lock:
                if self.self_update_thread and self.self_update_thread.is_alive():
                    raise CommandError("UPDATE_IN_PROGRESS", "更新正在进行")
                self._set_self_update_status(
                    state="downloading", message="更新任务已开始", bytesDone=0,
                    bytesTotal=max(0, int(payload.get("assetSize") or 0)),
                    currentVersion=_update_version_text(ROOT/"webui/VERSION"),
                    targetVersion=str(payload.get("targetVersion") or payload.get("latestVersion") or
                                      payload.get("tagName") or payload.get("version") or "").lstrip("vV"),
                    error="", canRestart=False)
                self.self_update_thread = threading.Thread(
                    target=self._self_update_worker, args=(dict(payload),),
                    name="hajimi-self-update", daemon=True)
                self.self_update_thread.start()
            return self._self_update_status_view()
        raise CommandError("INVALID_ARGUMENT", "未知的自更新命令")

    def dispatch(self, c, p):
        if c == "app.initialize":
            self.emit("window.stateChanged", dict(maximized=True))
            return self.snapshot()
        if c in ("lan.alwaysLanLaunch", "diagnostics.perfTelemetry"):
            if p.get("on"):
                unsupported("该功能依赖 Windows 启动器组件")
            return dict(on=False)
        if c == "integrity.quick":
            return self.integrity_quick()
        if c == "diagnostics.exportQuick":
            return self.export_quick_diagnostics()
        if c in SELF_UPDATE_COMMANDS:
            return self.self_update(c, p)
        if c == "lobby.feedbackPass":
            return {"pass": "", "expiresAt": ""}
        if c == "app.language.set":
            require(p["language"] in LANGUAGES)
            self.language = p["language"]
            return dict(language=self.language)
        if c == "app.openExternal":
            link = urlsplit(p["url"])
            require(link.scheme in ("http", "https") and link.hostname and not link.username)
            if not self.preview:
                subprocess.Popen(["xdg-open", link.geturl()])
            return dict(opened=not self.preview)
        if c == "profiles.switch":
            require(self.phase == "idle" and p["profileId"] == "V24")
            self.choice = p["profileId"]
            return self.profiles()
        if c == "profiles.cleanup":
            return dict(stale=[], retired=[], dismissed=0, backupFolder="")
        if c.endswith(".openDirectory"):
            return self.settings(c, p)
        if c == "profiles.updateEntry":
            if not self.preview:
                unsupported("\u638c\u673a\u4ec5\u5141\u8bb8\u4f7f\u7528\u5df2\u6821\u9a8c\u7684 V24 \u65b9\u6848")
            profile = self.profiles()["activeProfile"]
            for entry in profile["nativePlugins"] + profile["contentMods"]:
                if entry["id"] == p["entryId"]:
                    if type(p.get("enabled")) is bool:
                        entry["enabled"] = p["enabled"]
                    if type(p.get("newOrder")) is int:
                        entry["order"] = p["newOrder"]
                    return self.profiles()
            raise ValueError
        if c.startswith("launch."):
            return self.launch(c, p)
        if c.startswith(("graphics.", "mods.")) or c in (
                "hud.layout.read", "hud.layout.write", "coop.guard.read", "coop.guard.write"):
            return self.mods(c, p)
        if c.startswith("skins.") or c == "dialog.pickSkin":
            return self.wardrobe(c, p)
        if c.startswith("records."):
            return self.records(c, p)
        if c.startswith("account."):
            return self.account(c, p)
        if c.startswith(("lobby.", "lan.", "special.")):
            return self.lobby(c, p)
        if c in SOCIAL_READS or c in SOCIAL_WRITES:
            return self.lobby(c, p)
        if c.startswith("saves."):
            return self.save(c, p)
        if c.startswith("updates."):
            return self.updates(c, p)
        if c.startswith("sponsor."):
            return self.sponsor(c, p)
        return self.settings(c, p)

    def status(self):
        with self.gate:
            return dict(busy=self.phase != "idle", phase=self.phase, message=self.message,
                        elapsedSeconds=int(time.monotonic()-self.start_time) if self.phase != "idle" else 0,
                        canCancel=self.phase in ("preparing", "waiting-game"))

    @staticmethod
    def _scope(proc):
        unit = getattr(proc, "hajimi_scope", None)
        if isinstance(unit, str) and re.fullmatch(r"hajimi-perf-[0-9a-f]{32}\.scope", unit):
            return unit

    def _stop_launch_processes(self):
        # Called under gate. Never discover targets by basename, argv or a scope glob.
        proc = self.proc
        unit = self._scope(proc)
        note = getattr(proc, "hajimi_note_stop", None)
        if callable(note):
            note(self.cancel.is_set())
        if unit and not self.preview and sys.platform == "linux":
            try:
                result = subprocess.run(["systemctl", "--user", "--no-block", "stop", unit],
                                        timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if result.returncode == 0:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
            if not self.cancel.is_set():
                return  # A failed watchdog stop must not orphan the game.
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _scope_gone(self, proc):
        unit = self._scope(proc)
        if not unit:
            return True
        try:
            state = subprocess.check_output(
                ["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend", unit],
                text=True, timeout=2, stderr=subprocess.DEVNULL)
            return not state.strip()
        except (OSError, subprocess.SubprocessError):
            return False

    def _me3_early_stalled(self, attempt_wall, stale_seconds=25):
        folder = Path.home()/".local/share/me3/logs"/self.choice
        previous = getattr(self, "previous_me3_logs", set())
        if previous is None:
            return False
        try:
            candidates = [f for f in folder.glob("*.log") if f not in previous
                          if not f.is_symlink() and f.is_file() and f.stat().st_mtime >= attempt_wall]
            if len(candidates) != 1:
                return False
            path, = candidates
            before = path.stat()
            if time.time() - before.st_mtime < stale_seconds or before.st_size > 256*1024:
                return False
            text = path.read_text("utf-8", "replace")
            after = path.stat()
        except OSError:
            return False
        return (before.st_mtime_ns == after.st_mtime_ns and before.st_size == after.st_size
                and ("assets:wwise:" in text or "FileStep::STEP_Init" in text
                     or "oversized_regulation_fix:" in text)
                and "device_manager" not in text and "override=" not in text)

    def _start_attempt(self, attempt):
        # Caller holds self.lock. Cancellation can still interrupt the wait for social_lock.
        with self.social_lock, self.gate:
            require(not self.cancel.is_set(), "已取消启动")
            if attempt > 1:
                require(self.proc.poll() is not None and not self.saves.running(),
                        "上次启动尚未结束")
            folder = Path.home()/".local/share/me3/logs"/self.choice
            try:
                self.previous_me3_logs = set(folder.glob("*.log"))
            except OSError:
                self.previous_me3_logs = None
            self.attempt_wall = time.time()
            self.attempt_start = time.monotonic()
            self.proc = self.play()
            self.phase = "waiting-game"
            self.message = "等待游戏窗口" + (f"（第 {attempt} 次尝试）" if attempt > 1 else "")

    def launch(self, c, p):
        if c == "launch.preflight":
            return self.runtime()
        if c == "launch.preview":
            return dict(commandPreview="ME3 · "+self.choice if self.preview else
                        subprocess.list2cmdline([str(x) for x in self.deck.play_command(self.choice)]))
        if c == "launch.dllPolicy":
            return dict(needsFix=False, elevated=False)
        if c == "launch.regulationCheck":
            return dict(stale=False, sha256="")
        if c == "launch.runningProcesses":
            if self.proc and self.proc.poll() is None:
                return [dict(name="me3", processId=self.proc.pid, leftover=False)]
            if self.preview:
                return [dict(name="预览", processId=0, leftover=False)] if self.phase=="running" else []
            result = subprocess.run(["pgrep", "-ix", "nightreign.exe|me3|me3-launcher.exe"], capture_output=True)
            return [dict(name="Nightreign / ME3", processId=int(pid), leftover=False)
                    for pid in result.stdout.split() if pid.isdigit()]
        if c == "launch.endGame":
            if self.preview and self.phase == "running":
                self.finished(0, "预览结束")
                return dict(message=self.message)
            elif self.proc and self.phase in ("waiting-game", "running"):
                with self.gate:
                    self.cancel.set()
                    self._stop_launch_processes()
                return dict(message="已请求结束本次启动，请确认游戏已退出")
            elif not self.preview and self.saves.running():
                unsupported("请在游戏内退出，无法确认外部进程归属")
            return dict(message="当前未运行游戏")
        if c != "launch.start":
            unsupported()
        require(self.phase == "idle", "游戏正在启动或运行")
        self.run_id = uuid.uuid4().hex
        self.started = now()
        with self.gate:
            self.cancel.clear()
            self.start_time = time.monotonic()
            self.phase, self.message = "preparing", "正在核对配置和存档"
        session = None
        try:
            if not self.preview:
                if self.auto.enabled():
                    session = self.auto.before_play()
                    require(session and self.auto.ready(session[1]), "未确认云档一致，请先手动核对存档")
                self._start_attempt(1)
                threading.Thread(target=self.monitor, args=(session,), daemon=True).start()
            else:
                self.phase, self.message = "running", "模拟启动，未运行游戏"
                self.emit("ingame.opened", {})
        except Exception:
            self.phase, self.message = "idle", ""
            raise
        self.emit("run.changed", self.status())
        return dict(runId=self.run_id, me3ProcessId=self.proc.pid if self.proc else 0, message=self.message)

    def _toggle_launcher_window(self, show):
        if self.preview or sys.platform != "linux":
            return
        action = "windowmap" if show else "windowunmap"
        try:
            ids = subprocess.check_output(
                ["xdotool", "search", "--class", "HajimiDeck"],
                text=True, timeout=1.5, stderr=subprocess.DEVNULL,
            ).splitlines()
            for wid in ids:
                if wid.strip().isdecimal():
                    subprocess.run(
                        ["xdotool", action, wid.strip()],
                        timeout=1.5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
        except (OSError, subprocess.SubprocessError):
            pass

    def _mod_path(self, key):
        for relative in MOD_FILE_CANDIDATES.get(key, ()):
            path = _safe_child(self.data, relative)
            if path is not None and path.is_file() and not path.is_symlink():
                return path
        return None

    def _mod_file_state(self, key, entry, values=None, path=None):
        path = path or self._mod_path(key)
        if path is None:
            return None
        raw = path.read_bytes()
        text, encoding = _decode_text(raw)
        if path.suffix.lower() == ".json":
            try:
                config = json.loads(text)
            except (ValueError, TypeError):
                raise CommandError("COMMAND_FAILED", "插件配置文件不是有效 JSON") from None
            require(isinstance(config, dict), "插件配置文件必须是对象")
        else:
            config = {}
            for line in text.splitlines():
                match = re.match(r"^\s*([^#;=]+?)\s*=\s*(.*?)\s*$", line)
                if match:
                    config[match.group(1).strip()] = _ini_value(match.group(2))
        revision = f"{path.stat().st_mtime_ns}:{path.stat().st_size}"
        if values is None:
            return dict(revision=revision, entryId=entry, supported=True, message="", config=config,
                        configPath=str(path))
        require(not self.saves.running() and self.phase == "idle", "请先退出游戏")
        changed = dict(config)
        changed.update(values)
        if key in ("nighter", "seamless") and "save_file_extension" in changed:
            require(str(changed["save_file_extension"]).lower() == "sixp218",
                    "掌机配置必须使用 sixp218 存档后缀")
        if path.suffix.lower() == ".json":
            output = json.dumps(changed, ensure_ascii=False, indent=2).encode(encoding)
        else:
            for name, value in changed.items():
                rendered_name = str(name)
                rendered_value = _format_ini(value)
                require("\r" not in rendered_name and "\n" not in rendered_name and
                        "\r" not in rendered_value and "\n" not in rendered_value,
                        "INI 配置值不能包含换行")
            lines = text.splitlines(keepends=True)
            seen = set()
            newline = "\r\n" if "\r\n" in text else "\n"
            rendered = []
            for line in lines:
                match = re.match(r"^(\s*)([^#;=]+?)(\s*=\s*)(.*?)(\r?\n)?$", line)
                if not match:
                    rendered.append(line)
                    continue
                name = match.group(2).strip()
                if name in changed:
                    rendered.append(f"{match.group(1)}{name}{match.group(3)}"
                                    f"{_format_ini(changed[name])}{match.group(5) or newline}")
                    seen.add(name)
                else:
                    rendered.append(line)
            for name, value in changed.items():
                if name not in seen:
                    rendered.append(f"{name} = {_format_ini(value)}{newline}")
            output = "".join(rendered).encode(encoding)
        _atomic_bytes(path, output)
        return self._mod_file_state(key, entry, path=path)

    def _local_mod_state(self, key, p):
        entry = p.get("entryId", key)
        path = self._mod_path(key)
        if path is not None and self.preview:
            memory_key = ("file", key, entry)
            if memory_key not in self.config:
                state = self._mod_file_state(key, entry, path=path)
                self.config[memory_key] = (copy.deepcopy(state["config"]), state["revision"])
            config, revision = self.config[memory_key]
            values = p.get("config") if p.get("config") is not None else p
            if p.get("config") is not None or any(k in values for k in CONFIGS.get(key, {})):
                require(str(revision) == p.get("revision", str(revision)), "configuration changed")
                config = dict(config)
                if p.get("config") is not None:
                    config.update({name:value for name,value in values.items()
                                   if name not in ("revision", "entryId", "configPath")})
                else:
                    for name in CONFIGS.get(key, {}):
                        if name in values:
                            config[name] = values[name]
                if key == "seamless" and "save_file_extension" in config:
                    require(str(config["save_file_extension"]).lower() == "sixp218",
                            "sixp218 is required")
                revision = str(int(revision.split(":", 1)[0]) + 1) if ":" in str(revision) else str(int(revision)+1)
                self.config[memory_key] = (config, revision)
            return dict(revision=str(revision), entryId=entry, supported=True, message="",
                        config=copy.deepcopy(config), configPath=str(path))
        if path is not None:
            if p.get("config") is not None or any(k in p for k in CONFIGS.get(key, {})):
                current = self._mod_file_state(key, entry, path=path)
                require(str(current["revision"]) == str(p.get("revision", "")),
                        "配置已变化，请重新加载")
                values = p.get("config", p)
                allowed = CONFIGS.get(key, {})
                values = ({k:v for k,v in values.items()
                           if k not in ("revision", "entryId", "configPath")}
                          if p.get("config") is not None else
                          {k: values[k] for k in allowed if k in values})
                return self._mod_file_state(key, entry, values, path)
            return self._mod_file_state(key, entry, path=path)
        if not self.preview:
            return None
        base = CONFIGS.get(key, {"conditionGauge": "default"} if key == "hud.layout"
                        else {"enabled": False})
        config, revision = self.config.get((key, entry), (copy.deepcopy(base), 0))
        if p.get("config") is not None or any(k in p for k in CONFIGS.get(key, {})):
            require(str(revision) == p.get("revision", str(revision)), "配置已变化，请重新加载")
            values = p.get("config", p)
            config = {k: values.get(k, v) for k, v in config.items()}
            revision += 1
            self.config[key, entry] = config, revision
        out = dict(revision=str(revision), entryId=entry, supported=True, message="")
        return dict(out, **({"config": config} if key != "redirector" else
                            {**config, "configPath":"", "isDefaultPublicServer":True}))

    def _walk_regular_files(self, root):
        if root.is_symlink() or not root.is_dir():
            return []
        result = []
        pending = [root]
        while pending:
            directory = pending.pop()
            try:
                entries = list(os.scandir(directory))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_file(follow_symlinks=False):
                        result.append(Path(entry.path))
                    elif entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                except OSError:
                    continue
        return result

    def _storage_result(self, command, preview=False):
        relative = STORAGE_TARGETS[command]
        root = _safe_child(self.data, relative)
        files = self._walk_regular_files(root) if root else []
        entries = []
        for path in files:
            try:
                entries.append((path, path.stat().st_size))
            except OSError:
                pass
        freed = sum(item[1] for item in entries)
        deleted = []
        warnings = []
        if not preview:
            for path, length in entries:
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    path.unlink()
                    deleted.append(path.stem)
                except OSError:
                    warnings.append(f"无法删除 {path.name}")
            # Remove empty ordinary directories only. Symlinked directories are
            # skipped, so a link can never expose a path outside self.data.
            if root and root.is_dir() and not root.is_symlink():
                for directory, dirs, _ in os.walk(root, topdown=False, followlinks=False):
                    for name in dirs:
                        child = Path(directory)/name
                        if child.is_symlink():
                            continue
                        try:
                            child.rmdir()
                        except OSError:
                            pass
        remaining = len(self._walk_regular_files(root)) if root else 0
        status = self.settings("storage.status", {})
        result = dict(status=status, warnings=warnings, freedBytes=freed if not preview else 0,
                      deletedRunIds=deleted if command == "storage.clearLogs" else [],
                      retainedCount=remaining, failed=bool(warnings))
        return result

    def _storage_preview(self, keep_recent):
        root = _safe_child(self.data, "Logs")
        files = self._walk_regular_files(root) if root else []
        files.sort(key=lambda p: p.stat().st_mtime_ns if p.exists() else 0, reverse=True)
        old = files[max(0, int(keep_recent)):]
        return dict(files=[dict(name=f.name, bytes=f.stat().st_size) for f in old],
                    totalBytes=sum(f.stat().st_size for f in files), deleteCount=len(old),
                    deleteBytes=sum(f.stat().st_size for f in old), keepRecent=int(keep_recent),
                    warnings=[])

    def monitor(self, session):
        import deck_gamescope
        native = self.data/"Runtime/Native"
        max_attempts = 1 if os.environ.get("HAJIMI_SINGLE_ATTEMPT") == "1" else 3
        seen = False
        run_id = self.run_id
        try:
            for attempt in range(1, max_attempts+1):
                proc = self.proc
                stopped = False
                while proc.poll() is None or self.saves.running():
                    if not (seen or stopped or self.cancel.is_set()):
                        window = deck_gamescope.attach(native)
                        if window:
                            with self.gate:
                                if self.cancel.is_set():
                                    continue
                                seen = True
                                self.phase, self.message = "running", "游戏运行中"
                            self.emit("window.covered", dict(covered=True))
                            self.emit("ingame.opened", {})
                            self._toggle_launcher_window(False)
                            deck_gamescope.resume_existing(window, native)
                        elif (attempt < max_attempts and self._scope(proc)
                              and time.monotonic() - self.attempt_start >= 45
                              and self._me3_early_stalled(self.attempt_wall)):
                            with self.gate:
                                if not self.cancel.is_set() and proc.poll() is None:
                                    stopped = True
                                    self.message = "初始化停滞，等待本次启动结束"
                                    self._stop_launch_processes()
                            self.emit("run.changed", self.status())
                    time.sleep(1)

                # Both the wrapper and game must be gone. A long desktop session may
                # never pass gamescope.attach(), so missing a window alone proves nothing.
                code = proc.returncode
                elapsed = time.monotonic() - self.attempt_start
                if seen or self.cancel.is_set() or attempt == max_attempts:
                    break
                if not stopped and (elapsed >= 45 or not self._me3_early_stalled(self.attempt_wall, 0)):
                    break
                self.message = f"启动未出窗口，准备重试 ({attempt+1}/{max_attempts})"
                self.emit("run.changed", self.status())
                if self.cancel.wait(2) or not self._scope_gone(proc):
                    break
                with self.lock:
                    if self.cancel.is_set() or self.saves.running():
                        break
                    if session:
                        # Do not carry an unverified cloud baseline past a failed launch.
                        fresh = self.auto.before_play() if self.auto.enabled() else None
                        require(fresh and fresh[0] == session[0] and self.auto.ready(fresh[1])
                                and all(fresh[1].get(k) == session[1].get(k)
                                        for k in ("revision", "remoteRevision")), "同步条件已变化")
                        session = fresh
                    self._start_attempt(attempt+1)
                self.emit("run.changed", self.status())

            with self.lock:
                if self.cancel.is_set():
                    result = "已取消启动或请求结束游戏"
                elif not seen:
                    result = "未确认游戏窗口，启动已结束"
                else:
                    result = "游戏已退出" if code == 0 else "游戏异常退出"
                if session:
                    if (seen and code == 0 and not self.cancel.is_set() and elapsed >= 60
                            and not self.saves.running()):
                        result = self.auto.finish(session)
                    else:
                        result += "，未自动同步"
                self.finished(code, result, unconfirmed=not seen or self.cancel.is_set())
        except Exception:
            # An observer/UI failure must not discard a still-live process handle.
            while self.run_id == run_id and self.proc:
                try:
                    if self.proc.poll() is not None and not self.saves.running():
                        break
                except OSError:
                    pass
                time.sleep(1)
            with self.lock:
                if self.run_id == run_id and self.proc:
                    self.finished(-1, "已取消启动" if self.cancel.is_set() else "游戏状态未确认，请手动核对存档")

    def finished(self, code, message, *, unconfirmed=False):
        failed = unconfirmed or code != 0
        entry = dict(schemaVersion=1, id=self.run_id, profileId=self.choice, profileName=self.choice,
                     startedAt=self.started, finishedAt=now(), result=message, failed=failed,
                     exitCode=code, exitKind="error" if failed else "normal", mode="standard",
                     diagnosticMode=bool(self.proc and getattr(self.proc, "hajimi_collector", None)),
                     command=[], sourceProfile="", runtimeProfile="", checks=[],
                     durationSeconds=int(time.monotonic()-self.start_time), providerOutput="", me3Output="")
        self.logs.insert(0, entry)
        with self.gate:
            self.proc, self.phase, self.message = None, "idle", message
        self._toggle_launcher_window(True)
        self.emit("window.covered", dict(covered=False))
        self.emit("window.active", dict(active=True))
        self.emit("run.changed", entry)

    def mods(self, c, p):
        if c in ("graphics.lowVram.read", "graphics.lowVram.write"):
            if c.endswith("write"):
                require(type(p["enabled"]) is bool and self.phase == "idle")
                if not self.preview:
                    self.vram.configure(p["enabled"])
                self.low = p["enabled"]
            return dict(enabled=self.low if self.preview else self.vram.enabled(), cacheBytes=0)
        if c == "mods.list":
            return self.snapshot()["mods"]
        if c == "mods.redirector.status":
            state = self._local_mod_state("redirector", p)
            if state is not None:
                return dict(state, state="unknown", checkedAt="")
            if not self.preview:
                return self.native(c, p)
            return dict(serverUrl=p.get("serverUrl", ""), state="unknown", message="", checkedAt="")
        if c in ("hud.layout.read", "hud.layout.write", "coop.guard.read", "coop.guard.write"):
            key, op = c.rsplit(".", 1)
            value = self._local_mod_state(key, p)
            if value is None and not self.preview:
                return self.native(c, p)
            if value is None:
                defaults = {"conditionGauge": "default"} if key == "hud.layout" else {"enabled": False}
                config, revision = self.config.get((key, "default"), (defaults, 0))
                if op == "write":
                    require(str(revision) == p.get("revision", str(revision)), "configuration changed")
                    config = dict(config)
                    config.update({k:v for k,v in p.items() if k not in ("revision", "entryId")})
                    revision += 1
                    self.config[key, "default"] = config, revision
                return dict(revision=str(revision), entryId="default", supported=True, message="",
                            config=config)
            return value
        key, _, op = c[5:].rpartition(".")
        if key not in CONFIGS or op not in ("read", "save", "write"):
            unsupported()
        local = self._local_mod_state(key, p)
        if local is not None:
            return local
        if not self.preview:
            require(self.phase == "idle" and not self.saves.running(), "exit the game first")
            return self.native("mods."+key+"."+("read" if op == "read" else "save"), p)
        return self._local_mod_state(key, p)

    def signed(self):
        if self.preview:
            return bool(self.preview_user)
        return self.deck.VAULT.is_file() and not self.deck.VAULT.is_symlink()

    def sponsor(self, c, p):
        claims = c in ("sponsor.claims", "sponsor.claim.submit", "sponsor.claim.withdraw")
        if not claims and c not in ("sponsor.picks", "sponsor.pick"):
            unsupported()
        if not self.preview:
            return self.native(c, p)
        # The original UI gates the order form on online and the picker on supported.
        # Even a direct preview write returns the unchanged, offline snapshot.
        state = dict(online=False, signedIn=self.signed(), message="只读预览，未连接赞助服务")
        if claims:
            return dict(state, claims=[], offers=[], playerName=self.preview_user, sponsor=None, picks=True)
        return dict(state, supported=True, total=0, used=0, skins=[], next=None, gifts=False)

    def account(self, c, p):
        if c == "account.login":
            require(p["username"].strip() and p["password"], "请输入用户名和密码")
            if self.preview:
                self.preview_user = p["username"].strip()
            else:
                require(self.phase == "idle" and not self.deck.VAULT.is_symlink())
                self.deck.engine("login", (p["username"], p["password"]))
            self.cloud_revision = None
            return dict(status=self.account("account.status", {}), merged=0)
        if c == "account.logout":
            if not self.preview and self.signed():
                require(self.phase == "idle", "请先退出游戏")
                vault = self.deck.VAULT
                previous = vault.read_bytes()
                state = self.native(c, {})
                require(state.get("signedIn") is False and self.signed() and vault.read_bytes() == previous,
                        "登录状态已变化，请重新核对")
                self.auto.configure(False)
                self.options["autoSync"] = False
                vault.rename(vault.with_name(f"account-signed-out-{uuid.uuid4().hex}.enc"))
                self.cloud_revision = None
                return state
            self.preview_user = ""
            c = "account.status"
        signed = self.signed()
        if c == "account.syncRecords":
            if not self.preview:
                require(signed and self.phase == "idle", "请先登录并退出游戏")
                self.deck.engine("sync")
            c = "account.status"
        if c in ("account.look", "account.removeDevice", "account.changePassword", "account.newRecoveryCode"):
            if not self.preview and signed:
                return self.native(c, p)
            # Preview never stores credentials or recovery material. Keep only
            # a redacted, in-memory acknowledgement for UI rendering.
            if c == "account.look":
                look = copy.deepcopy(self.account_preview.get("look", {}))
                if isinstance(p.get("look"), dict):
                    look.update({k: v for k, v in p["look"].items()
                                 if k in ("avatar", "avatarUrl", "nickname", "thanksName")})
                    self.account_preview["look"] = copy.deepcopy(look)
                return dict(ok=True, saved=False, look=look, online=False, signedIn=signed)
            if c == "account.removeDevice":
                return dict(ok=True, removed=False, deviceId=p.get("deviceId", ""),
                            online=False, message="preview mode")
            if c == "account.changePassword":
                return dict(ok=True, changed=False, online=False, message="preview mode")
            return dict(ok=True, created=False, recoveryCode="", online=False,
                        message="preview mode")
        if c == "account.status":
            state = dict(online=False, signedIn=signed, message="", id="", username=self.preview_user,
                         nickname=self.preview_user, createdAt="", avatar="", avatarUrl="", devices=[],
                         records=dict(local=0, cloud=0, limit=100, syncedAt="", syncing=False),
                         skins=[], licenseUntil="", deviceLimit=0, sponsor=None, picks=0, thanks=None,
                         sponsorYuan=None, fast=None)
            if not self.preview and self.extra.is_file():
                try:
                    return self.native(c, {})
                except (CommandError, subprocess.TimeoutExpired, OSError) as exc:
                    self._record_error(c, exc, str(exc))
                    state["message"] = "离线账号信息"
            if signed and not self.preview:
                info = camel(json.loads(self.deck.engine("profile")))
                info["avatarUrl"] = info.pop("avatar", None) or ""
                state.update(info)
            return state
        if signed and not self.preview:
            return self.native(c, p)
        if c == "account.friends":
            return dict(online=False, signedIn=signed, message="", friends=[], incoming=[], outgoing=[],
                        blocked=[], invites=[], code="", limit=0, here=None, notes=False)
        if c in ACCOUNT_SOCIAL:
            if c.startswith("account.friends.") or c == "account.invite.dismiss":
                return dict(ok=True, changed=False, sent=False, accepted=False, dismissed=False,
                            online=False, signedIn=signed, friends=[], invites=[], message="preview mode")
            if c == "account.dms.send":
                return dict(ok=True, sent=False, messageId="", online=False, signedIn=signed,
                            message="preview mode")
            if c == "account.messages.read":
                return dict(ok=True, read=False, messageId=p.get("messageId", ""), unread=0,
                            online=False, signedIn=signed, message="preview mode")
            return dict(ok=True, deleted=False, messageId=p.get("messageId", ""), unread=0,
                        online=False, signedIn=signed, message="preview mode")
        if c == "account.inbox":
            return dict(signedIn=signed, requests=0, invites=[], online=0, messages=0, newest=0, dms=[])
        if c == "account.dms":
            return dict(messages=[], last=0, more=False, online=False, message="")
        if c == "account.messages":
            return dict(online=False, signedIn=signed, message="", messages=[], unread=0, newest=0)
        unsupported()

    def records(self, c, p):
        if c not in ("records.list", "records.read"):
            unsupported()
        if c == "records.read":
            require(re.fullmatch(r"run-[\w.-]+\.json", p["file"]), "战绩文件名无效")
        if not self.preview and self.extra.is_file():
            return self.native(c, p)
        folder = self.data/"Runtime/Native/DamageMeter/Records"
        if c == "records.read":
            run = document(folder/p["file"], None)
            require(run is not None, "没有找到本地战绩")
            return run
        if not self.preview:
            runs = [json.loads(line) for line in self.deck.engine("history" if self.signed() else "list").splitlines()]
        else:
            runs = []
            for f in folder.glob("run-*.json"):
                try:
                    run = document(f, {})
                    if isinstance(run.get("players"), list):
                        runs.append(dict(run, file=f.name, synced=False))
                except (OSError, ValueError):
                    continue
        return dict(runs=runs)

    def save(self, c, p):
        if c == "saves.renameCharacter":
            require(self.phase == "idle", "请先退出游戏")
            require(isinstance(p.get("name"), str) and 0 < len(p["name"]) <= 64,
                    "角色名称无效")
            if self.preview:
                return dict(ok=True, renamed=False, characterId=p.get("characterId", ""),
                            name=p["name"], message="preview mode")
            require(not self.saves.running(), "游戏正在运行")
            return self.native(c, p)
        if c in ("saves.cloud.status", "saves.cloud.upload", "saves.cloud.restore"):
            if self.preview or not self.signed():
                require(self.preview or c.endswith("status"), "请先登录")
                return dict(signedIn=self.signed(), online=False, local=None, cloud=None, same=False,
                            message="预览模式，未传输存档" if self.preview else "请先登录")
            require(self.phase == "idle", "请先退出游戏")
            if not c.endswith("status"):
                revision, self.cloud_revision = self.cloud_revision, None
                require(revision, "请先刷新并核对云端状态")
                self.cloud.operate("cloud-"+c.split(".")[-1], revision)
            info = self.cloud.operate("cloud-status")
            self.cloud_revision = info["revision"]

            def summary(side):
                stamp = info.get(side+"Time")
                if not stamp:
                    return None
                count = info.get(side+"Count")
                return dict(savedAt=stamp, characters=[f"{count} 个角色"] if count else [],
                            bytes=0, uploadedAt=info.get("uploaded"), device="", here=False)
            return dict(signedIn=True, online=True, local=summary("local"), cloud=summary("remote"),
                        same=info["verifiedSame"], message="", revision=self.cloud_revision)
        if c == "saves.characters":
            if self.preview:
                return dict(sourceId=p.get("sourceId", ""), revision="", characters=[], message="", backupPath="")
            return self.native(c, p)
        if c not in ("saves.copy", "saves.status", "saves.setExtension"):
            unsupported()
        status = dict(extension="sixp218", directory="", sources=[], currentAccount="", message="")
        if self.preview:
            if c != "saves.status":
                status["message"] = "预览模式，未写入存档"
            return status
        if c != "saves.status":
            require(p["extension"].lstrip(".") == "sixp218", "掌机仅支持 sixp218 存档")
        folder = self.saves.account()
        if c == "saves.copy":
            require(self.phase == "idle" and p["sourceId"] == folder.name+"/"+self.saves.ORIGINAL,
                    "仅允许将本机 Steam 原版进度复制到基米档")
            status["message"] = self.saves.action("import")
        status.update(directory=str(folder), currentAccount=folder.name)
        for file in (self.saves.ORIGINAL, self.saves.MOD):
            path = folder/file
            if path.is_file() and not path.is_symlink():
                stat = path.stat()
                status["sources"].append(dict(id=folder.name+"/"+file, account=folder.name,
                    kind="official" if file==self.saves.ORIGINAL else "seamless", extension=path.suffix[1:],
                    bytes=stat.st_size, modifiedAt=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()))
        return status

    def outfit(self, model):
        path = self.panel/"outfits"/f"{model}.json"
        try:
            row = document(path, {})
            if row.get("schema") == "EldenNR.Outfit.v1" and row.get("model") == model:
                return row
        except (OSError, ValueError, AttributeError):
            pass
        return {}

    def image_url(self, image):
        if not image or image.suffix not in (".png", ".webp") or not image.is_file():
            return ""
        if image.is_symlink() or image.parent.is_symlink() or not image.resolve().is_relative_to(self.panel.resolve()):
            return ""
        if image.stat().st_size > 4*1024*1024:
            return ""
        return "data:image/"+image.suffix[1:]+";base64,"+base64.b64encode(image.read_bytes()).decode()

    @staticmethod
    def show_url(root, model, video=False):
        if not re.fullmatch(r"[0-9]{1,6}", str(model)) or root.is_symlink():
            return ""
        suffixes = (".mp4", ".webm") if video else (".webp", ".png", ".jpg", ".jpeg")
        for file in sorted(root.glob(f"{model}-*")):
            if (file.suffix.lower() in suffixes and re.fullmatch(r"[a-zA-Z0-9_.-]+", file.name)
                    and not file.is_symlink() and file.is_file()):
                return "/__skinshow__/"+file.name
        return ""

    def user_manifest(self, slot):
        folder = (slot or self.data)/"Skins/_user"
        if folder.is_symlink() or folder.parent.is_symlink():
            return []
        try:
            data = document(folder/"user-skins.json", {})
            if data.get("schema") != "EldenNR.UserSkins.v1":
                return []
            rows = {}
            for row in data["skins"]:
                n = row["slot"]
                if type(n) is not int or not 0 <= n < 10 or n in rows:
                    continue
                sizes = (f.get("length") for f in row.get("files", []) if isinstance(f, dict))
                source = row.get("source", 0)
                if type(source) is not int:
                    continue
                hero = (source-5000)//10 if 5000 <= source < 5100 else -1
                rows[n] = dict(slot=n, model=7900+n, name=str(row.get("name") or f"自制 {n}"),
                               source=source, hero=hero, parts=[str(x) for x in row.get("parts", [])],
                               sizeBytes=sum(x for x in sizes if type(x) is int and x > 0))
            return [rows[n] for n in sorted(rows)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def fallback_inventory(self):
        # Older installations without a working DeckWeb can still use DeckSkin
        # for the user-slot manifest. Its inventory is deliberately never used
        # to manufacture installed package records. WardrobePanel/outfits are
        # individual model descriptors, while skins.list.packs is the original
        # launcher package list.
        with self.skin_worker.lock:
            stamp = self.skin_worker.generation(self)
            with self.cache_lock:
                item, epoch = self.inventory_cache, self.epoch
                if item and item[0] > time.monotonic() and item[1] == stamp:
                    return item[2]
            try:
                inventory = self.skins.inventory()
            except (RuntimeError, subprocess.SubprocessError, OSError, ValueError, KeyError):
                inventory = {}
            with self.cache_lock:
                if epoch == self.epoch:
                    self.inventory_cache = time.monotonic()+10, stamp, inventory
            return inventory

    def skin_query(self, c, p):
        slot = None if self.preview else self.skins.active()
        source = (slot or self.data)/"Skins"
        model = None
        if c in ("skins.art", "skins.motion"):
            model = int(p.get("model", 0))
            require(0 <= model <= 999999)
            p = dict(model=model)

        def read(method):
            if self.preview:
                return self.skin_worker.call(self, method, p)
            return self.native(method, p, slot)

        result = None
        if self.extra.is_file() and (not self.preview or source.is_dir()):
            try:
                result = read(c)
                if self.preview and c in ("skins.library", "skins.library.check"):
                    # Only the inventory readers can see Windows package files.
                    raw = self.handle_command("skins.list", {})
                    result.update(raw)
                    for pack in result["packs"]:
                        pack.setdefault("onAccount", False)
            except (CommandError, subprocess.SubprocessError, OSError, ValueError) as exc:
                print(f"SkinWorker {c}: {getattr(exc, 'code', type(exc).__name__)}", file=sys.stderr)
                result = None
                if c in ("skins.library", "skins.library.check") and not self.preview:
                    # An unavailable account check does not invalidate the local
                    # inventory. Reuse it instead of starting an offline reader.
                    result = self.handle_command("skins.list", {})

        if model is not None:
            if result is not None:
                return result
            root = self.skinshow
            if c == "skins.motion":
                return dict(model=model, src=self.show_url(root, model, video=True))
            art = self.image_url(self.panel/"art"/f"{model}.webp") or self.show_url(root, model)
            if not art:
                icon = self.outfit(model).get("panelIconId")
                if type(icon) is int:
                    art = self.image_url(self.panel/"icons"/f"{icon}.png")
            return dict(model=model, art=art, motion=None)

        defaults = {"skins.portable.list": [], "skins.shop": dict(makers=[]),
                    "skins.credits": dict(credits={}), "skins.netdisk": dict(packs=[], links=[], folder="")}
        if c in defaults:
            return defaults[c] if result is None else result

        # WardrobePanel/outfits are model descriptors, not installed packages.
        # Only the original inventory knows which looks belong together and which
        # are licensed. An empty inventory is valid, even with a full catalog.
        users = c == "skins.user.list"
        state = result or {}
        if slot and result is None and users:
            try:
                inventory = self.fallback_inventory()
                # An unavailable legacy inventory must not hide the local
                # user-skins.json manifest behind an invented empty response.
                if "users" in inventory:
                    state["skins"] = inventory["users"]
            except (RuntimeError, subprocess.SubprocessError, OSError, ValueError, KeyError):
                pass
        if users:
            if "skins" not in state:
                state["skins"] = self.user_manifest(slot)
            return dict(slots=state.get("slots", 10), skins=state["skins"])
        state.setdefault("packs", [])
        state.setdefault("licenses", [])
        state["gameRunning"] = self.phase != "idle" or bool(state.get("gameRunning"))
        if c == "skins.list":
            return state
        state.setdefault("missing", [])
        state.setdefault("account", dict(signedIn=self.signed(), checking=False, problem="", checkedAt=""))
        state.setdefault("hdSize", 4096)
        state.setdefault("hdOffered", False)
        state.setdefault("importing", False)
        return state

    @staticmethod
    def _redeem_idle(message=""):
        return dict(state="idle", bytesDone=0, bytesTotal=0, bytesPerSecond=0,
                    message=message, skins=[])

    @staticmethod
    def _redeem_view(value):
        value = value if isinstance(value, dict) else {}
        view = dict(state=str(value.get("state", "idle")),
                    bytesDone=value.get("bytesDone", 0),
                    bytesTotal=value.get("bytesTotal", 0),
                    bytesPerSecond=value.get("bytesPerSecond", 0),
                    message=str(value.get("message", "")),
                    skins=value.get("skins", []))
        for key in ("bytesDone", "bytesTotal", "bytesPerSecond"):
            if type(view[key]) is not int or view[key] < 0:
                view[key] = 0
        if not isinstance(view["skins"], list):
            view["skins"] = []
        return view

    def _stop_redeem(self):
        worker, stage = self.redeem_worker, self.redeem_stage
        self.redeem_worker = self.redeem_stage = self.redeem_slot = None
        self.redeem_previous = None
        self.redeem_request_finished = False
        if worker:
            worker.stop()
        if stage:
            stage.cleanup()

    def _new_skin_stage(self):
        base = self.skins.BASE
        base.mkdir(mode=0o700, exist_ok=True)
        previous = self.skins.active()
        stage = tempfile.TemporaryDirectory(dir=base)
        tmp = Path(stage.name)
        slot = Path(tempfile.mkdtemp(dir=tmp, prefix="slot-"))
        (slot/"Runtime/Native").mkdir(parents=True)
        (slot/"Runtime/release-version.json").touch()
        (slot/"previous").write_text(previous.name if previous else "base")
        try:
            if previous:
                require(not any(x.is_symlink() for x in (previous/"Skins").rglob("*")))
                subprocess.run(["/usr/bin/cp", "-a", "--reflink=auto", previous/"Skins", slot/"Skins"],
                               capture_output=True, check=True)
            else:
                (slot/"Skins").mkdir()
                base_skins = self.data/"Skins"
                if base_skins.is_dir() and not base_skins.is_symlink():
                    for meta in base_skins.glob("*.json"):
                        if meta.is_file() and not meta.is_symlink():
                            shutil.copyfile(meta, slot/"Skins"/meta.name)
        except Exception:
            stage.cleanup()
            raise
        return stage, tmp, slot, previous

    def _commit_skin_stage(self, tmp, slot, previous):
        # An empty catalog is a valid local state, but it is never a successful
        # online redemption.  Without this guard an idle status from a request
        # that returned no files could replace the active marker with an empty
        # slot.
        require(self.skins.layers_for(slot), "在线皮肤下载未生成可用皮肤")
        require(not self.saves.running() and self.skins.active() == previous,
                "游戏或皮肤配置已变化")
        base = self.skins.BASE
        require(not (base/slot.name).exists())
        slot.rename(base/slot.name)
        marker = Path(tmp)/"marker"
        marker.write_text(slot.name)
        os.replace(marker, base/"active")
        self.invalidate(skins_only=True)
        self.skin_worker.stop()

    def _online_skin_call(self, c, p, slot):
        worker = RedeemWorker(slot)
        try:
            return worker.call(self, c, p)
        finally:
            worker.stop()

    def _redeem_finish(self, status, commit):
        worker, stage, slot, previous = (self.redeem_worker, self.redeem_stage,
                                          self.redeem_slot, self.redeem_previous)
        try:
            if commit:
                self._commit_skin_stage(Path(stage.name), slot, previous)
        except Exception:
            status = dict(self._redeem_view(status), state="failed", message="皮肤下载完成但校验失败")
        finally:
            self.redeem_worker = self.redeem_stage = self.redeem_slot = None
            self.redeem_previous = None
            self.redeem_request_finished = False
            if worker:
                worker.stop()
            if stage:
                stage.cleanup()
        self.redeem_state = self._redeem_view(status)
        return self.redeem_state

    def _redeem_start(self, p, command="skins.redeem.start"):
        require(not self.preview and self.extra.is_file(), "预览模式不连接在线皮肤服务")
        require(self.phase == "idle" and not self.saves.running(), "请先退出游戏")
        with self.redeem_lock:
            if self.redeem_worker is not None:
                return copy.deepcopy(self.redeem_state)
            stage, tmp, slot, previous = self._new_skin_stage()
            worker = RedeemWorker(slot)
            self.redeem_stage, self.redeem_slot = stage, slot
            self.redeem_previous, self.redeem_worker = previous, worker
            self.redeem_request_finished = False
            self.redeem_state = dict(self._redeem_idle("正在准备下载"), state="checking")

            def run():
                try:
                    value = worker.call(self, command, p)
                    with self.redeem_lock:
                        if self.redeem_worker is worker:
                            self.redeem_request_finished = True
                            self.redeem_state = self._redeem_view(value)
                except Exception:
                    with self.redeem_lock:
                        if self.redeem_worker is worker:
                            self._redeem_finish(dict(self.redeem_state, state="failed",
                                                     message="在线皮肤下载启动失败"), False)

            self.redeem_thread = threading.Thread(target=run, name="hajimi-redeem", daemon=True)
            self.redeem_thread.start()
            return copy.deepcopy(self.redeem_state)

    def _redeem_status(self):
        with self.redeem_lock:
            worker = self.redeem_worker
            if worker is None:
                return copy.deepcopy(self.redeem_state)
            # The initial skins.get/redeem.start call is asynchronous at this
            # layer.  Do not let the first 400 ms status poll win worker.lock
            # and observe the service's pre-request idle state.
            if not self.redeem_request_finished:
                return copy.deepcopy(self.redeem_state)
            initial_state = str(self.redeem_state.get("state", "")).lower()
            if initial_state in {"failed", "error", "cancelled", "canceled"}:
                return self._redeem_finish(copy.deepcopy(self.redeem_state), False)
        try:
            status = self._redeem_view(worker.call(self, "skins.redeem.status", {}))
        except Exception:
            with self.redeem_lock:
                if self.redeem_worker is not worker:
                    return copy.deepcopy(self.redeem_state)
                return self._redeem_finish(dict(self.redeem_state, state="failed",
                                                message="在线皮肤下载状态不可用"), False)
        with self.redeem_lock:
            if self.redeem_worker is not worker:
                return copy.deepcopy(self.redeem_state)
            self.redeem_state = status
            state = status["state"].lower()
            if state in {"failed", "error", "cancelled", "canceled"}:
                return self._redeem_finish(status, False)
            if state in {"idle", "done", "complete", "completed", "success", "succeeded"}:
                return self._redeem_finish(status, True)
            return copy.deepcopy(status)

    def _redeem_cancel(self):
        with self.redeem_lock:
            worker = self.redeem_worker
            if worker is None:
                return copy.deepcopy(self.redeem_state)
            try:
                status = self._redeem_view(worker.call(self, "skins.redeem.cancel", {}))
            except Exception:
                status = dict(self.redeem_state, state="cancelled", message="已取消皮肤下载")
            return self._redeem_finish(status, False)

    def wardrobe(self, c, p):
        if c in SKIN_QUERIES:
            return self.skin_query(c, p)
        if c == "skins.hdSize":
            if self.preview:
                return dict(bytes=0, size=0, online=False, message="preview mode")
            return self.native(c, p)
        if c == "skins.get":
            if self.preview:
                return self._redeem_idle("preview mode")
            return self._redeem_start(p, command="skins.get")
        if c == "skins.launchCheck":
            if not self.preview:
                slot = self.skins.active()
                if slot:
                    self.skins.layers_for(slot)
            return dict(started=False, packs=[], status=dict(state="ready", message="", skins=[]))
        if c == "skins.redeem.status":
            return self._redeem_status() if not self.preview else self._redeem_idle("preview mode")
        if c == "skins.redeem.start":
            if self.preview:
                return self._redeem_idle("preview mode")
            return self._redeem_start(p)
        if c == "skins.redeem.cancel":
            if self.preview:
                return self._redeem_idle("preview mode")
            return self._redeem_cancel()
        if c in ("dialog.pickSkin", "skins.dropped"):
            if self.preview:
                return dict(path="")
            choices = self.skins.inbox()
            if c == "skins.dropped":
                choices = [x for x in choices if x.name == p["name"]]
            require(len(choices) == 1, "请将要导入的单个文件或目录放入 wardrobe/inbox")
            return dict(path=choices[0].name)
        if c in ("skins.portable.get", "skins.portable.remove"):
            if not self.preview and self.extra.is_file():
                require(self.phase == "idle", "请先退出游戏")
                return self.skin_operation(c, p)
            return dict(ok=True, removed=False, installed=False, id=p.get("id", p.get("packageId", "")),
                        portable=[], message="preview mode")
        if c not in ("skins.setEnabled", "skins.install", "skins.importLicense", "skins.user.import",
                     "skins.inspect", "skins.user.inspect", "skins.uninstall", "skins.user.delete",
                     "skins.user.rename"):
            unsupported()
        require(self.phase == "idle", "请先退出游戏")
        if self.preview:
            if c.startswith("skins.user."):
                return dict(skins=[], slots=10, sets=[], free=10, path="", title="")
            if c == "skins.importLicense":
                return dict(license=dict(state="invalid", serial=""))
            if c == "skins.inspect":
                unsupported("预览模式不读取外部皮肤包")
            return dict(message="预览模式，未修改皮肤", packs=[])
        if c in ("skins.setEnabled", "skins.uninstall") and re.fullmatch(r"wardrobe-[0-9]+", p["packageId"]):
            unsupported("内置衣柜资源由整合包管理，请在游戏中选择外观")
        if c == "skins.setEnabled":
            require(type(p["enabled"]) is bool and any(x["id"] == p["packageId"] for x in self.skins.inventory()["packs"]))
            self.skins.change(toggle=(p["packageId"], p["enabled"]))
        elif c in ("skins.install", "skins.importLicense", "skins.user.import", "skins.inspect", "skins.user.inspect"):
            source = next((x for x in self.skins.inbox() if p["path"] in (x.name, str(x))), None)
            require(source and not any(x.is_symlink() for x in source.rglob("*")), "只能从 wardrobe/inbox 导入")
            if c == "skins.importLicense":
                require(source.is_file() and source.suffix.lower() == ".nrkey")
                return self.skin_operation(c, dict(path=str(source)))
            if c.endswith("inspect") or c == "skins.user.import":
                return self.skin_operation(c, dict(p, path=str(source)))
            require(source.is_file() and source.suffix.lower() == ".nrskin")
            self.skins.change(source=source)
        else:
            return self.skin_operation(c, p)
        return self.wardrobe("skins.list", {})

    def play(self):
        # Matchmaking may have completed in the worker between two UI polls.
        if self.room_kind != "steam" and (self.worker.process or self.room_kind == "lan"):
            mode = self.native("deck.launchMode", {})
            if mode["lan"]:
                return lan_compat.play(self.deck, self.choice, self.compat, mode["steamId"])
            require(self.room_kind != "lan", "联机会话已结束，请重新进入房间")
        # deck_friends.check verifies nrsc.dll and environment() strips ELDENNR_LAN_*.
        friends = self.room_kind == "steam" or self.options["friends"]
        return self.deck.play(self.choice, friends=friends or any(k.startswith("ELDENNR_LAN_") for k in os.environ))

    def network(self, c, p):
        if c == "lan.components.check":
            return lan_compat.components(self.compat)
        if not self.preview:
            if c in ("lan.start", "special.enter", "special.resume", "special.prepareGame"):
                lan_compat.require_components(self.compat, game=c != "lan.start")
            if c == "lan.relays.probe":
                lan_compat.validate_relays(p["relayServers"])
            try:
                result = self.native(c, p)
            except CommandError as exc:
                if c in ("lan.start", "special.enter") and exc.code == "COMMAND_FAILED":
                    raise CommandError(exc.code, "联机启动失败，请检查房间参数、EasyTier 版本、TUN 和 CAP_NET_ADMIN") from None
                raise
            if c == "lan.save" and result["status"].get("settings"):
                lan_compat.save_preferences(self.compat, result["status"]["settings"])
            if c == "lan.status":
                check = lan_compat.components(self.compat, game=False)
                if check["issues"]:
                    result.update(toolsReady=False, message=check["message"])
            if c == "lan.room.copy":
                lan_compat.copy_code(result["roomCode"])
            if c in ("special.enter", "special.prepareGame"):
                self.room_kind = "lan"
            elif c == "special.exit":
                self.room_kind = ""
            return result

        if c in ("lan.status", "lan.save", "lan.room.import"):
            if c == "lan.save":
                self.lan_preview.update({k:v for k,v in p.items() if k in self.lan_preview})
            elif c == "lan.room.import":
                self.lan_preview = lan_compat.decode_room(p["roomCode"], p.get("playerName", ""), self.lan_preview)
            status = dict(settings=copy.deepcopy(self.lan_preview), toolsReady=False, isRunning=False,
                          isConnecting=False, state="stopped", message="本地预览，未连接虚拟网络",
                          virtualIp="", peers=[], easyTierVersion="", connectedRelayCount=0,
                          elapsedSeconds=0, relayOnly=False, socksPort=0)
            return status if c == "lan.status" else dict(message=status["message"], status=status)
        if c == "lan.room.copy":
            return dict(message="预览未写入剪贴板", roomCode=lan_compat.encode_room(self.lan_preview | p))
        if c == "lan.relays.catalog":
            return dict(revision=0, defaults=[], optional=[])
        if c == "lan.relays.load":
            return {}
        if c == "lan.relays.probe":
            return []
        if c == "lan.party.status":
            return dict(message="", virtualIp="", listening=False, peers=[], local=dict(gameRunning=False),
                        autoRejoin=None)
        if c == "special.status":
            return dict(toolsReady=False, isActive=False, phase="idle", message="", playerName="",
                        steamId="", hasPendingSession=False, canEnter=False, canExit=False)
        unsupported("预览模式不会启动或修改联机网络")

    def room(self, c, p):
        if self.preview:
            if c == "lobby.chat":
                return dict(messages=[], gone=[], last=0, online=False, message="只读预览")
            if c == "lobby.match.status":
                return dict(state="off", fits=0, message="", acted=False, prefs=None, since="", found=None)
            if c == "lobby.join.status":
                return dict(roomId="", roomName="", done=True, launch=False, failed=False,
                            message="", links=[], slow=False, step=0)
            if c == "lobby.room":
                return None
            if c == "lobby.player.run":
                return dict(ok=True, started=False, running=False, runId="", message="preview mode")
            if c in ("lobby.avatar.set", "lobby.voice.set"):
                return dict(ok=True, saved=False, avatar="", voice=None, message="preview mode")
            if c in ("lobby.shout", "lobby.report", "lobby.appeal", "lobby.banappeal"):
                return dict(ok=True, sent=False, submitted=False, accepted=False, message="preview mode")
            if c.startswith("lobby.group."):
                return dict(ok=True, created=False, joined=False, acted=False, group=None,
                            members=[], message="preview mode")
            if c in ("lobby.emote.upload", "lobby.emote.delete"):
                return dict(ok=True, uploaded=False, deleted=False, emotes=[], message="preview mode")
            if c == "lobby.taken":
                return dict(ok=True, taken=False, items=[], message="preview mode")
            unsupported("预览模式下大厅只读，未发出请求")
        if c == "lobby.host":
            require(p.get("kind") in ("steam", "lan"))
            if p["kind"] == "lan":
                lan_compat.require_components(self.compat)
        if c == "lobby.join" and p.get("roomCode"):
            lan_compat.require_components(self.compat)
        result = self.native(c, p)
        if c == "lobby.host":
            self.room_kind = p["kind"]
        elif c == "lobby.join" and not result.get("failed"):
            self.room_kind = "steam" if result.get("done") and result.get("launch") else "lan"
        elif c in ("lobby.join.cancel", "lobby.close") or (c == "lobby.join.status" and result.get("failed")):
            self.room_kind = ""
        elif c in ("lobby.match.status", "lobby.match.answer"):
            found = result.get("found") or {}
            if found.get("accepted") and found.get("kind") in ("steam", "lan"):
                self.room_kind = found["kind"]
        return result

    def lobby(self, c, p):
        if c in ("lobby.tags.set", "lobby.tags.mine", "lobby.fixed.save", "lobby.fixed.enter"):
            if not self.preview and self.extra.is_file():
                return self.native(c, p)
            if c == "lobby.tags.set":
                tags = p.get("tags", p.get("mine", []))
                require(isinstance(tags, (list, dict)))
                if isinstance(tags, list):
                    require(all(isinstance(tag, str) and len(tag) <= 64 for tag in tags))
                self.lobby_tags_preview["mine"] = copy.deepcopy(tags)
                return dict(self.lobby_tags_preview, saved=False, ok=True)
            if c == "lobby.tags.mine":
                return dict(self.lobby_tags_preview, ok=True, saved=False)
            if c == "lobby.fixed.save":
                name = p.get("name", "")
                password = p.get("password", "")
                require(isinstance(name, str) and isinstance(password, str)
                        and len(name) <= 128 and len(password) <= 128)
                self.lobby_fixed_preview = {"name": name, "password": password}
                return dict(self.lobby_fixed_preview, saved=False, ok=True)
            return dict(self.lobby_fixed_preview, entered=False, saved=False, ok=True)
        if c in ROOM_COMMANDS:
            return self.room(c, p)
        if c in SOCIAL_READS or c in SOCIAL_WRITES:
            if not self.preview and self.extra.is_file():
                return self.native(c, p)
            if c == "ratings.query":
                return dict(ratings=[], mine=None, average=0, count=0, online=False, message="")
            if c == "ratings.board":
                return dict(rows=[], page=0, pages=0, total=0, online=False, message="")
            if c == "surveys.context":
                return dict(lastPlay=None, survey=None, eligible=False, online=False,
                            message="preview mode")
            if c in ("feedback.tracker", "feedback.config"):
                return dict(enabled=False, state="offline", items=[], online=False, message="")
            return dict(ok=True, submitted=False, rated=False, online=False, message="preview mode")
        if c in LAN_COMMANDS:
            return self.network(c, p)
        if c == "lobby.steam.addFriend" and not self.preview:
            import deck_friends
            deck_friends.open_friends()
            return dict(message="已打开 Steam 好友窗口，请选择要添加的好友")
        if c == "lobby.list":
            listing = dict(online=False, rooms=[], current=None, checkedAt=now(), halls={}, matching={},
                           matchingSteam={}, more={}, message="", version=self.release.get("releaseId", ""))
            if not self.preview:
                if self.extra.is_file():
                    listing.update(self.native(c, p))
                else:
                    import deck_lobby
                    rows = deck_lobby.browse(ROOT, self.update.release())
                    for i, (name, kind, mode, phase, count, lock, compat) in enumerate(rows):
                        nums = count.split("/") if "/" in count else [0, 0]
                        listing["rooms"].append(dict(id=str(i), name=name, kind=kind.lower(), mode=mode,
                            phase=phase, players=int(nums[0]), capacity=int(nums[1]), members=[], host=dict(name=name),
                            locked=lock=="上锁", compatible=False, mine=False, note="只读 · "+compat))
                    listing["online"] = True
            if listing["current"]:
                self.room_kind = listing["current"]["kind"]
            return listing
        if c == "lobby.me":
            me = dict(playerName=self.preview_user, avatar="", avatarUrl="", steamAvatar=False,
                      share=False, card=None, voice=None, yongyeLevel=None, deepLevel=None,
                      shenyuanLevel=None, sponsor=None, bubble=None)
            if not self.preview and self.signed():
                try:
                    info = self.native(c, p)
                    if isinstance(info, dict):
                        me.update(info)
                except (CommandError, OSError, subprocess.TimeoutExpired, RuntimeError):
                    # Even a failed session startup should leave the lobby usable offline.
                    with self.cache_lock:
                        entry = self.cache.get(("account.status", "{}"))
                    if entry and entry[0] > time.monotonic() and entry[1] == self.session_version():
                        status = entry[2]
                        me.update(playerName=status.get("nickname") or status.get("username", ""),
                                  avatar=status.get("avatar", ""), avatarUrl=status.get("avatarUrl", ""))
            return me
        if not self.preview and self.extra.is_file() and c == "lobby.tags" and not p.get("accountId"):
            return dict(tags={}, mine=[], ties=[], picks=0, title="", titleMin=0, metDays=0,
                        online=False, message="缺少 accountId，返回安全默认资料")
        if not self.preview and self.extra.is_file() and c in (
                "lobby.tags", "lobby.hall", "lobby.emotes", "lobby.hall.channels",
                "lobby.hall.send", "lobby.player", "lobby.avatar", "lobby.emote", "lobby.mates"):
            return self.native(c, p)
        states = {
            "lobby.tags": dict(tags={}, mine=[], ties=[], picks=0, title="", titleMin=0, metDays=0),
            "lobby.hall": dict(messages=[], gone=[], last=0, online=False, message=""),
            "lobby.hall.channels": dict(channels=[], groups=[]),
            "lobby.emotes": dict(emotes=[], slots=0, daily=0, today=0),
            "lobby.fixed": dict(name="", password=""),
            "lobby.blocks": dict(owner="", blocked=[]),
            "lobby.presence": dict(online=False),
            "lobby.mates": dict(mates=[]),
            "lobby.steam.addFriend": dict(message="预览模式，未打开 Steam"),
        }
        if c in states:
            return states[c]
        unsupported("此联机操作暂不可用，掌机支持 Steam 好友开局")

    def check_feed(self, ready, result):
        try:
            _, feed = self.update.check()
            latest = feed["latest"]
            available = self.update.version(latest["contentVersion"]) > self.update.version(self.release["contentVersion"])
            result.update(latest=latest, state="available" if available else "current",
                          message="有可用更新" if available else "已是最新版本")
        except Exception:
            result.update(state="offline", message="未取得有效的更新信息，仍可离线游玩")
        finally:
            result["checkedAt"] = now()
            ready.set()

    def updates(self, c, p):
        if c == "updates.launcher.auto":
            return dict(state="idle", version="", message="", kind="")
        if c == "updates.overview":
            return dict(contentVersion=self.release["contentVersion"], launcherVersion=self.version,
                        flavor=self.release.get("appearanceFlavor", "friend"), flavorLabel="好友版",
                        downloadDirectory=self.update_options["downloadDirectory"],
                        defaultDownloadDirectory="", feedConfigured=not self.preview,
                        foundPackages=[], blockers=[], blockerDetails=[], installedRelease=self.release,
                        launcherAuto=self.updates("updates.launcher.auto", {}))
        if c == "updates.feed.check":
            result = dict(state="offline", message="预览模式，未联网检查", checkedAt=now(),
                          latest=None, package=None, fullPackages=[], preview=None, netdisks=[])
            if self.preview:
                return result
            with self.feed_lock:
                if self.feed_ready is None or (not p.get("poll") and self.feed_ready.is_set()):
                    self.feed_ready = threading.Event()
                    self.feed_result = result.copy()
                    threading.Thread(target=self.check_feed, args=(self.feed_ready, self.feed_result),
                                     daemon=True).start()
                ready, completed = self.feed_ready, self.feed_result
            if ready.wait(0.5):
                return completed
            return dict(result, state="checking", message="正在核对更新信息", paused=False)
        if c == "updates.status":
            return dict(preparing=False, installing=False, progress=dict(status="IDLE", message="", percent=0))
        if c == "updates.download.status":
            return dict(state="idle", packageId="", bytesDone=0, bytesTotal=0, bytesPerSecond=0, message="")
        if c in ("updates.settings", "updates.configure"):
            if c == "updates.configure":
                for key, val in p.items():
                    require(key in self.update_options or key == "autoUpdateGame")
                    require(type(val) is (str if key == "downloadDirectory" else bool))
                if "downloadDirectory" in p and not self.preview:
                    unsupported("掌机更新使用固定目录")
                if "autoUpdateGame" in p:
                    self.settings("settings.write", dict(autoUpdate=p["autoUpdateGame"]))
                self.update_options.update({k: v for k, v in p.items() if k in self.update_options})
            return dict(self.update_options, autoUpdateGame=self.options["autoUpdate"])
        if c in ("updates.components", "updates.servers.check"):
            return []
        unsupported()

    def settings(self, c, p):
        if c in ("settings.read", "settings.status", "settings.get", "settings.write", "settings.save"):
            if c in ("settings.write", "settings.save"):
                require(self.phase == "idle")
                for key in self.options:
                    if key in p:
                        require(type(p[key]) is bool)
                        if not self.preview and key != "friends":
                            (self.auto if key=="autoSync" else self.update).configure(p[key])
                        self.options[key] = p[key]
            return dict(self.options, language=self.language, **self.game_path())
        if c == "settings.setGamePath":
            if not self.preview:
                unsupported("掌机使用 Steam 库中的游戏路径")
            executable = Path(p["executablePath"])
            require(executable.name.lower() == "nightreign.exe")
            self.preview_game = executable.parent
            return self.game_path()
        if c in ("settings.autoDetect", "settings.dismissSetup"):
            return self.game_path()
        if c == "themes.list":
            items = []
            for f in self.themes.glob("*/manifest.json"):
                if f.resolve().is_relative_to(self.themes.resolve()) and not f.is_symlink():
                    items.append(dict(id=f.parent.name, manifest=document(f, {})))
            return dict(themes=items, baseUrl="/__theme__/",
                        home=self._config_section("themes", {}).get("home", ""))
        if c == "themes.setHome":
            value = p.get("home", p.get("themeId", p.get("id", "")))
            require(isinstance(value, str) and len(value) <= 256 and ".." not in Path(value).parts)
            if value:
                candidate = _safe_child(self.themes, value)
                require(candidate is not None and candidate.is_dir(), "主题不存在")
            section = self._config_section("themes", {})
            section["home"] = value
            self._set_config_section("themes", section)
            return self.settings("themes.list", {})
        if c == "themes.clearHome":
            section = self._config_section("themes", {})
            section["home"] = ""
            self._set_config_section("themes", section)
            return self.settings("themes.list", {})
        if c == "themes.title":
            return {}
        if c == "storage.status":
            folders = dict(cache="RuntimeCache", run="Logs", export="Diagnostics", sticker="Lobby/Stickers",
                           web="WebView2", mod="Mods", crashDump="CrashDumps")
            res = {k+"Bytes": 0 if self.preview else size(self.data/v) for k, v in folders.items()}
            res.update(exportCount=0, crashDumpDrive="Home", warnings=[])
            return res
        if c == "storage.previewLogs":
            return self._storage_preview(p.get("keepRecent", 3))
        if c in STORAGE_TARGETS:
            return self._storage_result(c, preview=self.preview)
        if c == "logs.list":
            return dict(logs=self.logs)
        if c in ("logs.read", "logs.copy"):
            entry = next((r for r in self.logs if r["id"] == p["runId"]), None)
            require(entry, "本次会话中没有该日志")
            if c == "logs.copy" and not self.preview:
                lan_compat.copy_code(json.dumps(entry, ensure_ascii=False))
            return entry
        if c in ("logs.openDirectory", "records.openDirectory", "saves.openDirectory",
                 "themes.openDirectory", "mods.openDirectory", "storage.openDirectory"):
            if not self.preview:
                require(os.environ.get("SteamGamepadUI") != "1", "游戏模式不支持打开系统文件管理器，请切到桌面模式查看")
                paths = {"logs": self.data/"Logs", "records": self.deck.RECORDS,
                         "themes": self.themes, "mods": self.data/"Mods", "saves": self.saves.ROOT,
                         "storage": self.data}
                subprocess.Popen(["xdg-open", str(paths[c.split(".")[0]])])
            return dict(opened=not self.preview)
        defaults = {
            "profiles.cleanup": dict(stale=[], retired=[]),
            "maintenance.status": dict(busy=False, message="", launch=self.status()),
            "backups.list": dict(bytes=0, backups=[], items=[]),
            "proxy.read": dict(mode="system", protocol="http", host="", port=0, username="", password=""),
            "diagnostics.settings.read": dict(hksLifetime=False, spEffectObserver=False, blackScreen=False),
            "diagnostics.flight.status": dict(enabledForNextLaunch=False, installed=False, message="", state="idle"),
            "diagnostics.blackScreen.status": dict(enabled=False, message="", state="idle"),
            "hud.layout.read": dict(conditionGauge="default"),
            "coop.guard.read": dict(enabled=False),
            "feedback.config": dict(source="", formUrl="", pageUrl="", canSubmit=False, canAttachDiagnostics=False),
            "feedback.tracker": dict(items=[], state="offline", message="", fetchedAt="", source=""),
        }
        if c == "proxy.read":
            value = self._config_section("proxy", defaults[c])
            return dict(defaults[c], **value)
        if c == "proxy.save":
            value = dict(self._config_section("proxy", defaults["proxy.read"]))
            for key in defaults["proxy.read"]:
                if key in p:
                    value[key] = p[key]
            require(value.get("protocol", "http") in ("http", "https", "socks5"))
            require(isinstance(value.get("port", 0), int) and 0 <= value["port"] <= 65535)
            self._set_config_section("proxy", value)
            return dict(defaults["proxy.read"], **value)
        if c == "diagnostics.settings.read":
            return dict(defaults[c], **self._config_section("diagnostics", defaults[c]))
        if c == "diagnostics.settings.write":
            value = dict(self._config_section("diagnostics", defaults["diagnostics.settings.read"]))
            for key in defaults["diagnostics.settings.read"]:
                if key in p:
                    require(type(p[key]) is bool)
                    value[key] = p[key]
            self._set_config_section("diagnostics", value)
            return dict(value)
        if c in defaults:
            return defaults[c]
        unsupported()

    def stage_config(self, data, c, p):
        paths = {"seamless": "SeamlessCoop/nrsc_settings.ini",
                 "fpsfov": "FPSFOV/NightreignFPSFOV/config.ini",
                 "revenant.logging": "RevenantFix/RevenantFix.ini",
                 "damagemeter.effects": "DamageMeter/DamageMeter.ini"}
        key = c[5:].rsplit(".", 1)[0]
        if key not in paths:
            unsupported("当前掌机方案未安装此插件")
        profile = document(ROOT/"profile-v1.json", {})
        pid = profile["id"]
        require(re.fullmatch(r"[\w-]+", pid))
        entry = next((i for i in profile["nativePlugins"] if i["id"] == p["entryId"]), None)
        require(entry, "请重新选择插件")
        plugin = Path(entry["managedRelativePath"])
        require(plugin.parent == Path("Runtime/Native")/paths[key].split("/")[0]
                and plugin.suffix.lower() == ".dll")
        profiles = data/"Profiles"
        (profiles/pid).mkdir(parents=True)
        (profiles/"index-v1.json").write_text(json.dumps(dict(schemaVersion=1, activeProfileId=pid,
                                                              profileIds=[pid])))
        (profiles/pid/"profile-v1.json").write_text(json.dumps(profile))
        (data/plugin.parent).mkdir(parents=True)
        (data/plugin).touch()
        rel = Path("Runtime/Native")/paths[key]
        src, dest = self.data/rel, data/rel
        require(src.resolve() == src and src.is_file(), "插件配置不可用")
        original = src.read_bytes()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(original)
        return src, dest, original

    def apply_config(self, src, dest, original):
        require(dest.is_file() and not dest.is_symlink())
        updated = dest.read_bytes()
        if updated == original:
            return
        if src.name == "nrsc_settings.ini":
            require(re.findall(rb"(?mi)^\s*save_file_extension\s*=\s*(\w+)", updated) == [b"sixp218"],
                    "请使用掌机专用存档后缀 sixp218")
        require(not self.saves.running() and src.resolve() == src and src.read_bytes() == original,
                "游戏或配置已变化，请刷新")
        with tempfile.NamedTemporaryFile(dir=src.parent, prefix=src.name+".backup-", delete=False) as f:
            f.write(original)
        with tempfile.NamedTemporaryFile(dir=src.parent, delete=False) as f:
            f.write(updated)
        os.replace(f.name, src)

    def native(self, c, p, slot=None):
        """Keep social services warm. Writes to staged files still use isolated processes."""
        if self.preview or not self.extra.is_file():
            unsupported("缺少掌机扩展，请先构建 webui/DeckWeb.csproj 并部署 webui/app")
        # The picker's looks and WIP artwork depend on the same wardrobe and account session.
        if c in SKIN_QUERIES or c in ONLINE_SKIN_READS or c == "sponsor.picks":
            return self.skin_worker.call(self, c, p)
        if c.startswith(SOCIAL):
            if c == "records.read":
                require(not (self.deck.RECORDS/p["file"]).is_symlink())
            return self.worker.call(self, c, p)
        with tempfile.TemporaryDirectory(prefix="hajimi-web-", dir=runtime_root()) as private:
            home = Path(private)
            data = home/"Data"
            env = prepare_home(home, self.update.release())
            command = [ROOT/"dotnet/dotnet", self.extra, c]
            timeout = 65
            if c == "saves.characters":
                folder = self.saves.account()
                name = next((x for x in (self.saves.ORIGINAL, self.saves.MOD)
                             if p["sourceId"] == folder.name+"/"+x), None)
                require(name and not self.saves.running(), "请退出游戏并选择本机存档")
                target = home/"save"/folder.name
                target.mkdir(parents=True)
                (target/name).write_bytes(self.saves.read(folder/name))
                (home/"coop.ini").write_text("save_file_extension = sixp218\n")
                p = dict(p, account=folder.name)
            elif c.startswith("mods."):
                staged = self.stage_config(data, c, p)
            elif slot:
                # Match deck_skins.run's read-only runtime, offline converter and isolated Wine prefix.
                wrapper = ["/usr/bin/bwrap", "--die-with-parent", "--unshare-net", "--ro-bind", "/", "/",
                           "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--bind", home, home,
                           "--ro-bind" if c.endswith(".list") else "--bind", slot, data,
                           "--ro-bind", self.skins.NATIVE, data/"Runtime/Native",
                           "--ro-bind", self.update.release(), data/"Runtime/release-version.json",
                           "--chdir", home]
                if c in ("skins.user.import", "skins.user.inspect"):
                    work = self.skins.BASE/"wine"
                    require(not work.is_symlink() and not (work/"prefix").is_symlink())
                    work.mkdir(mode=0o700, exist_ok=True)
                    def win(path):
                        return "Z:"+str(path).replace("/", "\\")
                    env.update(HOME=str(work), WINEPREFIX=str(work/"prefix"), WINEDEBUG="-all",
                               WINEDLLOVERRIDES="mshtml=", DOTNET_PROCESSOR_COUNT="3",
                               DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1", HAJIMI_SESSION=win(private))
                    wrapper.extend(["--bind", work, work])
                    command = [self.deck.STEAM/"common/Proton 11.0/files/bin/wine",
                               ROOT/"lowvram/runtime/dotnet.exe", win(self.extra), c]
                    p = dict(p, game=win(self.deck.STEAM/"common/ELDEN RING NIGHTREIGN/Game"), path=win(p["path"]))
                    timeout = 290
                command = wrapper+["--"]+command
            result = subprocess.run(command, input="\n"+json.dumps(p)+"\n", text=True, encoding="utf8",
                                    errors="replace", capture_output=True, cwd=home, env=env, timeout=timeout)
            if result.returncode == 4:
                unsupported()
            if result.returncode:
                self._record_error(
                    c,
                    "DeckWebExit",
                    (result.stderr or result.stdout or "").strip()[:240],
                    returncode=result.returncode,
                )
                raise CommandError("COMMAND_FAILED", "原版组件未完成操作，请检查版本、输入及连接")
            output = json.loads(result.stdout.strip().lstrip("\ufeff"))
            if c.startswith("mods.") and c.endswith(".save"):
                self.apply_config(*staged)
            return output

    def skin_operation(self, c, p):
        require(not self.saves.running(), "请先退出游戏")
        previous = self.skins.active()
        base = self.skins.BASE
        base.mkdir(mode=0o700, exist_ok=True)
        if c == "skins.uninstall":
            require(any(row["id"] == p["packageId"] for row in self.skins.inventory()["packs"]))
        if c in ("skins.user.rename", "skins.user.delete"):
            require(type(p["slot"]) is int and p["slot"] >= 0)
        if c == "skins.user.import":
            require(p["sets"] and isinstance(p["sets"], list))
        # Stage under the same filesystem. A failed import never becomes an active slot.
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            slot = Path(tempfile.mkdtemp(dir=tmp, prefix="slot-"))
            (slot/"Runtime/Native").mkdir(parents=True)
            (slot/"Runtime/release-version.json").touch()
            (slot/"previous").write_text(previous.name if previous else "base")
            if previous:
                require(not any(x.is_symlink() for x in (previous/"Skins").rglob("*")))
                subprocess.run(["/usr/bin/cp", "-a", "--reflink=auto", previous/"Skins", slot/"Skins"],
                               capture_output=True, check=True)
            else:
                (slot/"Skins").mkdir()
                base_skins = self.data/"Skins"
                if base_skins.is_dir() and not base_skins.is_symlink():
                    for meta in base_skins.glob("*.json"):
                        if meta.is_file() and not meta.is_symlink():
                            shutil.copyfile(meta, slot/"Skins"/meta.name)
            result = self._online_skin_call(c, p, slot) if c in ONLINE_SKIN_WRITES else self.native(c, p, slot)
            if c.endswith("inspect"):
                result["path"] = Path(p["path"]).name
                return result
            if c == "skins.importLicense" and result["license"]["state"] != "ok":
                return result
            self.skins.layers_for(slot)
            require(not self.saves.running() and self.skins.active() == previous, "游戏或皮肤配置已变化")
            require(not (base/slot.name).exists())
            slot.rename(base/slot.name)
            marker = Path(tmp)/"marker"
            marker.write_text(slot.name)
            os.replace(marker, base/"active")
            return result
