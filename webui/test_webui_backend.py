"""Offline tests. No Steam, external services or installed game writes."""
import base64
import hashlib
import io
import os
import http.client
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import json
from pathlib import Path
import shutil
import tempfile
import threading
import tarfile
import unittest
import uuid
from urllib.parse import quote
from unittest.mock import Mock, patch

from webui import build_release, doctor, lan_compat, launch_chrome, server
from webui.bridge import CommandError, local_urls


class Backend(unittest.TestCase):
    def setUp(self):
        # Windows sandboxes can lose access to mkdtemp's explicit 0700 ACL.
        parent = Path(tempfile.gettempdir()).resolve()
        self.root = parent/("hajimi-fixture-"+uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(self.cleanup_fixture, parent)
        web = self.root/"WebRoot"
        self.assets = web/"assets"
        self.assets.mkdir(parents=True)
        self.ui = self.root/"fixture-ui"
        self.ui.mkdir()
        (web/"index.html").write_text(
            '<html><head><meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; connect-src https://api.example; object-src \'none\'">'
            '<script src="/assets/app.js"></script></head><body><main></main></body></html>')
        (self.ui/"deck-bridge.js").write_bytes(b"/* fixture */")
        self.closed = threading.Event()
        self.server = server.Server(web, preview=True, static=self.ui, on_close=self.closed.set)
        self.addCleanup(self.server.server_close)
        self.worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def cleanup_fixture(self, parent):
        self.assertEqual(self.root.resolve(), self.root)
        self.assertEqual(self.root.parent, parent)
        self.assertTrue(self.root.name.startswith("hajimi-fixture-"))
        shutil.rmtree(self.root)

    def request(self, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        with closing(conn):
            if body is not None:
                headers.setdefault("Content-Type", "application/json")
            conn.request("GET" if body is None else "POST", path, body, headers)
            r = conn.getresponse()
            return r.status, r.headers, r.read()

    def rpc(self, command, payload=None, error=None):
        req = dict(version=1, id="test", command=command, payload=payload or {})
        status, _, raw = self.request("/__deck__/rpc", json.dumps(req))
        self.assertEqual(status, 200)
        result = json.loads(raw)
        self.assertEqual(result["id"], "test")
        if error:
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["code"], error)
            self.assertTrue(result["error"]["message"])
        else:
            self.assertTrue(result["ok"], result.get("error"))
            return result["data"]

    def test_preview_rooms_are_read_only(self):
        with patch.object(self.server.bridge, "native", side_effect=AssertionError) as native:
            for c in ("host", "update", "close", "kick", "host.give", "join", "join.cancel",
                      "chat.send", "match.start", "match.answer", "match.cancel"):
                self.rpc("lobby."+c, {"kind": "steam"}, error="NOT_SUPPORTED_ON_DECK")
            self.assertEqual(self.rpc("lobby.chat")["messages"], [])
            self.assertFalse(self.rpc("lobby.join.status")["launch"])
            self.assertIsNone(self.rpc("lobby.room", {"id": "demoRoom0001"}))
            self.assertEqual(self.rpc("lobby.match.status")["state"], "off")
            for cmd in ("lan.start", "lan.stop", "lan.route", "special.enter"):
                self.rpc(cmd, error="NOT_SUPPORTED_ON_DECK")
            native.assert_not_called()

    def test_steam_room_routing(self):
        bridge = self.deck_bridge()
        room = dict(id="demoRoom0001", name="Deck", kind="steam")
        join = dict(roomId=room["id"], roomName="Deck", done=True, launch=True, failed=False,
                    slow=False, links=[], step=3, message="ok")
        chat = dict(messages=[dict(id=1, text="fixture")], gone=[], last=1, online=True, message="")
        answers = {"lobby.room":room, "lobby.chat":chat, "lobby.chat.send":chat,
                   "lobby.join":join, "lobby.join.status":join, "lobby.host":{"list":{"current":room}}}
        with patch.object(bridge, "native", side_effect=lambda c,p: answers.get(c, {"message":"ok"})) as native:
            for c, payload in [
                ("host", {"kind":"steam", "name":"Deck", "capacity":3}), ("room", {"id":room["id"]}),
                ("update", {"note":"fixture"}), ("chat", {"after":0}), ("chat.send", {"text":"fixture"}),
                ("kick", {"id":"abcdefghijklmnop"}), ("host.give", {"id":"abcdefghijklmnop"}),
                ("close", {}), ("join", {"roomId":room["id"]}), ("join.status", {}),
                ("join.cancel", {}), ("match.start", {}), ("match.answer", {"accept":True}),
                ("match.status", {}), ("match.cancel", {})]:
                cmd = "lobby."+c
                self.assertEqual(self.rpc(cmd, payload), answers.get(cmd, {"message":"ok"}))
                native.assert_called_with(cmd, payload)
                if c in ("host", "join"):
                    self.assertEqual(bridge.room_kind, "steam")
                    bridge.play()
                    bridge.deck.play.assert_called_with("V24", friends=True)
            self.rpc("lobby.host", {"kind":"unknown"}, error="INVALID_ARGUMENT")
            native.side_effect = None
            native.return_value = {"found":{"kind":"steam", "accepted":True}}
            self.rpc("lobby.match.status")
            self.assertEqual(bridge.room_kind, "steam")
            self.rpc("lobby.close")
            with patch.dict(os.environ, {"ELDENNR_LAN_MODE":"stale"}):
                bridge.play()
                bridge.deck.play.assert_called_with("V24", friends=True)

    def test_esr_and_preview_settings(self):
        cfg = dict(roomName="测试房", roomPassword="synthetic", playerName="Deck",
                   relayServers=["tcp://127.0.0.1:23001"], disableIpv6=False, enableUdpBroadcastRelay=True)
        saved = self.rpc("lan.save", cfg)["status"]
        self.assertEqual(self.rpc("lan.status"), saved)
        self.assertFalse(saved["isRunning"])
        self.assertIn("issues", self.rpc("lan.components.check"))
        code = self.rpc("lan.room.copy")["roomCode"]
        self.assertTrue(code.startswith("ESR://"))
        obj = json.loads(base64.b64decode(code[6:]))
        self.assertEqual((obj["v"], obj["6"], obj["w"]), (2, True, True))
        imported = self.rpc("lan.room.import", {"roomCode":" "+code+"\n", "playerName":"Deck"})
        self.assertEqual(imported["status"]["settings"], saved["settings"])

        def encode(obj):
            return "ESR://"+base64.b64encode(json.dumps(obj).encode()).decode()

        legacy = encode(dict(network_name="legacy", network_secret="fixture", peers=cfg["relayServers"]))
        self.assertEqual(lan_compat.decode_room(legacy)["roomName"], "legacy")
        for code in ("", "ESR://!", "ESR://"+"a"*16384, "steam://join", encode([]),
                     encode({"n":"bad"}), encode(dict(n="bad", s="fixture", d="yes"))):
            self.rpc("lan.room.import", {"roomCode":code}, error="INVALID_ARGUMENT")
        self.assertEqual(self.rpc("lan.relays.probe"), [])
        self.assertEqual(self.rpc("lan.relays.load"), {})
        self.assertIn("defaults", self.rpc("lan.relays.catalog"))

    def compat_files(self):
        root = self.root/"compat"
        for name in (*lan_compat.TOOLS, *lan_compat.CHECK_FILES, *lan_compat.ESL):
            f = root/name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"test only")
            f.chmod(0o700)
        return root

    def test_lan_environment_and_discovery(self):
        root = self.compat_files()
        settings = root/"ESL/steam_settings"
        peers = ["10.77.61.2/24", {"virtualIp":"10.77.61.2"}, "10.77.61.1", "127.0.0.1",
                 "239.1.2.3", "invalid", "0.0.0.0", "10.77.61.3\nx"]
        lan_compat.sync_broadcasts(root, peers, "10.77.61.1/24")
        broadcasts = settings/"custom_broadcasts.txt"
        self.assertEqual(broadcasts.read_bytes(), b"10.77.61.2\n")
        original = {"ELDENNR_LAN_STALE":"bad", "PATH":"keep"}
        env = lan_compat.launch_environment(root, original, "76561198000000001")
        self.assertEqual(env["WINEDLLOVERRIDES"], "steam_api64=n;steamclient64=n;lsteamclient=d")
        self.assertEqual(env["ELDENNR_LAN_MODE"], "esl")
        self.assertTrue((root/"runs"/env["ELDENNR_LAN_RUN_ID"]).is_dir())
        self.assertTrue(env["ELDENNR_LAN_RUN_ROOT"].endswith(env["ELDENNR_LAN_RUN_ID"]))
        self.assertEqual(len(env["ELDENNR_LAN_TOKEN"]), 64)
        (root/"ESL/lsteamclient.dll").touch()
        other = lan_compat.launch_environment(root, original, "76561198000000001", shim=True)
        self.assertTrue(other["WINEDLLOVERRIDES"].endswith("lsteamclient=n"))
        self.assertNotEqual(env["ELDENNR_LAN_TOKEN"], other["ELDENNR_LAN_TOKEN"])
        self.assertTrue(env["ELDENNR_LAN_BACKEND_DLL"].endswith(r"\ESL\steamclient64.dll"))
        self.assertNotIn("ELDENNR_LAN_STALE", env)
        self.assertEqual(lan_compat.steam_environment(original), {"PATH":"keep"})
        self.assertIn("listen_port=47584", (settings/"configs.main.ini").read_text())
        self.assertEqual(broadcasts.read_bytes(), b"10.77.61.2\n")
        lan_compat.sync_broadcasts(root, [])
        self.assertEqual(broadcasts.read_bytes(), b"")
        game = self.root/"Game"
        game.mkdir()
        (game/"steam_api64.dll").write_bytes(b"original")
        cmd = lan_compat.overlay_command(game, root, ["me3"])
        self.assertIn(root/"ESL/steam_api64.dll", cmd)
        self.assertEqual(cmd[-1], "me3")
        self.assertEqual((game/"steam_api64.dll").read_bytes(), b"original")
        self.assertEqual(len(list(game.iterdir())), 1)
        self.assertIn("Steam_TerminateGameConnection", (Path(__file__).parent/"compat/lsteamclient_shim.c").read_text())

    def test_lan_deck_commands(self):
        bridge = self.deck_bridge()
        bridge.compat = self.root/"compat"
        issues = self.rpc("lan.components.check")["issues"]
        self.assertIn("easytier-core", [x["path"] for x in issues])
        with patch.object(bridge, "native") as native:
            self.rpc("lan.start", error="COMMAND_FAILED")
            self.rpc("lobby.host", {"kind":"lan"}, error="COMMAND_FAILED")
            native.assert_not_called()
            self.compat_files()
            native.return_value = {"status":{"isRunning":True}}
            for cmd in ("lan.save", "lan.start", "lan.route", "lan.stop", "lan.room.import",
                        "lan.relays.catalog", "lan.relays.load", "lan.relays.probe", "lan.status"):
                payload = {"relayServers":[]} if cmd=="lan.relays.probe" else {}
                self.rpc(cmd, payload)
                native.assert_called_with(cmd, payload)
            self.rpc("lobby.host", {"kind":"lan"})
            self.assertEqual(bridge.room_kind, "lan")
            native.return_value = {"lan": True, "steamId":"76561198000000001"}
            with patch.object(lan_compat, "play") as start:
                bridge.play()
                start.assert_called_once_with(bridge.deck, "V24", bridge.compat, native.return_value["steamId"])
            bridge.deck.play.assert_not_called()

    def test_private_lan_launch(self):
        root = self.compat_files()
        game = self.root/"common/ELDEN RING NIGHTREIGN/Game"
        game.mkdir(parents=True)
        launcher = self.root/"launcher_fixture.py"
        launcher.write_text("""import subprocess
def play(choice, *, friends):
    assert not friends
    return subprocess.Popen(["me3", choice], cwd="fixture", env={"PATH":"fixture"})
""")
        deck = Mock(__file__=str(launcher), STEAM=self.root)
        original = dict(os.environ)
        with patch.object(lan_compat.subprocess, "Popen") as spawn:
            self.assertIs(lan_compat.play(deck, "V24", root, "76561198000000001"), spawn.return_value)
        self.assertEqual(dict(os.environ), original)
        args = spawn.call_args.args[0]
        self.assertEqual(args[0], "/usr/bin/bwrap")
        self.assertEqual(args[-3:], ["--", "me3", "V24"])
        self.assertIn(root/"ESL/steamclient64.dll", args)
        self.assertIn(root/"ESL/steam_settings", args)
        self.assertEqual(spawn.call_args.kwargs["env"]["ELDENNR_LAN_MODE"], "esl")
        self.assertEqual(list(game.iterdir()), [])

    def test_lan_preferences_and_identity(self):
        bridge = self.deck_bridge()
        bridge.compat = self.root/"compat"
        settings = dict(playerName="Deck", roomName="Room", roomPassword=uuid.uuid4().hex,
                        relayServers=["udp://127.0.0.1:23001"], manualRelays=True, latencyFirst=False)
        with patch.object(bridge, "native", return_value={"status":{"settings":settings}}):
            self.rpc("lan.save", settings)
        saved = json.loads((bridge.compat/"lan-options.json").read_text("utf8"))
        self.assertNotIn("roomPassword", saved)
        self.assertNotIn("roomName", saved)
        self.assertFalse(saved["latencyFirst"])
        self.assertEqual(saved["pickedRelayServers"], settings["relayServers"])
        settings["relayServers"] = ["tcp://127.0.0.1:23001/?ticket=fixture"]
        self.assertNotIn("relayServers", lan_compat.preferences(settings))
        (self.root/"config").mkdir()
        (self.root/"config/loginusers.vdf").write_text(
            '"users" { "76561198000000002" { "MostRecent" "0" } "76561198000000001" { "MostRecent" "1" } }')
        self.assertEqual(lan_compat.steam_id(self.root), "76561198000000001")

    def test_native_worker_stop_and_exit(self):
        root = self.compat_files()
        net = self.root/"Data/Network"
        net.mkdir(parents=True)
        token = uuid.uuid4().hex
        (net/f"runtime-{token}.toml").write_text('rpc_portal = "127.0.0.1:0"\ndhcp = true\n')
        lan_compat.sync_broadcasts(root, ["10.77.61.2"])
        env = dict(HAJIMI_SESSION=str(self.root), HAJIMI_COMPAT=str(root))
        core = Mock()
        core.poll.return_value = None
        core.__enter__ = Mock(return_value=core)
        core.__exit__ = Mock(return_value=False)

        def stop(_):
            self.assertTrue((net/f"ready-{token}.json").exists())
            self.assertIn("127.0.0.1:31415", (net/f"linux-{token}.toml").read_text())
            if spawn.call_count == 1:
                (net/f"runtime-{token}.toml").write_text('rpc_portal = "127.0.0.1:0"\ndisable_p2p = true\n')
                (net/f"restart-{token}.signal").touch()
                return
            self.assertIn("disable_p2p = true", (net/f"linux-{token}.toml").read_text())
            (net/f"stop-{token}.signal").touch()

        with (patch.dict(os.environ, env), patch.object(sys, "platform", "linux"),
              patch.object(lan_compat.signal, "signal"), patch.object(os, "umask"),
              patch.object(lan_compat.time, "sleep", side_effect=stop),
              patch.object(lan_compat.subprocess, "Popen", return_value=core) as spawn):
            self.assertEqual(lan_compat.run_worker(token, 31415), 0)
            self.assertEqual(spawn.call_args.args[0][0], root/"easytier-core")
            self.assertEqual(core.terminate.call_count, 2)
        self.assertFalse((net/f"linux-{token}.toml").exists())
        self.assertEqual((root/"ESL/steam_settings/custom_broadcasts.txt").read_bytes(), b"")

    @unittest.skipUnless(shutil.which("dotnet"), "需要 .NET SDK")
    def test_original_lobby_offline(self):
        """Build the worker in a temporary tree with an in-memory LobbyClient transport."""
        folder = Path(__file__).resolve().parent
        if not (folder/"app/NightreignModLauncher.Infrastructure.dll").is_file():
            self.skipTest("先编译 DeckWeb")
        lab = self.root/"offline"
        lab.mkdir()
        (lab/"Data").mkdir()
        shutil.copyfile(folder.parent/"Vault.cs", self.root/"Vault.cs")
        shutil.copyfile(folder/"DeckWeb.csproj", lab/"DeckWeb.csproj")
        source = (folder/"DeckWeb.cs.in").read_text("utf8")
        marker = "steam:platform.ResolveSteamInstallation,identity:ids"
        self.assertEqual(source.count(marker), 1)
        source = source.replace(marker, marker + ',client:new LobbyClient(()=>"",'
                                'new Uri("https://offline.invalid/"),new Offline())')
        source = source.replace('!OperatingSystem.IsLinux() || home?.StartsWith("/run/user/") != true',
                                'home != Environment.CurrentDirectory || command is not ("--worker" or "--skins")')
        source = source.replace('if (preview) http.BlockUntilReset();', 'http.BlockUntilReset();')
        # Keep the original controller/file protocol. Substitute only the Linux executables.
        root = self.compat_files()
        for name in (*lan_compat.CHECK_FILES, "Network/EasyTier/easytier-cli.exe",
                     "Network/EasyTier/easytier-core.exe", "EldenNRLanHost.exe", *lan_compat.ESL):
            path = lab/name.replace("ESL/", "Compatibility/ESL/")
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        discovery = lab/"Compatibility/ESL/steam_settings/custom_broadcasts.txt"
        discovery.touch()
        (discovery.parent/"configs.user.ini").write_text("[user::general]\naccount_name=Demo\naccount_steamid=76561198000000001\n")
        (lab/"cli.py").write_text('''import sys,json
node = {"ipv4_addr":"10.77.61.1/24"}
peers = [{"ipv4":"10.77.61.2","hostname":"Demo","cost":"p2p"}]
print(json.dumps(node if "node" in sys.argv else peers))
''', "utf8")
        (lab/"worker.py").write_text(f'''import sys
sys.path.insert(0, {str(folder)!r})
import lan_compat
lan_compat.sys.platform = "linux"
spawn = lan_compat.subprocess.Popen
def fake_core(cmd, **kwargs):
    return spawn([sys.executable, "-c", "import time; time.sleep(20)"], **kwargs)
lan_compat.subprocess.Popen = fake_core
sys.exit(lan_compat.run_worker(sys.argv[2], int(sys.argv[3])))
''', "utf8")
        for exe in ('"/usr/bin/python3"', 'Path.Combine(compat,"easytier-cli")'):
            source = source.replace('new ProcessStartInfo('+exe+')',
                                    'new ProcessStartInfo(Environment.GetEnvironmentVariable("TEST_PYTHON"))')
        source = source.replace('foreach (var arg in args) info.ArgumentList.Add(arg);',
                                'info.ArgumentList.Add("cli.py"); foreach (var arg in args) info.ArgumentList.Add(arg);')
        source = source.replace("var data = await execute(command", """
                if (payload.ContainsKey("wait")) {
                    for(int i=0;i<40 && new FileInfo("Compatibility/ESL/steam_settings/custom_broadcasts.txt").Length==0;i++)
                        await Task.Delay(150);
                    File.Copy("Compatibility/ESL/steam_settings/custom_broadcasts.txt","discovery.txt");
                }
                var data = await execute(command""")
        source = source.replace("var code = ex is", "Console.Error.WriteLine(ex.StackTrace); var code = ex is")
        source = source.replace("catch (Exception) when (!ct.IsCancellationRequested) {",
                                "catch (Exception ex) when (!ct.IsCancellationRequested) {Console.Error.WriteLine(ex.StackTrace);")
        source += r'''
sealed class Offline : HttpMessageHandler {
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct) {
        if(request.RequestUri.Host!="offline.invalid") throw new InvalidOperationException();
        var path=request.RequestUri.AbsolutePath;
        Console.Error.WriteLine(request.Method+" "+path);
        var body = path switch {
            "/rooms/demoRoom0001/join" => """{"kind":"steam","hostName":"Deck"}""",
            "/rooms" when request.Method==HttpMethod.Post => """{"room":{"id":"demoRoom0001"}}""",
            "/rooms" => """{"rooms":[{"id":"demoRoom0001","kind":"steam","name":"Fixture","host":{"name":"Deck"}}]}""",
            _ when path.StartsWith("/chat/") => """{"messages":[],"last":5}""",
            _ => "{}"
        };
        return Task.FromResult(new HttpResponseMessage(System.Net.HttpStatusCode.OK) {
            Content=new StringContent(body,System.Text.Encoding.UTF8,"application/json")
        });
    }
}
'''
        (lab/"DeckWeb.cs.in").write_text(source, "utf8")
        result = subprocess.run(["dotnet", "build", "-c", "Release", "--nologo",
                                 "-p:Launcher="+str(folder/"app")], cwd=lab, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout.decode("utf8", "replace"))
        settings = dict(playerName="Deck", roomName="fixture", roomPassword="synthetic",
                        relayServers=["tcp://127.0.0.1:23001"])
        requests = [
            ("lan.status", {}), ("lan.save", settings), ("lan.room.copy", {}),
            ("lan.room.import", {"roomCode":lan_compat.encode_room(settings), "playerName":"Deck"}),
            ("special.status", {}), ("lan.relays.catalog", {}), ("lan.relays.load", {}),
            ("lobby.host", dict(name="Fixture", kind="steam", mode="normal", capacity=3, listed=True,
                                playerName="Deck", password="", note="", wish={})),
            ("lobby.room", {"id":"demoRoom0001"}), ("lobby.chat", {"after":0}),
            ("lobby.chat.send", {"text":"fixture", "after":0}),
            ("lobby.kick", {"id":"abcdefghijklmnop", "name":"Demo"}), ("lobby.close", {}),
            ("lobby.join", {"roomId":"demoRoom0001", "playerName":"Deck"}),
            ("lobby.join.status", {}), ("lobby.close", {}),
            ("deck.launchMode", {}),
            ("special.enter", dict(steamId="76561198000000001", playerName="Deck", acknowledged=True,
                                   lanSettings=settings)), ("deck.launchMode", {}),
            ("lan.status", {"wait": True}), ("lan.route", {"relayOnly":True}),
            ("lan.stop", {}), ("special.exit", {}), ("deck.warmup", {}),
        ]
        lines = [dict(key="")] + [dict(id=i, command=c, payload=p) for i,(c,p) in enumerate(requests)]
        result = subprocess.run(["dotnet", "app/DeckWeb.dll", "--worker"], cwd=lab,
                                env=dict(os.environ, HAJIMI_SESSION=str(lab), HAJIMI_STEAM=str(lab),
                                         HAJIMI_LAN_SCRIPT=str(lab/"worker.py"), HAJIMI_COMPAT=str(root),
                                         HAJIMI_LAN_OPTIONS=json.dumps({"playerName":"Preference"}),
                                         TEST_PYTHON=sys.executable,
                                         HAJIMI_STEAM_ID="76561198000000001"),
                                input="".join(json.dumps(x)+"\n" for x in lines).encode(),
                                capture_output=True, timeout=35)
        self.assertEqual(result.returncode, 0)
        replies = [json.loads(line) for line in result.stdout.decode("utf-8-sig").splitlines()]
        routes = result.stderr.decode("utf8", "replace")
        self.assertEqual(len(replies), len(requests))
        failures = [requests[r["id"]][0] for r in replies if not r["ok"]]
        self.assertEqual(failures, [], routes)
        data = {cmd:r["data"] for (cmd,_),r in zip(requests, replies)}
        self.assertGreater(data["deck.warmup"]["pid"], 0)
        self.assertEqual(replies[0]["data"]["settings"]["playerName"], "Preference", routes)
        self.assertEqual(data["lan.status"]["settings"]["roomName"], "fixture")
        self.assertFalse(replies[requests.index(("deck.launchMode", {}))]["data"]["lan"])
        self.assertTrue(data["deck.launchMode"]["lan"])
        self.assertTrue(data["lan.status"]["isRunning"])
        self.assertEqual(data["lan.status"]["virtualIp"], "10.77.61.1")
        self.assertTrue(data["lan.status"]["peers"])
        self.assertEqual((lab/"discovery.txt").read_text("utf-8-sig").strip(), "10.77.61.2")
        self.assertFalse(data["lan.stop"]["status"]["isRunning"])
        self.assertEqual(lan_compat.decode_room(data["lan.room.copy"]["roomCode"])["roomName"], "fixture")
        self.assertEqual(data["lobby.room"]["id"], "demoRoom0001")
        self.assertEqual(data["lobby.join"], data["lobby.join.status"])
        self.assertTrue(data["lobby.join"]["done"] and data["lobby.join"]["launch"])
        for route in ("POST /rooms", "GET /chat/", "POST /chat/", "POST /rooms/demoRoom0001/kick",
                      "PUT /rooms/demoRoom0001/members", "DELETE /rooms/demoRoom0001/members"):
            self.assertIn(route, routes)

        # Exercise the --skins branch of this same offline build, without the
        # Windows preview inventory path. Both worker modes must exit on EOF.
        commands = ["deck.warmup", "skins.list", "skins.user.list", "skins.library",
                    "skins.art", "skins.shop", "skins.credits", "deck.warmup"]
        lines = [dict(key="")] + [dict(id=i, command=c, payload={"model":7802} if c == "skins.art" else {})
                                  for i, c in enumerate(commands)]
        result = subprocess.run(["dotnet", "app/DeckWeb.dll", "--skins"], cwd=lab,
                                env=dict(os.environ, HAJIMI_SESSION=str(lab)),
                                input="".join(json.dumps(x)+"\n" for x in lines).encode(),
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0)
        replies = [json.loads(line) for line in result.stdout.decode("utf-8-sig").splitlines()]
        self.assertEqual([r["id"] for r in replies], list(range(len(commands))))
        self.assertEqual([commands[r["id"]] for r in replies if not r["ok"]], [],
                         result.stderr.decode("utf8", "replace"))
        self.assertEqual(replies[0]["data"]["pid"], replies[-1]["data"]["pid"])
        self.assertIn("packs", replies[1]["data"])
        self.assertIn("skins", replies[2]["data"])

    def test_index(self):
        status, headers, raw = self.request("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "text/html")
        html = raw.decode()
        self.assertIn('<head><script src="/__deck__/deck-bridge.js"></script>', html)
        self.assertIn("connect-src https://api.example 'self' http://127.0.0.1:*", html)
        self.assertIn("default-src 'self'", html)
        self.assertIn("object-src 'none'", html)
        self.assertIn('</main><link rel="stylesheet" href="/__deck__/deck-override.css">'
                      '<script src="/__deck__/deck-keyboard.js"></script>'
                      '<script src="/__deck__/deck-gamepad.js"></script></body>', html)

    def test_assets(self):
        for ext, mime in server.MIME.items():
            with self.subTest(ext=ext):
                (self.assets/("test"+ext)).write_bytes(b"hello")
                status, h, raw = self.request("/assets/test"+ext+"?cache=1")
                self.assertEqual((status, h.get_content_type(), raw), (200, mime, b"hello"))
        self.assertEqual(self.request("/__deck__/deck-bridge.js")[2], b"/* fixture */")
        self.assertEqual(self.request("/assets/missing.js")[0], 404)

    def test_media_and_range(self):
        for key, directory in [("skinshow", "Skins/.show"), ("theme", "Themes")]:
            media = self.root/"Data"/directory
            media.mkdir(parents=True)
            (media/"a.mp4").write_bytes(b"012345")
            path = "/__"+key+"__/a.mp4"
            self.assertEqual(local_urls([dict(url=f"https://{key}.nightreign.local/a.mp4")]), [dict(url=path)])
            status, h, data = self.request(path, Range="bytes=2-4")
            self.assertEqual((status, data, h["Content-Range"]), (206, b"234", "bytes 2-4/6"))
            self.assertEqual(self.request(path, Range="bytes=-2")[2], b"45")
            self.assertEqual(self.request(path, Range="bytes=6-")[0], 416)
            (media/"private.enc").touch()
            self.assertEqual(self.request("/__"+key+"__/private.enc")[0], 403)

    def test_traversal(self):
        for root in ("__deck__", "assets", "__theme__", "__skinshow__"):
            for suffix in ("../index.html", "%2e%2e%2fsecret", "%2E%2E%5cfoo", "C%3A/test", "/abs", "a%00"):
                with self.subTest(root=root, suffix=suffix):
                    self.assertEqual(self.request(f"/{root}/{suffix}")[0], 403)

    def test_loopback_and_invalid_rpc(self):
        with self.assertRaises(ValueError):
            server.Server(self.root/"WebRoot", host="0.0.0.0", preview=True)
        self.assertEqual(self.request("/", Host="foreign.example")[0], 403)
        self.assertEqual(self.request("/__deck__/rpc", "{}", Origin="https://foreign.example")[0], 403)
        for body in ("[]", "{", '{"id":1,"command":"launch.start","payload":[]}'):
            self.assertEqual(json.loads(self.request("/__deck__/rpc", body)[2])["error"]["code"], "BAD_REQUEST")
        self.rpc("windows.only", error="NOT_SUPPORTED_ON_DECK")
        self.rpc("records.read", {"file": "../test.json"}, error="INVALID_ARGUMENT")
        self.rpc("app.openExternal", {"url": "file:///C:/test"}, error="INVALID_ARGUMENT")

    def test_health_initialize_and_profiles(self):
        health = json.loads(self.request("/__deck__/health")[2])
        self.assertTrue(health["ok"])
        self.assertEqual(health["mode"], "windows-preview")
        snap = self.rpc("app.initialize")
        self.assertEqual(set(snap), {"profiles", "runtime", "gamePath", "mods", "logs", "dataRoot",
                                     "appVersion", "notices"})
        self.assertTrue(snap["runtime"]["canLaunch"])
        self.assertIsInstance(snap["mods"]["mods"], list)
        self.assertIsInstance(snap["profiles"]["activeProfile"]["nativePlugins"], list)
        self.assertEqual([profile["id"] for profile in snap["profiles"]["profiles"]], ["V24"])
        self.assertEqual(snap["profiles"]["activeProfile"]["id"], "V24")
        self.assertEqual(self.rpc("profiles.switch", {"profileId":"V24"})["activeProfile"]["id"], "V24")
        for profile_id in ("V15", "V22"):
            self.rpc("profiles.switch", {"profileId": profile_id}, error="INVALID_ARGUMENT")
        self.assertIn("V24", self.rpc("launch.preview")["commandPreview"])

    def test_core_pages(self):
        for command, fields in {
            "skins.list": "packs licenses gameRunning", "skins.art": "model art motion",
            "skins.library": "packs missing licenses account hdSize hdOffered importing gameRunning",
            "skins.shop": "makers", "skins.motion": "model src",
            "skins.user.list": "skins slots", "skins.launchCheck": "status packs",
            "records.list": "runs", "saves.status": "sources extension", "saves.characters": "characters",
            "saves.cloud.status": "signedIn local cloud same", "account.status": "signedIn records devices",
            "account.friends": "friends incoming outgoing blocked", "account.inbox": "requests invites dms",
            "account.dms": "messages", "account.messages": "messages unread", "lobby.list": "rooms matching",
            "lobby.me": "card playerName", "lobby.tags": "tags", "lobby.emotes": "emotes",
            "lobby.hall": "messages", "lan.status": "settings peers", "updates.overview": "installedRelease blockers",
            "updates.feed.check": "state latest", "settings.read": "language autoSync", "logs.list": "logs",
            "storage.status": "modBytes", "themes.list": "themes baseUrl", "window.zoom": "factor min max",
            "launch.preflight": "canLaunch", "launch.status": "phase busy", "mods.list": "mods",
            "lan.alwaysLanLaunch": "on", "diagnostics.perfTelemetry": "on", "integrity.quick": "count",
            "surveys.context": "lastPlay", "lobby.feedbackPass": "pass expiresAt",
        }.items():
            with self.subTest(command=command):
                self.assertTrue(set(fields.split()) <= self.rpc(command).keys())
        self.assertFalse(self.rpc("maintenance.status")["launch"]["busy"])

    def test_sponsor_preview_read_only(self):
        bridge = self.server.bridge
        with patch.object(bridge, "native", side_effect=AssertionError) as native:
            self.assertFalse(self.rpc("sponsor.claims")["signedIn"])
            self.assertFalse(self.rpc("sponsor.picks")["signedIn"])
            self.rpc("account.login", dict(username="preview", password="sample"))
            claims = self.rpc("sponsor.claims")
            picks = self.rpc("sponsor.picks")
            self.assertEqual(claims, dict(online=False, message=claims["message"], signedIn=True,
                claims=[], offers=[], playerName="preview", sponsor=None, picks=True))
            self.assertEqual(picks, dict(online=False, message=picks["message"], signedIn=True,
                supported=True, total=0, used=0, skins=[], next=None, gifts=False))
            for snapshot in (claims, picks):
                self.assertIn("只读", snapshot["message"])
            claim = dict(method="demo", order="fixture", skins=[], name="preview", listed=True, note="")
            self.assertEqual(self.rpc("sponsor.claim.submit", claim), claims)
            self.assertEqual(self.rpc("sponsor.claim.withdraw", {"id":"example"}), claims)
            self.assertEqual(self.rpc("sponsor.picks", {"for":"friend"}), picks)
            self.assertEqual(self.rpc("sponsor.pick", dict(skin="demo", models=["1"], to="friend")), picks)
            self.assertEqual(self.rpc("sponsor.claims"), claims)
            self.assertEqual(self.rpc("sponsor.picks"), picks)
            native.assert_not_called()

    def test_deck_sponsor_rpc(self):
        bridge = self.deck_bridge()
        claims = dict(online=True, signedIn=True, claims=[dict(id="c1", state="pending")],
                      offers=[], playerName="demo", message="", sponsor=None, picks=True)
        picks = dict(online=True, signedIn=True, supported=True, total=2, used=1, next=None,
                     gifts=True, message="", skins=[dict(id="outfit", looks=[], state="owned")])
        with patch.object(bridge, "native") as native:
            for command, payload, snapshot in (
                ("sponsor.claims", {}, claims),
                ("sponsor.claim.submit", dict(method="demo", order="fixture", skins=[],
                                              name="demo", listed=False, note=""), claims),
                ("sponsor.claim.withdraw", {"id":"c1"}, dict(claims, claims=[])),
                ("sponsor.picks", {}, picks),
                ("sponsor.picks", {"for":"friend"}, picks),
                ("sponsor.pick", dict(skin="outfit"), picks),
                ("sponsor.pick", dict(skin="outfit", models=["1"], to="friend"), picks),
            ):
                with self.subTest(command=command, payload=payload):
                    native.reset_mock()
                    native.return_value = snapshot
                    self.assertEqual(self.rpc(command, payload), snapshot)
                    native.assert_called_once_with(command, payload)
            native.reset_mock()
            self.rpc("sponsor.unknown", error="NOT_SUPPORTED_ON_DECK")
            native.assert_not_called()

    def deck_bridge(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.extra = self.root/"WebRoot/index.html"
        bridge.deck = Mock(VAULT=self.root/"fixture.enc", RECORDS=self.root/"Records", STEAM=self.root)
        bridge.skins = Mock()
        bridge.skins.active.return_value = None
        bridge.deck.VAULT.write_bytes(b"fixture")
        bridge.update = Mock()
        bridge.update.release.return_value = bridge.extra
        self.addCleanup(bridge.worker.stop)
        self.addCleanup(bridge.skin_worker.stop)
        return bridge

    def test_sponsor_uses_deck_session(self):
        # Exercise real pipe buffering, process death and replay with an offline child.
        bridge = self.deck_bridge()
        session = Mock()
        session.get.return_value = "fixture"
        popen = subprocess.Popen
        homes = []
        def directory(**kwargs):
            home = self.root/("worker-"+str(len(homes)))
            homes.append(home)
            temp = Mock()
            temp.name = str(home)
            return temp

        script = """
import json, sys
assert json.loads(input()) == {"key":"fixture"}
for line in sys.stdin:
    rpc = json.loads(line)
    if rpc["payload"].get("drop") or (rpc["command"]=="lobby.list" and sys.argv[1]=="1"):
        sys.exit(1)
    print(json.dumps(dict(id=rpc["id"], ok=True, data=dict(claims=[], request=rpc["payload"]))), flush=True)
"""
        def launch(args, **kwargs):
            self.assertEqual(args[-1], "--worker")
            self.assertNotIn("fixture", kwargs["env"].values())
            kwargs.pop("env")
            return popen([sys.executable, "-u", "-c", script, str(len(homes))], **kwargs)

        with (patch("webui.bridge.runtime_root", return_value=self.root),
              patch("webui.bridge.tempfile.TemporaryDirectory", side_effect=directory),
              patch.object(Path, "symlink_to"),
              patch.dict("sys.modules", session_key=session),
              patch("webui.bridge.subprocess.Popen", side_effect=launch) as spawn):
            data = {"id":"c1"}
            self.assertEqual(self.rpc("sponsor.claim.withdraw", data), dict(claims=[], request=data))
            self.assertEqual(self.rpc("sponsor.claims")["claims"], [])
            self.assertEqual(self.rpc("account.status")["request"], {})
            self.assertEqual((homes[0]/"account.enc").read_bytes(), b"fixture")
            session.get.assert_called_once()
            self.assertEqual(spawn.call_count, 1)
            self.assertEqual(self.rpc("lobby.list")["rooms"], [])
            self.assertEqual(spawn.call_count, 2)
            self.rpc("sponsor.claim.submit", {"drop": True}, error="COMMAND_FAILED")
            self.assertEqual(spawn.call_count, 2)  # Ambiguous writes are never replayed.
            self.rpc("sponsor.claims")
            self.assertEqual(spawn.call_count, 3)
            bridge.deck.VAULT.write_bytes(b"new fixture")
            self.rpc("sponsor.claims")
            self.assertEqual(spawn.call_count, 4)
            self.assertEqual(session.get.call_count, 4)

    def test_ttl_and_mutations(self):
        bridge = self.deck_bridge()
        commands = ["account.status", "lobby.list", "lobby.me", "sponsor.claims"]
        with (patch.object(bridge, "native", return_value={"fixture":True}) as native,
              patch("webui.bridge.time.monotonic", return_value=10) as clock):
            for command in commands:
                first = bridge.handle_command(command, {})
                first.clear()
                self.assertTrue(bridge.handle_command(command, {})["fixture"])
            self.assertEqual(native.call_count, 4)
            self.assertTrue(bridge.handle_command("lobby.list", {"cached":True})["list"]["fixture"])
            clock.return_value = 21
            self.assertIsNone(bridge.handle_command("lobby.list", {"cached":True})["list"])
            for command in commands:
                bridge.handle_command(command, {})
            self.assertEqual(native.call_count, 8)
            for write, payload in [
                ("account.dms.send", {}), ("account.messages.read", {}), ("sponsor.claim.submit", {}),
                ("account.login", {"username":"demo", "password":"test"}), ("settings.write", {"friends":True}),
                ("lobby.tags", {"tags":[]}), ("account.dms", {"read": True}),
            ]:
                bridge.handle_command(write, payload)
                native.reset_mock()
                for command in commands:
                    bridge.handle_command(command, {})
                self.assertEqual(native.call_count, 4, write)
            native.return_value = {"signedIn":False}
            bridge.auto = Mock()
            bridge.handle_command("account.logout", {})
            self.assertFalse(bridge.cache)

    def test_coalesce_queries_without_blocking_cache_hits(self):
        bridge = self.deck_bridge()
        started, release = threading.Event(), threading.Event()
        def native(command, payload):
            if command == "lobby.list":
                started.set()
                release.wait(3)
            return {}
        with (patch.object(bridge, "native", side_effect=native) as service,
              ThreadPoolExecutor(max_workers=6) as pool):
            bridge.handle_command("account.status", {})
            jobs = [pool.submit(bridge.handle_command, "lobby.list", {}) for _ in range(4)]
            try:
                self.assertTrue(started.wait(1))
                self.assertEqual(pool.submit(bridge.handle_command, "account.status", {}).result(1), {})
                self.assertIn("language", pool.submit(bridge.handle_command, "settings.read", {}).result(1))
            finally:
                release.set()
            self.assertTrue(all(job.result(1)["rooms"] == [] for job in jobs))
            self.assertEqual(service.call_count, 2)

    def test_sixteen_concurrent_readers_share_one_cached_query(self):
        bridge = self.deck_bridge()
        entered = threading.Event()
        release = threading.Event()

        def native(command, payload):
            entered.set()
            release.wait(2)
            return {"rooms": [], "fixture": command}

        with patch.object(bridge, "native", side_effect=native) as service:
            with ThreadPoolExecutor(max_workers=16) as pool:
                jobs = [pool.submit(bridge.handle_command, "lobby.list", {}) for _ in range(16)]
                self.assertTrue(entered.wait(1))
                release.set()
                results = [job.result(2) for job in jobs]
            self.assertEqual(service.call_count, 1)
            self.assertEqual(len(results), 16)
            self.assertTrue(all(item["fixture"] == "lobby.list" for item in results))

    def test_proxy_rejects_scheme_private_host_domain_and_port_boundaries(self):
        targets = (
            "http://hajiminr.fun/path",
            "https://127.0.0.1/path",
            "https://localhost/path",
            "https://10.0.0.1/path",
            "https://192.168.1.1/path",
            "https://evil.example/path",
            "https://hajiminr.fun:80/path",
            "https://hajiminr.fun:1234/path",
            "https://hajiminr.fun:not-a-port/path",
        )
        for target in targets:
            status, _, _ = self.request("/__deck__/proxy?url=" + quote(target, safe=""))
            self.assertEqual(status, 403, target)

    def test_proxy_rejects_userinfo_and_bad_content_length_without_following_redirect(self):
        self.assertIsNone(server.allowed_proxy_url("https://user@hajiminr.fun/path"))
        with patch.object(server.PROXY_OPENER, "open",
                          side_effect=server.UrlHTTPError(
                              "https://hajiminr.fun/path", 302, "redirect",
                              {"Location": "https://evil.example/"}, io.BytesIO(b""))) as opener:
            status, _, _ = self.request("/__deck__/proxy?url=" +
                                        quote("https://hajiminr.fun/path", safe=""))
            self.assertEqual(status, 302)
            opener.assert_called_once()
        status, _, _ = self.request("/__deck__/proxy?url=" +
                                    quote("https://hajiminr.fun/path", safe=""),
                                    body=b"{}", **{"Content-Length": "invalid"})
        self.assertEqual(status, 400)

    def test_lobby_me_online_offline_and_signed_out(self):
        bridge = self.deck_bridge()
        with patch.object(bridge, "native") as native:
            native.return_value = dict(playerName="demo", card={"name":"demo"}, share=True)
            self.assertEqual(self.rpc("lobby.me")["card"]["name"], "demo")
            bridge.invalidate()
            native.return_value = dict(signedIn=True, nickname="local")
            self.rpc("account.status")
            native.side_effect = server.CommandError("COMMAND_FAILED", "offline")
            me = self.rpc("lobby.me")
            self.assertEqual((me["playerName"], me["card"], me["share"]), ("local", None, False))
            bridge.deck.VAULT = self.root/"signed-out"
            native.reset_mock()
            self.assertEqual(self.rpc("lobby.me")["playerName"], "")
            native.assert_not_called()

    def test_installed_webroot(self):
        root = Path("D:/HajimiMod/Launcher/App/WebRoot")
        if not (root/"assets/app/launcher.js").is_file():
            self.skipTest("Original Windows WebRoot not installed")
        self.server.webroot = root
        self.server.bridge = server.Bridge(root, preview=True)
        self.assertIn(b"/__deck__/deck-bridge.js", self.request("/")[2])
        status, headers, script = self.request("/assets/app/launcher.js")
        self.assertEqual((status, headers.get_content_type()), (200, "application/javascript"))
        self.assertIn(b"app.initialize", script)
        snap = self.rpc("app.initialize")
        profile = snap["profiles"]["activeProfile"]
        self.assertIn(profile, snap["profiles"]["profiles"])
        self.assertIsInstance(profile["contentMods"], list)
        self.assertIsInstance(snap["appVersion"], str)

    def test_update_and_game_path_options(self):
        cfg = self.rpc("updates.configure", dict(autoUpdateGame=True, keepBackup=False))
        self.assertEqual(cfg, self.rpc("updates.settings"))
        self.assertFalse(cfg["keepBackup"])
        self.assertTrue(self.rpc("settings.read")["autoUpdate"])
        self.assertEqual(self.rpc("updates.launcher.auto"), self.rpc("updates.overview")["launcherAuto"])
        self.rpc("updates.configure", {"autoUpdateGame": "false"}, error="INVALID_ARGUMENT")
        self.rpc("settings.setGamePath", {"executablePath":"fixture/nightreign.exe"})
        self.assertEqual(self.rpc("app.initialize")["gamePath"]["gameDirectory"], "fixture")
        self.assertFalse(self.rpc("storage.openDirectory")["opened"])

    def test_deck_feed_polling_offline(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.deck = Mock(STEAM=self.root)
        bridge.update = Mock()
        bridge.update.version.side_effect = lambda v: tuple(map(int, v.split(".")))
        bridge.update.check.return_value = (b"", {"latest": bridge.release})
        self.assertEqual(self.rpc("updates.feed.check")["state"], "current")
        self.assertEqual(self.rpc("updates.feed.check", {"poll": True})["state"], "current")
        bridge.update.check.assert_called_once()
        bridge.update.check.return_value = (b"", {"latest": {"contentVersion": "2.10.0"}})
        self.assertEqual(self.rpc("updates.feed.check")["state"], "available")
        bridge.update.check.return_value = (b"", {"latest": {"contentVersion": "2.7.9"}})
        self.assertEqual(self.rpc("updates.feed.check")["state"], "current")
        bridge.update.check.side_effect = RuntimeError()
        self.assertEqual(self.rpc("updates.feed.check")["state"], "offline")
        self.rpc("updates.configure", dict(autoUpdateGame=True))
        bridge.update.configure.assert_called_once_with(True)

    def test_cancel_during_deck_sync(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.auto, bridge.deck = Mock(), Mock()
        entered, finish = threading.Event(), threading.Event()
        def prepare():
            entered.set()
            finish.wait(3)
            return "fixture", {}
        bridge.auto.before_play.side_effect = prepare
        errors = []
        def start():
            try:
                bridge.handle_command("launch.start", {})
            except server.CommandError as exc:
                errors.append(str(exc))
        thread = threading.Thread(target=start)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.assertTrue(self.rpc("launch.status")["canCancel"])
            self.assertTrue(self.rpc("launch.cancelPreparation")["cancelled"])
        finally:
            finish.set()
            thread.join(2)
        self.assertEqual(errors, ["已取消启动"])
        bridge.deck.play.assert_not_called()
        self.assertFalse(self.rpc("launch.status")["busy"])

    def test_deck_cloud_uses_checked_revision(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.deck = Mock(VAULT=self.root/"WebRoot/index.html")
        bridge.cloud = Mock()
        summary = dict(revision="rev1", verifiedSame=False, localCount=2, localTime="2026-01-01")
        bridge.cloud.operate.side_effect = [summary, "ok", dict(summary, revision="rev2", verifiedSame=True)]
        self.rpc("saves.cloud.restore", error="INVALID_ARGUMENT")
        self.assertFalse(self.rpc("saves.cloud.status")["same"])
        self.assertTrue(self.rpc("saves.cloud.upload")["same"])
        self.assertEqual([x.args for x in bridge.cloud.operate.call_args_list],
                         [("cloud-status",), ("cloud-upload","rev1"), ("cloud-status",)])

    def test_panel_models_are_never_installed_packs(self):
        bridge = self.deck_bridge()
        bridge.skins = Mock()
        bridge.skins.active.return_value = None
        panel = bridge.panel
        for folder in ("outfits", "icons", "art"):
            (panel/folder).mkdir(parents=True)
        catalog = []
        for model in range(7100, 7186):
            icon = panel/"icons"/f"{model+100}.png"
            icon.write_bytes(b"thumb")
            item = dict(schema="EldenNR.Outfit.v1", model=model, name=str(model),
                        panelIconId=model+100, character="hero")
            (panel/"outfits"/f"{model}.json").write_text(json.dumps(item))
            catalog.append((model, str(model), icon, "head"))
        bridge.skins.catalog.return_value = catalog
        (panel/"art/7100.webp").write_bytes(b"art")
        bridge.extra = self.root/"absent.dll"
        self.assertEqual(self.rpc("skins.list"), dict(packs=[], licenses=[], gameRunning=False))
        for command in ("skins.library", "skins.library.check"):
            state = self.rpc(command)
            self.assertEqual(state["packs"], [])
            self.assertEqual(state["missing"], [])
        self.assertEqual(self.rpc("skins.portable.list"), [])
        bridge.skins.catalog.assert_not_called()
        self.assertTrue(self.rpc("skins.art", {"model":7100})["art"].startswith("data:image/webp;"))
        self.assertTrue(self.rpc("skins.art", {"model":7101})["art"].startswith("data:image/png;"))
        self.rpc("skins.uninstall", {"packageId":"wardrobe-7100"}, error="NOT_SUPPORTED_ON_DECK")
        bridge.skins.change.assert_not_called()

    def test_deck_skin_library_keeps_account_and_shop_separate(self):
        bridge = self.deck_bridge()
        bridge.skins = Mock()
        bridge.skins.active.return_value = None
        url = "https://skinshow.nightreign.local/"
        missing = dict(packageId="owned", displayName="账号皮肤", version="2", status="ok",
                       outfits=[dict(model=7802, name="外观", owned=True)], icon=url+"icon.png",
                       sizeBytes=42, removed=True)
        raw = dict(packs=[], licenses=[], gameRunning=False)
        library = dict(raw, account=dict(signedIn=True, checking=False, checkedAt="", problem=""),
                       missing=[], hdSize=2048, hdOffered=True, importing=False)
        checked = dict(library, missing=[missing], account=dict(library["account"], checkedAt="checked"))
        ordinary = dict(model=8400, name="普通", version="2", bytes=30, installedVersion="1",
                        full=True, compatible=True, icon=url+"ordinary.png", expressions=False)
        look = dict(model="7803", name="礼服", icon=url+"look.png", owned=False)
        shop = dict(makers=[dict(name="作者", avatar=url+"maker.png",
                                 skins=[dict(id="x", looks=[look], owned=False, name="商店")])])
        with patch.object(bridge, "native", side_effect=[
                raw, library, checked, checked, [ordinary], shop,
                dict(model=7803, art=url+"art.webp", motion=dict(w=640,h=360)),
                dict(model=7803, src=url+"movie.mp4")]) as helper:
            self.assertEqual(self.rpc("skins.list"), raw)
            self.assertEqual(self.rpc("skins.library"), library)
            self.assertEqual(self.rpc("skins.library.check"), local_urls(checked))
            self.assertEqual(self.rpc("skins.library"), local_urls(checked))
            self.assertEqual(self.rpc("skins.portable.list"), local_urls([ordinary]))
            self.assertEqual(self.rpc("skins.shop"), local_urls(shop))
            art = self.rpc("skins.art", dict(model=7803))
            self.assertEqual(art, dict(model=7803, art="/__skinshow__/art.webp", motion=dict(w=640,h=360)))
            self.assertEqual(self.rpc("skins.motion", dict(model=7803))["src"], "/__skinshow__/movie.mp4")
            self.assertEqual([x.args[0] for x in helper.call_args_list], [
                "skins.list", "skins.library", "skins.library.check", "skins.library",
                "skins.portable.list", "skins.shop", "skins.art", "skins.motion"])

    def test_skin_cache_ttl_models_and_mutations(self):
        bridge = self.deck_bridge()
        commands = ("skins.list", "skins.library", "skins.user.list", "skins.portable.list",
                    "skins.shop", "skins.credits", "skins.netdisk", "skins.art", "skins.motion")
        def read(command, payload, slot=None):
            if command == "skins.user.list":
                return dict(slots=10, skins=[])
            return dict(model=payload.get("model"), command=command)
        def query_all():
            for command in commands:
                payload = dict(model=7802) if command in ("skins.art", "skins.motion") else {}
                result = bridge.handle_command(command, payload)
                if command == "skins.user.list":
                    self.assertEqual(result["skins"], [])
                else:
                    self.assertEqual(result["command"], command)
                result.clear()

        with (patch.object(bridge, "native", side_effect=read) as native,
              patch("webui.bridge.time.monotonic", return_value=10) as clock):
            query_all()
            query_all()
            self.assertEqual(native.call_count, len(commands))
            for name in ("skins.art", "skins.motion"):
                for model in (7803, 7802, 7803):
                    self.assertEqual(bridge.handle_command(name, dict(model=model))["model"], model)
            self.assertEqual(native.call_count, len(commands)+2)
            clock.return_value = 21
            native.reset_mock()
            query_all()
            self.assertEqual(native.call_count, len(commands))
            for write in ("skins.user.import", "skins.uninstall", "skins.setEnabled",
                          "skins.importLicense", "skins.redeem", "sponsor.pick"):
                # Isolate the write: exercise real routing/eviction, no live changes.
                with patch.object(bridge, "dispatch", return_value={}):
                    bridge.handle_command(write, {})
                native.reset_mock()
                query_all()
                self.assertEqual(native.call_count, len(commands), write)

    def test_library_failure_reuses_inventory_without_second_process(self):
        bridge = self.deck_bridge()
        bridge.skins.active.return_value = self.root/"slot-01234567"
        listing = dict(packs=[dict(packageId="demo")], licenses=[], gameRunning=False)
        with (patch.object(bridge, "native", side_effect=[listing, CommandError("COMMAND_FAILED", "offline")]) as native,
              patch("webui.bridge.sys.stderr")):
            self.assertEqual(self.rpc("skins.list"), listing)
            self.assertEqual(self.rpc("skins.library")["packs"], listing["packs"])
            self.assertEqual(native.call_count, 2)
            bridge.skins.inventory.assert_not_called()

    def test_warmup_nonblocking_preview_and_shutdown(self):
        self.assertIsNone(self.server.bridge.start_warmup())
        bridge = self.deck_bridge()
        started, release = threading.Event(), threading.Event()
        def skin(owner, command, payload):
            if command == "deck.warmup":
                started.set()
                release.wait(3)
            return {}
        with (patch.object(bridge.skin_worker, "call", side_effect=skin) as skins,
              patch.object(bridge.worker, "call") as social):
            task = bridge.start_warmup()
            try:
                self.assertTrue(task.daemon)
                self.assertTrue(started.wait(2))
                self.assertTrue(task.is_alive())
                self.assertIn("language", self.rpc("settings.read"))
            finally:
                release.set()
                task.join(3)
            self.assertFalse(task.is_alive())
            social.assert_called_once_with(bridge, "deck.warmup", {})
            self.rpc("skins.list")
            self.rpc("skins.user.list")
            self.rpc("skins.library")
            self.assertEqual([x.args[1] for x in skins.call_args_list],
                             ["deck.warmup", "skins.list", "skins.user.list", "skins.library"])

    def test_skin_worker_failed_start_backoff_and_recovery(self):
        bridge = self.deck_bridge()
        worker = bridge.skin_worker
        def start(owner, version):
            proc = Mock()
            proc.poll.return_value = None
            proc.stdout.readline.return_value = ""
            worker.process, worker.version = proc, version

        with (patch.object(worker, "start", side_effect=start) as spawn,
              patch("webui.bridge.time.monotonic", return_value=20) as clock,
              patch("webui.bridge.sys.stderr")):
            for command in ("skins.list", "skins.library", "skins.art", "skins.shop", "skins.user.list"):
                bridge.handle_command(command, {})
            self.assertEqual(spawn.call_count, 1)
            self.assertFalse(bridge.cache)
            with self.assertRaises(CommandError):
                worker.call(bridge, "skins.list", {})
            self.assertEqual(spawn.call_count, 1)
            bridge.deck.VAULT.write_bytes(b"changed fixture")
            bridge.handle_command("skins.list", {})
            self.assertEqual(spawn.call_count, 2)
            clock.return_value += 6
            bridge.handle_command("skins.list", {})
            self.assertEqual(spawn.call_count, 3)

    def test_stop_before_warmup_never_resurrects_workers(self):
        bridge = self.deck_bridge()
        bridge.worker.stop()
        bridge.skin_worker.stop()
        with patch("webui.bridge.DeckWorker.call") as call:
            bridge._warmup()
            call.assert_not_called()

    def test_deck_skin_worker_switches_readonly_mounts(self):
        bridge = self.deck_bridge()
        bridge.skins.NATIVE = bridge.data/"Runtime/Native"
        homes = []
        def directory(**kwargs):
            home = self.root/("skin-session-"+str(len(homes)))
            homes.append(home)
            temp = Mock()
            temp.name = str(home)
            return temp

        def launch(args, **kwargs):
            self.assertEqual(args[-1], "--skins")
            self.assertNotIn("--die-with-parent", args)
            self.assertEqual(kwargs["start_new_session"], sys.platform == "linux")
            slot = bridge.skins.active()
            home = homes[-1]
            mounts = {args[i+1]: args[i+2] for i, v in enumerate(args) if v == "--ro-bind"}
            self.assertEqual(mounts[bridge.skins.NATIVE], home/"Data/Runtime/Native")
            self.assertTrue(mounts[bridge.skins.NATIVE].is_dir())
            for name in ("demo", "_user", "_portable", "licenses"):
                self.assertEqual(mounts[slot/"Skins"/name], home/"Data/Skins"/name)
                self.assertTrue(mounts[slot/"Skins"/name].is_dir())
            self.assertNotIn(slot/"Skins/.show", mounts)
            self.assertFalse((home/"Data/Skins/drop.nrskin").exists())
            proc = Mock()
            proc.poll.return_value = None
            def reply():
                request = json.loads(proc.stdin.write.call_args.args[0])
                return json.dumps(dict(id=request["id"], ok=True, data=dict(packs=[dict(packageId=slot.name)])))
            proc.stdout.readline.side_effect = reply
            return proc

        session = Mock()
        session.get.return_value = "fixture"
        with (patch("webui.bridge.runtime_root", return_value=self.root),
              patch("webui.bridge.tempfile.TemporaryDirectory", side_effect=directory),
              patch.dict("sys.modules", session_key=session),
              patch("webui.bridge.subprocess.Popen", side_effect=launch) as spawn):
            for index in (1, 2):
                slot = self.root/f"slot-{index:08d}"
                for name in ("demo", "_user", "_portable", "licenses", ".show"):
                    (slot/"Skins"/name).mkdir(parents=True)
                (slot/"Skins/.show/icon.png").write_bytes(slot.name.encode())
                (slot/"Skins/drop.nrskin").touch()
                bridge.skins.active.return_value = slot
                for command in ("skins.list", "skins.library", "sponsor.picks", "skins.list"):
                    self.assertEqual(self.rpc(command)["packs"][0]["packageId"], slot.name)
                    (homes[-1]/"Data/Skins/.show/refreshed.png").touch()
                    self.assertEqual(bridge.skin_worker.version, bridge.skin_worker.generation(bridge))
                self.assertEqual(spawn.call_count, index)
                self.assertEqual(session.get.call_count, index)
                self.assertEqual(self.request("/__skinshow__/icon.png")[2], slot.name.encode())

    def test_skin_worker_real_pid_across_http_threads_and_restart(self):
        bridge = self.server.bridge
        if not bridge.extra.is_file() or not shutil.which("dotnet"):
            self.skipTest("Requires built DeckWeb")
        (bridge.data/"Skins").mkdir(parents=True)
        worker = bridge.skin_worker
        with ThreadPoolExecutor(max_workers=1) as pool:
            pid = pool.submit(worker.call, bridge, "deck.warmup", {}).result(10)["pid"]
        # The thread that launched dotnet has exited. Each RPC uses a fresh HTTP connection.
        original, generation, directory = worker.process, worker.version, worker.directory
        self.assertEqual(pid, original.pid)
        (Path(directory.name)/"Data/Skins/.show/cached.webp").touch()
        for command in ("skins.list", "skins.user.list", "skins.shop", "skins.credits", "skins.library"):
            self.rpc(command)
            self.assertIs(worker.process, original)
            self.assertIs(worker.directory, directory)
            self.assertEqual(worker.generation(bridge), generation)
            self.assertEqual(worker.call(bridge, "deck.warmup", {})["pid"], pid)
        original.kill()
        original.wait(timeout=5)
        pid2 = worker.call(bridge, "deck.warmup", {})["pid"]
        self.assertIsNot(worker.process, original)
        self.assertEqual(pid2, worker.process.pid)
        self.assertEqual(worker.version, generation)
        self.assertEqual(worker.call(bridge, "deck.warmup", {})["pid"], pid2)
        replacement = worker.process
        worker.stop()
        self.assertEqual(replacement.returncode, 0)

    def test_original_skin_services_offline(self):
        # A real signed catalog and real model descriptors, but only temporary package files.
        bridge = self.server.bridge
        data = Path("D:/HajimiMod/Launcher/App/Data")
        panel = data/"Runtime/Native/WardrobePanel/WardrobePanel"
        if not (data/"Skins/catalog.json").is_file() or not bridge.extra.is_file() or not shutil.which("dotnet"):
            self.skipTest("Requires local original catalog and built DeckWeb")
        self.addCleanup(bridge.skin_worker.stop)
        root = bridge.data/"Skins"
        root.mkdir(parents=True)
        shutil.copyfile(data/"Skins/catalog.json", root/"catalog.json")
        for name in ("outfits", "art", "icons"):
            (bridge.panel/name).mkdir(parents=True)
        files, names = [], []
        for model in (7802, 7803):
            descriptor = panel/f"outfits/{model}.json"
            item = json.loads(descriptor.read_bytes())
            names.append(item["name"])
            shutil.copy(descriptor, bridge.panel/"outfits")
            shutil.copy(panel/f"icons/{item['panelIconId']}.png", bridge.panel/"icons")
            path = f"content/parts/hd_m_{model}.partsbnd.dcx"
            files.append(dict(path=path, length=4, sha256=hashlib.sha256(b"test").hexdigest()))
        shutil.copy(panel/"art/7802.webp", bridge.panel/"art")
        self.assertEqual(self.rpc("skins.library")["packs"], [])
        self.assertEqual(self.rpc("skins.library.check")["missing"], [])
        rows = self.rpc("skins.portable.list")
        self.assertEqual([p["model"] for p in rows], [8400])
        self.assertIsInstance(rows[0]["name"], str)
        self.assertFalse(rows[0]["full"])
        self.assertIsNone(rows[0]["installedVersion"])
        self.assertIsInstance(self.rpc("skins.shop")["makers"], list)
        self.assertTrue(self.rpc("skins.art", dict(model=7802))["art"].startswith("data:image/webp;"))
        self.assertIsNone(bridge.skin_worker.process.poll())
        # Installed flags alone do not constitute an installation.
        installed = dict(schema="EldenNR.SkinInstalled.v1",
                         packs=[dict(packageId=x, enabled=False) for x in ("demo", "other")])
        (root/"installed.json").write_text(json.dumps(installed))
        (root/"demo/content/parts").mkdir(parents=True)
        for file in files:
            (root/"demo"/file["path"]).write_bytes(b"test")
        manifest = dict(schema="EldenNR.SkinPack.v2", packageId="demo", displayName="狐糯糯",
                        version="1.0.0", author="A", models=[7802,7803], files=files)
        (root/"demo/skin.json").write_text(json.dumps(manifest))
        (root/"_user").mkdir()
        user = dict(slot=0, name="custom", source=5012, parts=["head"],
                    files=[dict(name="hd_m_7900.partsbnd.dcx", length=8, sha256="0"*64)])
        (root/"_user/user-skins.json").write_text(json.dumps(dict(schema="EldenNR.UserSkins.v1", skins=[user])))
        listing = self.rpc("skins.list")
        self.assertEqual(set(listing), {"packs", "licenses", "gameRunning"})
        pack, = listing["packs"]
        self.assertEqual((pack["packageId"], pack["displayName"], pack["sizeBytes"]), ("demo", "狐糯糯", 8))
        self.assertEqual([look["name"] for look in pack["outfits"]], names)
        self.assertEqual([look["model"] for look in pack["outfits"]], [7802,7803])
        self.assertFalse(any(look["owned"] for look in pack["outfits"]))
        self.assertTrue(pack["locked"])
        self.assertFalse(pack["enabled"])
        self.assertEqual(pack["status"], "ok")
        self.assertTrue(pack["icon"].startswith("data:image/png;"))
        self.assertEqual(self.rpc("skins.library")["packs"][0]["outfits"], pack["outfits"])
        # Exercise ExecuteAsync against the same inventory layout as the Deck mounts.
        mounted = Path(bridge.skin_worker.directory.name)/"Data/Skins"
        shutil.copytree(root/"demo", mounted/"demo")
        native = bridge.skin_worker.call(bridge, "skins.library", {})
        self.assertEqual(native["packs"][0]["outfits"], pack["outfits"])
        self.assertFalse(native["packs"][0]["enabled"])
        self.assertFalse(native["packs"][0]["onAccount"])
        self.assertEqual(self.rpc("skins.user.list"), dict(slots=10, skins=[
            dict(slot=0, model=7900, name="custom", source=5012, hero=1, parts=["head"], sizeBytes=8)]))
        self.assertEqual((root/"catalog.json").read_bytes(), (data/"Skins/catalog.json").read_bytes())

    def test_deck_inventory_fallback_keeps_custom_manifest_without_flattening_packs(self):
        bridge = self.deck_bridge()
        slot = self.root/"slot-01234567"
        show = slot/"Skins/.show"
        show.mkdir(parents=True)
        (show/"7100-test.mp4").write_bytes(b"movie")
        (show/"7900-icon-test.png").write_bytes(b"custom-art")
        bridge.skins = Mock()
        bridge.skins.active.return_value = slot
        icon = bridge.panel/"icons/1.png"
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"image")
        bridge.skins.catalog.return_value = [(7100, "a", icon, ""), (7101, "b", icon, "")]
        pack = dict(id="import", name="imported", enabled=True, locked=True, status="ok",
                    outfits=[dict(model="7100", name="a")], icon="https://skinshow.nightreign.local/a.png")
        bridge.skins.inventory.return_value = dict(packs=[pack], users=[dict(slot=2, name="custom")])
        with (patch.object(bridge, "native", side_effect=OSError) as native,
              patch("webui.bridge.sys.stderr")):
            packs = self.rpc("skins.list")["packs"]
            native.assert_called_once_with("skins.list", {}, slot)
            self.assertEqual(packs, [])
            bridge.skins.catalog.assert_not_called()
            src = self.rpc("skins.motion", dict(model=7100))["src"]
            self.assertEqual(self.request(src)[2], b"movie")
            self.assertEqual(self.rpc("skins.user.list")["skins"][0]["slot"], 2)
            self.assertEqual(native.call_count, 3)
            bridge.skins.inventory.assert_called_once_with()
            bridge.invalidate()
            bridge.skins.inventory.side_effect = OSError
            folder = slot/"Skins/_user"
            folder.mkdir()
            custom = dict(slot=0, name="local", source=7100, files=[dict(length=16)], parts=["head"])
            manifest = dict(schema="EldenNR.UserSkins.v1", skins=[custom, dict(custom, slot=10)])
            (folder/"user-skins.json").write_text(json.dumps(manifest))
            users = self.rpc("skins.user.list")
            self.assertEqual(users["slots"], 10)
            art = self.rpc("skins.art", dict(model=7900))["art"]
            self.assertEqual(self.request(art)[2], b"custom-art")
            self.assertEqual(users["skins"], [dict(slot=0, name="local", model=7900, hero=-1, source=7100,
                                                   parts=["head"], sizeBytes=16)])

    def test_skin_page_categories_keep_original_shapes(self):
        bridge = self.deck_bridge()
        bridge.skins = Mock()
        bridge.skins.active.return_value = None
        raw = dict(packs=[], licenses=[], gameRunning=False)
        library = dict(raw, missing=[], hdSize=4096, hdOffered=False, importing=False,
                       account=dict(signedIn=True, checking=False, checkedAt="", problem=""))
        user = dict(slots=10, skins=[])
        portable = [dict(model=8400, name="portable", version="1.0.0", bytes=10,
                         installedVersion=None, full=False, compatible=False, icon="",
                         expressions=False)]
        shop = dict(makers=[dict(name="maker", avatar="https://skinshow.nightreign.local/maker.png",
                                 skins=[dict(models=[7802], name="shop", looks=[], owned=False,
                                             url="https://example.invalid/item", video="")])])
        art = dict(model=7802, art="https://skinshow.nightreign.local/7802.webp", motion=None)
        motion = dict(model=7802, src="https://skinshow.nightreign.local/7802.mp4")
        credits = dict(credits={})
        with patch.object(bridge, "native", side_effect=[raw, library, user, portable, shop, art,
                                                           motion, credits]):
            self.assertEqual(self.rpc("skins.list"), raw)
            self.assertEqual(self.rpc("skins.library"), library)
            self.assertEqual(self.rpc("skins.user.list"), user)
            self.assertEqual(self.rpc("skins.portable.list"), portable)
            self.assertEqual(self.rpc("skins.shop")["makers"][0]["name"], "maker")
            self.assertEqual(self.rpc("skins.art", {"model": 7802})["art"],
                             "/__skinshow__/7802.webp")
            self.assertEqual(self.rpc("skins.motion", {"model": 7802})["src"],
                             "/__skinshow__/7802.mp4")
            self.assertEqual(self.rpc("skins.credits"), credits)
        bridge.skins.catalog.assert_not_called()

    def test_deck_skin_slot_and_config(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.skins = Mock()
        bridge.skins.catalog.return_value = []
        bridge.deck = Mock(VAULT=self.root/"unused")
        slot = self.root/"wardrobe"/"slot-01234567"
        bridge.skins.active.return_value = slot
        bridge.extra = self.root/"WebRoot/index.html"
        media = slot/"Skins/.show"
        media.mkdir(parents=True)
        (media/"a.webp").write_bytes(b"art")
        self.assertEqual(self.request("/__skinshow__/a.webp")[2], b"art")
        with patch.object(bridge, "native", return_value={"packs":[{"packageId":"abc"}]}) as helper:
            self.assertEqual(self.rpc("skins.list")["packs"][0]["packageId"], "abc")
            helper.assert_called_once_with("skins.list", {}, slot)
        self.rpc("skins.launchCheck")
        bridge.skins.layers_for.assert_called_once_with(slot)
        bridge.saves = Mock()
        bridge.saves.running.return_value = False
        src, dest = self.root/"nrsc_settings.ini", self.root/"staged.ini"
        original = b"save_file_extension = sixp218\n"
        src.write_bytes(original)
        dest.write_bytes(b"save_file_extension = sl2\n")
        with self.assertRaises(server.CommandError):
            bridge.apply_config(src, dest, original)
        self.assertEqual(src.read_bytes(), original)
        dest.write_bytes(original+b"health_scaling = 100\n")
        bridge.apply_config(src, dest, original)
        self.assertEqual(next(self.root.glob("*.backup-*")).read_bytes(), original)
        self.assertEqual(src.read_bytes(), dest.read_bytes())

    def test_mod_settings_and_language(self):
        cfg = self.rpc("mods.fpsfov.read")
        cfg["config"]["fpsLimit"] = 75
        self.rpc("mods.fpsfov.save", cfg)
        self.assertEqual(self.rpc("mods.fpsfov.read")["config"]["fpsLimit"], 75)
        self.rpc("mods.fpsfov.save", cfg, error="INVALID_ARGUMENT")
        self.rpc("graphics.lowVram.write", {"enabled": True})
        self.assertTrue(self.rpc("graphics.lowVram.read")["enabled"])
        self.assertTrue(self.rpc("settings.write", {"friends": True})["friends"])
        (self.assets/"i18n").mkdir()
        (self.assets/"i18n/en.json").write_text('{"test":"test"}')
        self.rpc("app.language.set", {"language":"en"})
        self.assertIn(b'window.__ELDENNR_DICT__={"test":"test"}', self.request("/__deck__/deck-bridge.js")[2])

    def test_stage2_plugin_files_preview_and_sixp218(self):
        data = self.root/"Data"
        nrsc = data/"Runtime/Native/SeamlessCoop/nrsc_settings.ini"
        nrsc.parent.mkdir(parents=True)
        original = "save_file_extension = sixp218\r\nhealth_scaling = 100\r\n".encode("utf-16")
        nrsc.write_bytes(original)
        state = self.rpc("mods.seamless.read")
        self.assertEqual(state["config"]["save_file_extension"], "sixp218")
        payload = dict(state)
        payload["config"] = dict(state["config"], health_scaling=125)
        self.rpc("mods.seamless.save", payload)
        self.assertEqual(nrsc.read_bytes(), original)
        self.assertEqual(self.rpc("mods.seamless.read")["config"]["health_scaling"], 125)
        for command in (
                "mods.nighter.read", "mods.revenant.logging.read", "mods.fpsfov.read",
                "mods.damagemeter.effects.read", "mods.redirector.read", "hud.layout.read",
                "coop.guard.read"):
            with self.subTest(command=command):
                result = self.rpc(command)
            self.assertTrue("config" in result or "serverUrl" in result)
            self.assertIn("revision", result)
        bridge = self.server.bridge
        bridge.preview = False
        bridge.saves = Mock(running=Mock(return_value=False))
        live = bridge.handle_command("mods.seamless.read", {})
        live["config"]["health_scaling"] = 150
        bridge.handle_command("mods.seamless.save", live)
        updated = nrsc.read_bytes().decode("utf-16")
        self.assertIn("health_scaling = 150", updated)
        self.assertIn("save_file_extension = sixp218", updated)

    def test_stage2_storage_cleanup_and_symlink_boundary(self):
        data = self.root/"Data"
        targets = {
            "storage.clearCache": "RuntimeCache",
            "storage.clearLogs": "Logs",
            "storage.clearStickers": "Lobby/Stickers",
            "storage.clearExports": "Diagnostics",
            "storage.clearCrashDumps": "CrashDumps",
        }
        outside = self.root/"outside.txt"
        outside.write_bytes(b"must remain")
        for index, relative in enumerate(targets.values()):
            folder = data/relative
            folder.mkdir(parents=True)
            (folder/f"fixture-{index}.bin").write_bytes(b"delete me")
        link = data/"RuntimeCache"/"outside-link"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            link = None
        self.rpc("storage.clearCache")
        self.assertTrue((data/"RuntimeCache/fixture-0.bin").exists())
        bridge = self.server.bridge
        bridge.preview = False
        for command in targets:
            result = bridge.handle_command(command, {})
            self.assertIn("status", result)
            self.assertEqual(result["warnings"], [])
            self.assertIn("freedBytes", result)
            self.assertIn("retainedCount", result)
        self.assertFalse((data/"RuntimeCache/fixture-0.bin").exists())
        self.assertFalse((data/"Logs/fixture-1.bin").exists())
        self.assertEqual(outside.read_bytes(), b"must remain")
        if link is not None:
            self.assertTrue(link.is_symlink())

    def test_stage2_persistent_theme_proxy_diagnostics(self):
        bridge = self.server.bridge
        bridge.preview = False
        bridge.webui_config_path = self.root/"home/HajimiDeck/webui-config.json"
        theme = self.root/"Data/Themes/deck-theme"
        theme.mkdir(parents=True)
        (theme/"manifest.json").write_text("{}", encoding="utf-8")
        home = bridge.handle_command("themes.setHome", {"themeId":"deck-theme"})
        self.assertEqual(home["home"], "deck-theme")
        proxy = bridge.handle_command("proxy.save", {"protocol":"https", "host":"127.0.0.1", "port":8443})
        self.assertEqual(proxy["port"], 8443)
        diagnostics = bridge.handle_command("diagnostics.settings.write", {"blackScreen":True})
        self.assertTrue(diagnostics["blackScreen"])
        saved = json.loads(bridge.webui_config_path.read_text("utf-8"))
        self.assertEqual(saved["themes"]["home"], "deck-theme")
        self.assertEqual(saved["proxy"]["port"], 8443)
        self.assertTrue(saved["diagnostics"]["blackScreen"])
        self.assertEqual(bridge.handle_command("themes.clearHome", {})["home"], "")

    def test_preview_isolated(self):
        before = sorted(self.root.rglob("*"))
        with patch("subprocess.Popen", side_effect=AssertionError) as spawn:
            self.assertTrue(self.rpc("account.login", dict(username="preview", password="sample"))["status"]["signedIn"])
            self.rpc("account.syncRecords")
            self.assertFalse(self.rpc("account.logout")["signedIn"])
            self.rpc("saves.copy")
            self.rpc("saves.cloud.upload")
            self.rpc("saves.cloud.restore")
            self.rpc("skins.uninstall")
            self.rpc("app.openExternal", {"url":"https://example.org"})
            run = self.rpc("launch.start")
            self.assertTrue(self.rpc("launch.status")["busy"])
            self.assertTrue(self.rpc("launch.runningProcesses"))
            self.rpc("launch.endGame")
            self.assertEqual(self.rpc("launch.status")["phase"], "idle")
            self.assertEqual(self.rpc("logs.read", {"runId":run["runId"]})["id"], run["runId"])
            self.rpc("window.close")
            self.assertTrue(self.closed.wait(1))
            spawn.assert_not_called()
        self.assertEqual(before, sorted(self.root.rglob("*")))

    def test_sse_broadcast(self):
        streams = []
        for _ in range(2):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
            self.addCleanup(conn.close)
            conn.request("GET", "/__deck__/events")
            r = conn.getresponse()
            self.addCleanup(r.close)
            self.assertEqual(r.headers.get_content_type(), "text/event-stream")
            self.assertEqual(r.readline()+r.readline(), b": connected\n\n")
            streams.append(r)
        self.rpc("window.zoom", {"factor": 1.25})
        self.server.events.publish("deck.gamepad", dict(cmd="up", repeat=False))
        for r in streams:
            for event, data in [("window.zoomChanged", {"factor":1.25}), ("deck.gamepad", {"cmd":"up","repeat":False})]:
                frame = r.readline()
                self.assertTrue(frame.startswith(b"data: "))
                self.assertEqual(json.loads(frame[6:]), dict(event=event, data=data))
                self.assertEqual(r.readline(), b"\n")

    def test_wave2_high_value_commands_are_isolated(self):
        before = sorted(self.root.rglob("*"))
        with patch.object(self.server.bridge, "native", side_effect=AssertionError) as native:
            look = self.rpc("account.look", {"look": {"nickname": "preview"}})
            self.assertEqual(look["look"]["nickname"], "preview")
            self.assertFalse(self.rpc("account.removeDevice", {"deviceId": "demo"})["removed"])
            self.assertFalse(self.rpc("account.changePassword", {"oldPassword": "x", "newPassword": "y"})["changed"])
            recovery = self.rpc("account.newRecoveryCode")
            self.assertEqual(recovery["recoveryCode"], "")

            tags = self.rpc("lobby.tags.set", {"tags": ["co-op"]})
            self.assertEqual(tags["mine"], ["co-op"])
            self.assertEqual(self.rpc("lobby.tags.mine")["mine"], ["co-op"])
            fixed = self.rpc("lobby.fixed.save", {"name": "room", "password": "room-pass"})
            self.assertEqual(fixed["name"], "room")
            self.assertEqual(self.rpc("lobby.fixed.enter")["name"], "room")
            self.assertEqual(self.rpc("lobby.tags", {})["tags"], {})

            renamed = self.rpc("saves.renameCharacter", {"characterId": "slot-1", "name": "旅人"})
            self.assertFalse(renamed["renamed"])
            integrity = self.rpc("integrity.quick")
            self.assertEqual(integrity["count"], 0)
            self.assertIs(integrity["ok"], True)
            self.assertIn("sixp218", integrity["saveExtension"])
            exported = self.rpc("diagnostics.exportQuick")
            self.assertFalse(exported["written"])
            self.assertEqual(exported["path"], "")
            native.assert_not_called()
        self.assertEqual(before, sorted(self.root.rglob("*")))

    def test_wave2c_social_skin_feedback_preview_protocols_are_isolated(self):
        before = sorted(self.root.rglob("*"))
        commands = [
            ("account.friends.add", {}), ("account.friends.act", {}),
            ("account.friends.invite", {}), ("account.friends.note", {}),
            ("account.invite.dismiss", {}), ("account.dms", {}),
            ("account.dms.send", {}), ("account.messages", {}),
            ("account.messages.read", {"messageId": "demo"}),
            ("account.messages.delete", {"messageId": "demo"}),
            ("lobby.player.run", {}), ("lobby.avatar.set", {}),
            ("lobby.voice.set", {}), ("lobby.shout", {}),
            ("lobby.group.create", {}), ("lobby.group.join", {}),
            ("lobby.group.members", {}), ("lobby.group.act", {}),
            ("lobby.emote.upload", {}), ("lobby.emote.delete", {}),
            ("lobby.report", {}), ("lobby.taken", {}),
            ("lobby.appeal", {}), ("lobby.banappeal", {}),
            ("skins.portable.get", {"id": "demo"}),
            ("skins.portable.remove", {"id": "demo"}),
            ("ratings.query", {}), ("ratings.rate", {}), ("ratings.board", {}),
            ("surveys.context", {}), ("surveys.submit", {}),
            ("feedback.tracker", {}), ("feedback.config", {}),
        ]
        with patch.object(self.server.bridge, "native", side_effect=AssertionError) as native:
            for command, payload in commands:
                result = self.rpc(command, payload)
                self.assertIsInstance(result, dict, command)
            self.assertEqual(self.rpc("account.dms") ["messages"], [])
            self.assertEqual(self.rpc("ratings.query")["ratings"], [])
            native.assert_not_called()
        self.assertEqual(before, sorted(self.root.rglob("*")))

    def test_compat_matrix_covers_original_enum(self):
        import re

        source = Path(r"D:\HajimiMod\Launcher\App\WebRoot\assets\app\launcher.js")
        if not source.is_file():
            self.skipTest("original launcher.js is unavailable on this host")
        text = source.read_text(encoding="utf-8")
        commands = re.findall(r":`([^`]+)`", text[text.index("O={"):])[:300]
        self.assertEqual(len(commands), 300)
        matrix = (Path(__file__).parent / "COMPAT-MATRIX.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| `([^`]+)` \| (已完整实现|安全降级/只读|Windows 专属不适用) \|",
                          matrix, re.MULTILINE)
        self.assertEqual(len(rows), 300)
        self.assertEqual({command for command, _ in rows}, set(commands))
        self.assertEqual(len({command for command, _ in rows}), 300)

    def test_chrome_flags_and_gamepad(self):
        args = launch_chrome.chrome_args(self.server.url)
        self.assertEqual(args[:3], ["flatpak", "run", "com.google.Chrome"])
        self.assertIn("--app="+self.server.url, args)
        self.assertIn("--window-size=1280,800", args)
        for event, cmd in [((1,304,1),"confirm"), ((1,304,0),None), ((3,17,-1),"up"), ((3,4,25000),"r_down")]:
            self.assertEqual(launch_chrome.button(*event), cmd)

    def test_doctor_preview_json_structure_and_probe(self):
        report = doctor.run_doctor(project_root=self.root, webroot=self.server.webroot,
                                  preview=True, probe_rpc=True)
        self.assertEqual(report["schemaVersion"], 1)
        self.assertIn(report["overall"], {"PASS", "WARN", "FAIL"})
        self.assertTrue(report["checks"])
        self.assertEqual([item["command"] for item in report["rpcProbe"]],
                         ["app.initialize", "lan.components.check", "storage.status"])
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(doctor.main(["--preview", "--json", "--webroot",
                                          str(self.server.webroot), "--project-root", str(self.root)]), 1)
            parsed = json.loads(output.getvalue())
        self.assertEqual(parsed["schemaVersion"], 1)
        self.assertNotIn("fixture-secret-value", output.getvalue())

    def test_doctor_missing_files_reports_fail_without_sensitive_output(self):
        web = self.root / "missing-webroot"
        (web / "assets").mkdir(parents=True)
        (web / "index.html").write_text("<html></html>", encoding="utf-8")
        report = doctor.run_doctor(project_root=self.root, webroot=web, preview=True)
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["webroot.files"]["status"], "FAIL")
        self.assertEqual(by_id["webui.injection"]["status"], "PASS" if all(
            (Path(__file__).parent / "static" / name).is_file() for name in doctor.INJECTION_FILES
        ) else "FAIL")
        encoded = json.dumps(report, ensure_ascii=False)
        for secret in ("fixture-secret-value", "/Token", "account-token-value"):
            self.assertNotIn(secret, encoded)

    def test_release_builder_filters_private_files_and_checksums(self):
        project = self.root/"release-project"
        webui = project/"webui"
        (webui/"static").mkdir(parents=True)
        (webui/"compat").mkdir()
        (webui/"app").mkdir()
        for name in ("bridge.py", "server.py", "launch_chrome.py", "lan_compat.py",
                     "DeckWeb.cs.in", "DeckWeb.csproj", "AUTHOR-HANDOFF.md", "doctor.py",
                     "generate_compat_matrix.py", "COMPAT-MATRIX.md"):
            (webui/name).write_text("fixture\n", encoding="utf-8")
        (webui/"compat/lsteamclient_shim.c").write_text("fixture\n", encoding="utf-8")
        (webui/"compat/build_shim.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (webui/"static/deck-bridge.js").write_text("fixture\n", encoding="utf-8")
        (webui/"app/DeckWeb.dll").write_bytes(b"dll")
        (webui/"app/DeckWeb.deps.json").write_text("{}", encoding="utf-8")
        (webui/"app/DeckWeb.runtimeconfig.json").write_text("{}", encoding="utf-8")
        (project/"Vault.cs").write_text("public sealed class FixtureVault {}\n", encoding="utf-8")
        (webui/"__pycache__").mkdir()
        (webui/"__pycache__/discard.pyc").write_bytes(b"private build residue")
        bad = webui/"static/account.cred"
        bad.write_bytes(b"must be rejected")
        output = project/"dist/HajimiDeck-WebUI-Release"
        archive = project/"dist/HajimiDeck-WebUI-Release.tar.gz"
        with self.assertRaises(build_release.ReleaseError):
            build_release.build_release(project, output, archive, run_build=False, run_shim=False)
        bad.unlink()
        result = build_release.build_release(project, output, archive, run_build=False, run_shim=False)
        self.assertTrue(result["archive"].is_file())
        self.assertFalse((result["output"]/"webui/__pycache__").exists())
        self.assertFalse((result["output"]/"webui/app/DeckWeb.pdb").exists())
        self.assertNotIn("NightreignModLauncher.Core.dll",
                         {path.name for path in result["output"].rglob("*") if path.is_file()})
        self.assertTrue((result["output"] / "Vault.cs").is_file())
        self.assertTrue((result["output"] / "README.md").is_file())
        checksums = result["output"]/"SHA256SUMS.txt"
        entries = {}
        for line in checksums.read_text("utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            path = result["output"]/Path(relative)
            self.assertTrue(path.is_file(), relative)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, relative)
            entries[relative] = digest
        payload = {path.relative_to(result["output"]).as_posix()
                   for path in result["output"].rglob("*")
                   if path.is_file() and path.name != "SHA256SUMS.txt"}
        self.assertEqual(set(entries), payload)
        with tarfile.open(result["archive"], "r:gz") as bundle:
            members = bundle.getmembers()
            names = [member.name for member in members]
        self.assertIn("HajimiDeck-WebUI-Release/SHA256SUMS.txt", names)
        for member in members:
            self.assertEqual((member.uid, member.gid, member.uname, member.gname),
                             (0, 0, "", ""))
            if member.isdir():
                self.assertEqual(member.mode & 0o777, 0o755)
            elif member.isfile():
                self.assertEqual(member.mode & 0o777,
                                 0o755 if member.name.endswith(".sh") else 0o644)
        bash = shutil.which("bash")
        if bash:
            checked = subprocess.run([bash, "-n", str(result["output"]/"install-steamdeck.sh")],
                                     capture_output=True, text=True)
            if checked.returncode and os.name == "nt" and "signal pipe" in checked.stderr:
                # Git Bash can be unable to create its Win32 signal pipe in a
                # restricted test runner. Keep the syntax gate meaningful and
                # report this host limitation instead of hiding other failures.
                script = (result["output"]/"install-steamdeck.sh").read_text("utf-8")
                self.assertTrue(script.startswith("#!/usr/bin/env bash\n"))
                self.assertNotIn("\x00", script)
            else:
                self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_release_manifest_lf_and_installer_upgrade_rollback(self):
        project = Path(__file__).resolve().parents[1]
        output = self.root / "HajimiDeck-WebUI-Release"
        archive = self.root / "HajimiDeck-WebUI-Release.tar.gz"
        result = build_release.build_release(project, output, archive,
                                             run_build=False, run_shim=False)
        package = result["output"]
        launcher = (package / "HajimiSteam.sh").read_text(encoding="utf-8")
        self.assertIn('readlink -f -- "${BASH_SOURCE[0]}"', launcher)
        self.assertIn('launch_chrome.py" --gamepad "$@"', launcher)
        self.assertIn("SYSTEM_LD_LIBRARY_PATH", launcher)
        self.assertIn("unset LD_PRELOAD", launcher)
        expected_top = {"HajimiSteam.sh", "HajimiDeck.desktop",
                        "install-steamdeck.sh", "COMPAT_BUILD_STATUS.txt",
                        "SHA256SUMS.txt", "webui"}
        self.assertTrue(expected_top.issubset({item.name for item in package.iterdir()}))
        for name in build_release.REQUIRED_REVIEW_FILES:
            self.assertTrue((package / "webui" / name).is_file(), name)

        checksum = package / "SHA256SUMS.txt"
        self.assertNotIn(b"\r\n", checksum.read_bytes())
        entries = {}
        for line in checksum.read_text("utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            path = package / Path(relative)
            self.assertTrue(path.is_file(), relative)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, relative)
            entries[relative] = digest
        payload = {path.relative_to(package).as_posix()
                   for path in package.rglob("*")
                   if path.is_file() and path.name != "SHA256SUMS.txt"}
        self.assertEqual(set(entries), payload)

        forbidden = (".enc", ".cred", ".sl2", ".dpapi", ".log", ".pdb")
        forbidden_parts = ("account", "snapshot", "snapshots", "save", "saves",
                           "cache", "logs", "__pycache__", "obj")
        shell_files = list(package.rglob("*.sh"))
        self.assertGreaterEqual(len(shell_files), 3)
        for path in package.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(package).as_posix().lower()
            self.assertFalse(any(relative.endswith(suffix) for suffix in forbidden), relative)
            self.assertFalse(any(part in relative.split("/") for part in forbidden_parts), relative)
        for path in shell_files:
            data = path.read_bytes()
            self.assertNotIn(b"\r", data, path)
            self.assertTrue(data.startswith(b"#!"), path)

        with tarfile.open(result["archive"], "r:gz") as bundle:
            archived_files = {member.name for member in bundle.getmembers() if member.isfile()}
        expected_archive = {f"{package.name}/{relative}" for relative in
                            {path.relative_to(package).as_posix() for path in package.rglob("*")
                             if path.is_file()}}
        self.assertEqual(archived_files, expected_archive)

        installer = package / "install-steamdeck.sh"
        bash = shutil.which("bash")
        if not bash:
            self.assertIn("restore.sh", installer.read_text("utf-8"))
            return
        syntax = subprocess.run([bash, "-n", str(installer)], capture_output=True, text=True)
        if syntax.returncode and os.name == "nt" and "signal pipe" in syntax.stderr:
            self.assertIn("restore.sh", installer.read_text("utf-8"))
            return
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        original = self.root / "original-launcher"
        (original / "WebRoot").mkdir(parents=True)
        (original / "WebRoot/index.html").write_text("<html></html>", encoding="utf-8")
        for name in ("NightreignModLauncher.Core.dll", "NightreignModLauncher.Infrastructure.dll"):
            (original / name).write_bytes(b"original")
        home = self.root / "home"
        target = self.root / "installed"
        home.mkdir()
        env = os.environ.copy()
        env.update({"HOME": str(home), "HAJIMI_DECK_DIR": str(target),
                    "HAJIMI_LAUNCHER_ROOT": str(original)})
        first = subprocess.run([bash, str(installer)], env=env, cwd=package,
                               capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        self.assertTrue((target / "webui/app/DeckWeb.dll").is_file())
        self.assertTrue((target / "webui/app/NightreignModLauncher.Core.dll").is_file())
        self.assertTrue((home / ".local/share/applications/HajimiDeck.desktop").is_file())

        (target / "HajimiSteam.sh").write_text("old launcher\n", encoding="utf-8", newline="\n")
        (target / "HajimiDeck.desktop").write_text("old desktop\n", encoding="utf-8", newline="\n")
        (target / "webui/old-marker.txt").write_text("old install\n", encoding="utf-8")
        second = subprocess.run([bash, str(installer)], env=env, cwd=package,
                                capture_output=True, text=True)
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        backups = sorted(self.root.glob("installed.backup-*"))
        self.assertTrue(backups)
        backup = backups[-1]
        self.assertEqual((backup / "webui/old-marker.txt").read_text("utf-8"), "old install\n")
        restore = backup / "restore.sh"
        self.assertTrue(restore.is_file())
        restored = subprocess.run([bash, str(restore)], env=env, cwd=package,
                                  capture_output=True, text=True)
        self.assertEqual(restored.returncode, 0, restored.stderr + restored.stdout)
        self.assertEqual((target / "HajimiSteam.sh").read_text("utf-8"), "old launcher\n")
        self.assertTrue((target / "webui/old-marker.txt").is_file())


    def test_installer_in_place_upgrade_uses_previous_webui_dlls(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("requires bash")
        project = Path(__file__).resolve().parents[1]
        output = self.root / "HajimiDeck-WebUI-Release-in-place"
        archive = self.root / "HajimiDeck-WebUI-Release-in-place.tar.gz"
        result = build_release.build_release(project, output, archive,
                                             run_build=False, run_shim=False)
        package = result["output"]
        installer = package / "install-steamdeck.sh"
        installer_text = installer.read_text(encoding="utf-8")
        for fragment in (
                'DLL_DIR="${HAJIMI_LAUNCHER_DLL_DIR:-}"',
                'DLL_DIR="$TARGET/webui/app"',
                'DLL_DIR="$BACKUP/webui/app"'):
            self.assertIn(fragment, installer_text)
        syntax = subprocess.run([bash, "-n", str(installer)], capture_output=True,
                                text=True)
        if syntax.returncode and os.name == "nt" and "signal pipe" in syntax.stderr:
            return
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        home = self.root / "home-in-place"
        target = home / "HajimiDeck"
        (target / "WebRoot").mkdir(parents=True)
        (target / "WebRoot/index.html").write_text("<html></html>", encoding="utf-8")
        old_core = b"old 1.1.9 core"
        old_infrastructure = b"old 1.1.9 infrastructure"
        (target / "app").mkdir()
        (target / "app/NightreignModLauncher.Core.dll").write_bytes(old_core)
        (target / "app/NightreignModLauncher.Infrastructure.dll").write_bytes(
            old_infrastructure)
        current_core = b"current core from previous webui"
        current_infrastructure = b"current infrastructure from previous webui"
        (target / "webui/app").mkdir(parents=True)
        (target / "webui/app/NightreignModLauncher.Core.dll").write_bytes(current_core)
        (target / "webui/app/NightreignModLauncher.Infrastructure.dll").write_bytes(
            current_infrastructure)

        env = os.environ.copy()
        env.update({"HOME": str(home), "HAJIMI_DECK_DIR": str(target),
                    "HAJIMI_LAUNCHER_ROOT": str(target)})
        env.pop("HAJIMI_LAUNCHER_DLL_DIR", None)
        completed = subprocess.run([bash, str(installer)], env=env, cwd=package,
                                   capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0,
                         completed.stderr + completed.stdout)
        self.assertEqual(
            (target / "webui/app/NightreignModLauncher.Core.dll").read_bytes(),
            current_core)
        self.assertEqual(
            (target / "webui/app/NightreignModLauncher.Infrastructure.dll").read_bytes(),
            current_infrastructure)
        self.assertEqual((target / "app/NightreignModLauncher.Core.dll").read_bytes(),
                         old_core)
        self.assertEqual(
            (target / "app/NightreignModLauncher.Infrastructure.dll").read_bytes(),
            old_infrastructure)

    def test_online_skin_download_preview_and_staged_commit(self):
        from types import SimpleNamespace
        from webui import bridge as bridge_module

        before = sorted(self.root.rglob("*"))
        with patch.object(self.server.bridge, "native", side_effect=AssertionError) as native:
            hd = self.rpc("skins.hdSize", {})
            self.assertEqual(hd["bytes"], 0)
            self.assertEqual(self.rpc("skins.get", {"packageId": "demo"})["state"], "idle")
            self.assertEqual(self.rpc("skins.redeem.start", {"code": "DEMO"})["state"], "idle")
            self.assertEqual(self.rpc("skins.redeem.status", {})["state"], "idle")
            self.assertEqual(self.rpc("skins.redeem.cancel", {})["state"], "idle")
            native.assert_not_called()
        self.assertEqual(before, sorted(self.root.rglob("*")))

        bridge = self.deck_bridge()
        bridge.extra = self.root / "DeckWeb.dll"
        bridge.extra.write_bytes(b"dll")
        base = self.root / "wardrobe"
        # Pre-create this fixture directory without a restrictive Windows mode.
        # The production path uses 0700, which is correct on Deck but can cause
        # the sandbox ACL to reject tempfile's child-directory creation.
        base.mkdir()
        class FixtureDirectory:
            def __init__(self, path):
                self.path = Path(path)
                self.name = str(self.path)

            def __enter__(self):
                return self.name

            def __exit__(self, *exc):
                self.cleanup()

            def cleanup(self):
                shutil.rmtree(self.path, ignore_errors=True)

        def fixture_directory(*, dir=None, **kwargs):
            path = Path(dir) / (kwargs.get("prefix", "tmp-") + uuid.uuid4().hex)
            path.mkdir()
            return FixtureDirectory(path)

        def fixture_mkdtemp(*, dir=None, prefix="tmp-", **kwargs):
            path = Path(dir) / (prefix + uuid.uuid4().hex)
            path.mkdir()
            return str(path)

        temporary_directory_patch = patch.object(
            bridge_module.tempfile, "TemporaryDirectory", side_effect=fixture_directory)
        mkdtemp_patch = patch.object(bridge_module.tempfile, "mkdtemp", side_effect=fixture_mkdtemp)
        temporary_directory_patch.start()
        mkdtemp_patch.start()
        self.addCleanup(mkdtemp_patch.stop)
        self.addCleanup(temporary_directory_patch.stop)
        copy_previous_patch = patch.object(
            bridge_module.subprocess, "run",
            side_effect=lambda cmd, **kw: shutil.copytree(cmd[3], cmd[4]))
        copy_previous_patch.start()
        self.addCleanup(copy_previous_patch.stop)
        bridge.skins = SimpleNamespace(
            BASE=base,
            NATIVE=self.root / "native",
            active=lambda: (base / (base / "active").read_text().strip()) if (base / "active").is_file() else None,
            layers_for=lambda slot: None,
        )
        bridge.saves = SimpleNamespace(running=lambda: False)

        # Running game must block online skin downloads
        bridge.phase = "running"
        with self.assertRaises(CommandError):
            bridge.handle_command("skins.get", {"packageId": "k1"})
        with self.assertRaises(CommandError):
            bridge.handle_command("skins.redeem.start", {"code": "ABC"})
        bridge.phase = "idle"

        # Successful skins.portable.get stages into slot and atomically switches active marker
        seen_slots = []

        def fake_online(cmd, payload, slot):
            seen_slots.append((cmd, Path(slot)))
            (Path(slot) / "Skins/downloaded.bin").write_bytes(b"skin")
            return {"ok": True, "installed": True, "skins": ["k1"]}

        with patch.object(bridge, "_online_skin_call", side_effect=fake_online):
            res = bridge.handle_command("skins.portable.get", {"model": 1001})
        self.assertTrue(res["installed"])
        self.assertEqual(seen_slots[0][0], "skins.portable.get")
        active_name = (base / "active").read_text().strip()
        self.assertTrue((base / active_name / "Skins/downloaded.bin").is_file())

        # Failed download must not switch active slot
        def failing_online(cmd, payload, slot):
            raise CommandError("COMMAND_FAILED", "network down")

        with patch.object(bridge, "_online_skin_call", side_effect=failing_online), \
             patch.object(bridge_module.subprocess, "run", side_effect=lambda cmd, **kw: shutil.copytree(cmd[3], cmd[4])):
            with self.assertRaises(CommandError):
                bridge.handle_command("skins.portable.get", {"model": 1002})
        self.assertEqual((base / "active").read_text().strip(), active_name)

        # Redeem cancel discards staged slot without switching active
        class FakeRedeemWorker:
            def __init__(self, slot):
                self.slot = Path(slot)
                self.stopped = False

            def call(self, br, cmd, payload):
                if cmd == "skins.redeem.start":
                    return {"state": "downloading", "bytesDone": 10, "bytesTotal": 100,
                            "bytesPerSecond": 5, "message": "downloading", "skins": []}
                if cmd == "skins.redeem.cancel":
                    return {"state": "cancelled", "bytesDone": 10, "bytesTotal": 100,
                            "bytesPerSecond": 0, "message": "cancelled", "skins": []}
                return {"state": "idle", "bytesDone": 0, "bytesTotal": 0,
                        "bytesPerSecond": 0, "message": "", "skins": []}

            def stop(self):
                self.stopped = True

        with patch.object(bridge_module, "RedeemWorker", FakeRedeemWorker), \
             patch.object(bridge_module.subprocess, "run", side_effect=lambda cmd, **kw: shutil.copytree(cmd[3], cmd[4])):
            started = bridge.handle_command("skins.redeem.start", {"code": "TEST"})
            self.assertIn(started["state"], ("checking", "downloading"))
            if bridge.redeem_thread:
                bridge.redeem_thread.join(timeout=2)
            cancelled = bridge.handle_command("skins.redeem.cancel", {})
            self.assertEqual(cancelled["state"], "cancelled")
        self.assertEqual((base / "active").read_text().strip(), active_name)

        # A status poll racing the initial request must not observe the
        # service's pre-request idle state.  A request that returns checking
        # and then leaves the thread must also fail closed when it produced no
        # valid skin layer.
        class ControlledRedeemWorker:
            entered = threading.Event()
            release = threading.Event()

            def __init__(self, slot):
                self.slot = Path(slot)
                self.calls = []

            def call(self, br, cmd, payload):
                self.calls.append(cmd)
                if cmd in ("skins.get", "skins.redeem.start"):
                    self.entered.set()
                    if payload.get("packageId") == "FAIL":
                        self.release.set()
                        return {"state": "failed", "bytesDone": 0, "bytesTotal": 100,
                                "bytesPerSecond": 0, "message": "failed", "skins": []}
                    self.assert_release = self.release.wait(2)
                    return {"state": "checking", "bytesDone": 0, "bytesTotal": 100,
                            "bytesPerSecond": 0, "message": "checking", "skins": []}
                return {"state": "idle", "bytesDone": 0, "bytesTotal": 0,
                        "bytesPerSecond": 0, "message": "", "skins": []}

            def stop(self):
                pass

        with patch.object(bridge_module, "RedeemWorker", ControlledRedeemWorker):
            started = bridge.handle_command("skins.get", {"packageId": "FAIL"})
            self.assertEqual(started["state"], "checking")
            bridge.redeem_thread.join(timeout=2)
            failed = bridge.handle_command("skins.redeem.status", {})
            self.assertEqual(failed["state"], "failed")
            self.assertEqual(bridge.redeem_worker, None)

            ControlledRedeemWorker.entered.clear()
            ControlledRedeemWorker.release.clear()
            started = bridge.handle_command("skins.get", {"packageId": "EMPTY"})
            self.assertEqual(started["state"], "checking")
            self.assertTrue(ControlledRedeemWorker.entered.wait(2))
            polled = bridge.handle_command("skins.redeem.status", {})
            self.assertEqual(polled["state"], "checking")
            self.assertEqual(bridge.redeem_worker.calls, ["skins.get"])
            ControlledRedeemWorker.release.set()
            bridge.redeem_thread.join(timeout=2)
            failed = bridge.handle_command("skins.redeem.status", {})
            self.assertEqual(failed["state"], "failed")
            self.assertEqual((base / "active").read_text().strip(), active_name)

        # The same checking-then-idle sequence commits when the staged slot
        # contains a validated skin layer.
        class SuccessfulRedeemWorker(ControlledRedeemWorker):
            def call(self, br, cmd, payload):
                self.calls.append(cmd)
                if cmd == "skins.redeem.start":
                    content = self.slot / "Skins/selestia/content/parts"
                    content.mkdir(parents=True)
                    (content / "hd_m_7900.partsbnd.dcx").write_bytes(b"skin")
                    self.entered.set()
                    self.release.set()
                    return {"state": "checking", "bytesDone": 0, "bytesTotal": 100,
                            "bytesPerSecond": 0, "message": "checking", "skins": []}
                return {"state": "idle", "bytesDone": 100, "bytesTotal": 100,
                        "bytesPerSecond": 0, "message": "done", "skins": ["selestia"]}

        bridge.skins.layers_for = lambda slot: ["--overlay-src", str(slot)] if \
            (Path(slot) / "Skins/selestia/content/parts/hd_m_7900.partsbnd.dcx").is_file() else []
        ControlledRedeemWorker.entered.clear()
        ControlledRedeemWorker.release.clear()
        with patch.object(bridge_module, "RedeemWorker", SuccessfulRedeemWorker):
            started = bridge.handle_command("skins.redeem.start", {"code": "GOOD"})
            self.assertEqual(started["state"], "checking")
            bridge.redeem_thread.join(timeout=2)
            committed = bridge.handle_command("skins.redeem.status", {})
            self.assertEqual(committed["state"], "idle")
            active_name = (base / "active").read_text().strip()
            self.assertTrue((base / active_name /
                             "Skins/selestia/content/parts/hd_m_7900.partsbnd.dcx").is_file())

    def test_self_update_version_compare_and_preview_check(self):
        from webui import bridge as bridge_module

        self.assertEqual(bridge_module._update_version("V1.2.10"), (1, 2, 10))
        self.assertGreater(bridge_module._update_version("1.0.1"),
                           bridge_module._update_version("1.0.0"))
        self.assertEqual(self.rpc("deck.selfUpdate.check")["hasUpdate"], False)
        self.assertEqual(self.rpc("deck.selfUpdate.status")["state"], "idle")
        self.rpc("deck.selfUpdate.apply")
        self.server.bridge.self_update_thread.join(2)
        self.assertEqual(self.rpc("deck.selfUpdate.status")["state"], "installed")

    def test_self_update_check_success_no_update_and_network_fallback(self):
        from webui import bridge as bridge_module

        bridge = self.deck_bridge()
        bridge.saves = Mock(running=Mock(return_value=False))

        class Response:
            def __init__(self, value):
                self.value = json.dumps(value).encode("utf-8")
                self.headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit=-1):
                return self.value

            def geturl(self):
                return "https://api.github.com/repos/example/releases/latest"

        release = {"tag_name": "v1.0.1", "name": "v1.0.1", "body": "fix",
                   "published_at": "2026-12-21T00:00:00Z",
                   "html_url": "https://github.com/example/releases/tag/v1.0.1",
                   "assets": [
                       {"name": "HajimiDeck-WebUI-Release.tar.gz", "size": 123,
                        "browser_download_url": "https://github.com/example/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz"},
                       {"name": "SHA256SUMS.txt", "size": 80,
                        "browser_download_url": "https://github.com/example/releases/download/v1.0.1/SHA256SUMS.txt"},
                   ]}
        with patch.object(bridge_module, "_update_version_text", return_value="1.0.0"):
            with patch.object(bridge, "_self_update_open", return_value=Response(release)):
                result = bridge.handle_command("deck.selfUpdate.check", {})
            self.assertTrue(result["hasUpdate"])
            self.assertEqual(result["latestVersion"], "1.0.1")
            self.assertEqual(result["assetName"], "HajimiDeck-WebUI-Release.tar.gz")

            release["tag_name"] = "v1.0.0"
            release["name"] = "v1.0.0"
            with patch.object(bridge, "_self_update_open", return_value=Response(release)):
                result = bridge.handle_command("deck.selfUpdate.check", {})
            self.assertFalse(result["hasUpdate"])

            with patch.object(bridge, "_self_update_open", side_effect=OSError("offline")):
                result = bridge.handle_command("deck.selfUpdate.check", {})
            self.assertFalse(result["hasUpdate"])
            self.assertTrue(result["error"])
            self.assertEqual(bridge.handle_command("deck.selfUpdate.status", {})["state"], "failed")

    def test_self_update_apply_blocks_game_and_ssrf(self):
        from webui import bridge as bridge_module

        bridge = self.deck_bridge()
        bridge.saves = Mock(running=Mock(return_value=False))
        with self.assertRaisesRegex(CommandError, "请先退出游戏后再更新"):
            bridge.phase = "running"
            bridge.handle_command("deck.selfUpdate.apply", {
                "assetUrl": "https://github.com/example/release/HajimiDeck-WebUI-Release.tar.gz",
            })
        bridge.phase = "idle"
        with self.assertRaises(CommandError):
            bridge.handle_command("deck.selfUpdate.apply", {
                "assetUrl": "https://evil.invalid/HajimiDeck-WebUI-Release.tar.gz",
            })
        self.assertEqual(bridge.handle_command("deck.selfUpdate.status", {})["state"], "idle")

    def test_self_update_download_extract_verify_and_status_flow(self):
        from types import SimpleNamespace
        from webui import bridge as bridge_module

        bridge = self.deck_bridge()
        bridge.saves = Mock(running=Mock(return_value=False))
        package = self.root / "package" / "HajimiDeck-WebUI-Release"
        package.mkdir(parents=True)
        installer = package / "install-steamdeck.sh"
        installer.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        archive_source = self.root / "source.tar.gz"
        with tarfile.open(archive_source, "w:gz") as bundle:
            bundle.add(package, arcname=package.name)
        digest = hashlib.sha256(archive_source.read_bytes()).hexdigest()
        sums_source = self.root / "SHA256SUMS.txt"
        sums_source.write_text(f"{digest}  HajimiDeck-WebUI-Release.tar.gz\n", encoding="utf-8")
        update_temp = self.root / "update-temp"
        update_temp.mkdir()
        entered = threading.Event()
        release = threading.Event()

        def fake_download(url, destination, total=0):
            source = sums_source if Path(destination).name == "SHA256SUMS.txt" else archive_source
            if source == archive_source:
                entered.set()
                release.wait(2)
            shutil.copyfile(source, destination)
            bridge._set_self_update_status(bytesDone=source.stat().st_size,
                                           bytesTotal=source.stat().st_size)
            return source.stat().st_size, source.stat().st_size

        with patch.object(bridge_module.tempfile, "mkdtemp", return_value=str(update_temp)), \
             patch.object(bridge, "_download_self_update", side_effect=fake_download), \
             patch("webui.bridge.subprocess.run",
                   return_value=SimpleNamespace(returncode=0)) as runner:
            initial = bridge.handle_command("deck.selfUpdate.apply", {
                "assetName": "HajimiDeck-WebUI-Release.tar.gz",
                "assetUrl": "https://github.com/example/release/HajimiDeck-WebUI-Release.tar.gz",
                "checksumUrl": "https://github.com/example/release/SHA256SUMS.txt",
                "assetSize": archive_source.stat().st_size,
                "latestVersion": "1.0.1",
            })
            self.assertTrue(entered.wait(2))
            self.assertEqual(initial["state"], "downloading")
            release.set()
            bridge.self_update_thread.join(10)
            self.assertFalse(bridge.self_update_thread.is_alive())
            self.assertTrue(runner.called, runner.call_args)
        status = bridge.handle_command("deck.selfUpdate.status", {})
        self.assertEqual(status["state"], "installed", status)
        self.assertTrue(status["canRestart"])
        self.assertEqual(status["targetVersion"], "1.0.1")

    def test_self_update_redirect_allowlist_and_github_web_fallback(self):
        import io
        import urllib.error
        from webui import bridge as bridge_module

        bridge = self.deck_bridge()
        bridge.saves = Mock(running=Mock(return_value=False))

        class FakeOpener:
            def __init__(self, responses):
                self.responses = list(responses)
                self.urls = []

            def open(self, request, timeout=10):
                self.urls.append(request.full_url)
                item = self.responses.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

        class BytesResponse:
            def __init__(self, data, url):
                self.data = data if isinstance(data, bytes) else data.encode("utf-8")
                self.url = url
                self.headers = {"Content-Length": str(len(self.data))}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit=-1):
                return self.data

            def geturl(self):
                return self.url

        redir_ok = urllib.error.HTTPError(
            "https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz",
            302, "Found",
            {"Location": "https://release-assets.githubusercontent.com/asset/123"},
            io.BytesIO(b""),
        )
        opener_ok = FakeOpener([redir_ok, BytesResponse(b"ok", "https://release-assets.githubusercontent.com/asset/123")])
        with patch.object(bridge_module.urllib.request, "build_opener", return_value=opener_ok):
            with bridge._self_update_open(
                "https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz"
            ) as resp:
                self.assertEqual(resp.read(), b"ok")
        self.assertEqual(len(opener_ok.urls), 2)

        redir_bad = urllib.error.HTTPError(
            "https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz",
            302, "Found",
            {"Location": "https://evil.invalid/payload"},
            io.BytesIO(b""),
        )
        opener_bad = FakeOpener([redir_bad])
        with patch.object(bridge_module.urllib.request, "build_opener", return_value=opener_bad):
            with self.assertRaisesRegex(ValueError, "redirect URL is not allow-listed"):
                bridge._self_update_open(
                    "https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz"
                )

        rate_limited = urllib.error.HTTPError(
            bridge_module.SELF_UPDATE_API, 403, "rate limit exceeded", {}, io.BytesIO(b"rate limit")
        )
        tag_html = (
            '<h1 data-view-component="true">HajimiDeck WebUI v1.0.1</h1>'
            '<relative-time datetime="2026-12-21T02:00:00Z">now</relative-time>'
            '<div class="markdown-body my-3"><p>自动更新修复 &amp; 校验</p>'
            '<div class="highlight"><pre>echo ok</pre></div><ul><li>修复 403 回退</li></ul></div>'
        )
        assets_html = (
            '<a href="/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/HajimiDeck-WebUI-Release.tar.gz">tar</a>'
            '<a href="/mingqiu0511/nightreign-hajimi-deck-webui/releases/download/v1.0.1/SHA256SUMS.txt">sha</a>'
        )
        def fake_open(url, headers=None, api=False, **kwargs):
            if api:
                raise rate_limited
            if url.endswith("/releases/latest"):
                return BytesResponse(
                    tag_html,
                    "https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/tag/v1.0.1",
                )
            if "/releases/expanded_assets/v1.0.1" in url:
                return BytesResponse(assets_html, url)
            raise AssertionError(f"unexpected url: {url}")

        with patch.object(bridge_module, "_update_version_text", return_value="1.0.0"), \
             patch.object(bridge, "_self_update_open", side_effect=fake_open):
            checked = bridge.handle_command("deck.selfUpdate.check", {})
        self.assertEqual(checked["error"], "")
        self.assertTrue(checked["hasUpdate"])
        self.assertEqual(checked["latestVersion"], "1.0.1")
        self.assertEqual(checked["title"], "HajimiDeck WebUI v1.0.1")
        self.assertEqual(checked["publishedAt"], "2026-12-21T02:00:00Z")
        self.assertIn("自动更新修复 & 校验", checked["notes"])
        self.assertIn("echo ok", checked["notes"])
        self.assertIn("- 修复 403 回退", checked["notes"])
        self.assertTrue(checked["assetUrl"].endswith("/HajimiDeck-WebUI-Release.tar.gz"))
        self.assertTrue(checked["checksumUrl"].endswith("/SHA256SUMS.txt"))

    def test_self_update_verifies_extracted_payload_checksums_and_blocks_traversal(self):
        from types import SimpleNamespace
        from webui import bridge as bridge_module

        bridge = self.deck_bridge()
        bridge.saves = Mock(running=Mock(return_value=False))
        package = self.root / "pkg-payload" / "HajimiDeck-WebUI-Release"
        (package / "webui").mkdir(parents=True)
        installer = package / "install-steamdeck.sh"
        installer.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        version_file = package / "webui" / "VERSION"
        version_file.write_text("1.0.1\n", encoding="utf-8")
        archive_source = self.root / "payload-source.tar.gz"
        with tarfile.open(archive_source, "w:gz") as bundle:
            bundle.add(package, arcname=package.name)
        sums_source = self.root / "payload-SHA256SUMS.txt"
        sums_source.write_text(
            f"{hashlib.sha256(installer.read_bytes()).hexdigest()}  install-steamdeck.sh\n"
            f"{hashlib.sha256(version_file.read_bytes()).hexdigest()}  webui/VERSION\n",
            encoding="utf-8",
        )
        update_temp = self.root / "payload-update-temp"
        update_temp.mkdir()

        def fake_download(url, destination, total=0):
            source = sums_source if Path(destination).name == "SHA256SUMS.txt" else archive_source
            shutil.copyfile(source, destination)
            return source.stat().st_size, source.stat().st_size

        with patch.object(bridge_module.tempfile, "mkdtemp", return_value=str(update_temp)), \
             patch.object(bridge, "_download_self_update", side_effect=fake_download), \
             patch("webui.bridge.subprocess.run", return_value=SimpleNamespace(returncode=0)):
            bridge.handle_command("deck.selfUpdate.apply", {
                "assetUrl": "https://github.com/example/release/HajimiDeck-WebUI-Release.tar.gz",
                "checksumUrl": "https://github.com/example/release/SHA256SUMS.txt",
                "version": "1.0.1",
            })
            bridge.self_update_thread.join(10)
        status = bridge.handle_command("deck.selfUpdate.status", {})
        self.assertEqual(status["state"], "installed", status)
        self.assertEqual(status["targetVersion"], "1.0.1")

        bad_sums = self.root / "bad-SHA256SUMS.txt"
        bad_sums.write_text(f"{'0' * 64}  ../escape.txt\n", encoding="utf-8")
        with self.assertRaisesRegex(CommandError, "unsafe"):
            bridge._verify_self_update_checksums(bad_sums, archive_source, package)

    def test_launch_cancel_during_waiting_game(self):
        bridge = self.deck_bridge()
        fake_proc = Mock(poll=Mock(return_value=None), terminate=Mock())
        bridge.phase = "waiting-game"
        bridge.message = "等待游戏窗口"
        bridge.proc = fake_proc
        st = bridge.handle_command("launch.status", {})
        self.assertTrue(st["canCancel"])
        res = bridge.handle_command("launch.cancelPreparation", {})
        self.assertTrue(res["cancelled"])
        self.assertTrue(bridge.cancel.is_set())
        self.assertTrue(fake_proc.terminate.called)

    def _monitor_fixture(self):
        import time
        env = patch.dict(os.environ, HAJIMI_SINGLE_ATTEMPT="0")
        env.start()
        self.addCleanup(env.stop)
        b = self.deck_bridge()
        b.emit = Mock()
        b._toggle_launcher_window = Mock()
        b.saves = Mock()
        b.saves.running.return_value = False
        b.auto = Mock()
        b.run_id, b.started = "run", "start"
        b.phase = "waiting-game"
        b.attempt_wall = time.time()-10
        b.start_time = b.attempt_start = time.monotonic()-10
        b.proc = Mock(returncode=0, hajimi_scope=None)
        b.proc.poll.return_value = 0
        b.cancel.wait = Mock(return_value=False)
        b.play = Mock()
        b._me3_early_stalled = Mock(return_value=True)
        return b

    def test_launch_stop_exact_scope_only(self):
        b = self._monitor_fixture()
        unit = "hajimi-perf-" + "a"*32 + ".scope"
        b.proc.hajimi_scope = unit
        with patch.object(sys, "platform", "linux"), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            b._stop_launch_processes()
            self.assertEqual(run.call_args.args[0], ["systemctl", "--user", "--no-block", "stop", unit])
            b.proc.hajimi_scope = "hajimi-perf-*.scope"
            b._stop_launch_processes()
            run.assert_called_once()
            b.proc.terminate.assert_not_called()

    def test_launch_cancel_retry_gap(self):
        b = self._monitor_fixture()
        b.cancel.wait.side_effect = lambda _: b.launch("launch.endGame", {}) and True
        b.monitor(("account", {}))
        self.assertTrue(b.cancel.is_set())
        b.play.assert_not_called()
        b.auto.finish.assert_not_called()
        self.assertTrue(b.logs[0]["failed"])
        self.assertEqual(b.phase, "idle")

    def test_launch_wait_old_wrapper_once(self):
        b = self._monitor_fixture()
        old = b.proc
        old.hajimi_scope = "hajimi-perf-" + "b"*32 + ".scope"
        old.poll.side_effect = [None, None, None, None, 1, 1]
        b.attempt_start -= 50
        b._scope_gone = Mock(return_value=True)
        b._stop_launch_processes = Mock()
        new = Mock(returncode=0, hajimi_scope=None)
        new.poll.return_value = 0
        b.play.return_value = new
        with patch("deck_gamescope.attach", return_value=False), patch("time.sleep") as sleep:
            b._me3_early_stalled.side_effect = [True, False]
            b.monitor(None)
        b._stop_launch_processes.assert_called_once()
        self.assertEqual(sleep.call_count, 3)
        b.play.assert_called_once()
        b._scope_gone.assert_called_once_with(old)
        self.assertTrue(b.logs[0]["failed"])

    def test_launch_no_retry_long_or_ambiguous(self):
        b = self._monitor_fixture()
        b.attempt_start -= 120
        b.monitor(None)
        b.play.assert_not_called()
        b = self._monitor_fixture()
        b._scope_gone = Mock(return_value=False)
        b.monitor(None)
        b.play.assert_not_called()

    def test_launch_single_attempt_and_budget(self):
        b = self._monitor_fixture()
        with patch.dict(os.environ, HAJIMI_SINGLE_ATTEMPT="1"):
            b.monitor(None)
        b.play.assert_not_called()
        b = self._monitor_fixture()
        b.play.return_value = b.proc
        b.monitor(None)
        self.assertEqual(b.play.call_count, 2)
        self.assertEqual(b.cancel.wait.call_count, 2)
        self.assertTrue(b.logs[0]["failed"])

    def test_launch_changed_cloud_baseline(self):
        b = self._monitor_fixture()
        b.auto.before_play.return_value = ("account", {"revision":"b"})
        b.monitor(("account", {"revision":"a"}))
        b.play.assert_not_called()
        b.auto.finish.assert_not_called()
        self.assertTrue(b.logs[0]["failed"])

    def test_launch_cancel_during_retry_recheck(self):
        b = self._monitor_fixture()
        session = ("account", {"revision":"a", "remoteRevision":"b"})
        def recheck():
            b.handle_command("launch.cancelPreparation", {})
            return session
        b.auto.before_play.side_effect = recheck
        b.monitor(session)
        self.assertTrue(b.cancel.is_set())
        b.play.assert_not_called()
        b.auto.finish.assert_not_called()

    def test_launch_sync_only_after_confirmed_last_attempt(self):
        for seconds in (5, 65):
            b = self._monitor_fixture()
            b.start_time -= 120
            session = ("account", {"revision":"a", "remoteRevision":"b"})
            b.auto.before_play.return_value = session
            new = Mock(returncode=0, hajimi_scope=None)
            new.poll.side_effect = [None, 0]
            b.play.return_value = new
            def window(_):
                b.attempt_start -= seconds
                return "123"
            with patch("deck_gamescope.attach", side_effect=window), \
                    patch("deck_gamescope.resume_existing"), patch("time.sleep"):
                b.monitor(session)
            b.play.assert_called_once()
            self.assertFalse(b.logs[0]["failed"])
            if seconds == 65:
                b.auto.finish.assert_called_once_with(session)
            else:
                b.auto.finish.assert_not_called()

    def test_me3_early_stalled_detection(self):
        import time
        bridge = self.deck_bridge()
        log_dir = self.root / "fakehome" / ".local/share/me3/logs/V24"
        log_dir.mkdir(parents=True)
        stalled = log_dir / "2026-12-22_01-52-45.log"
        stalled.write_text("INFO assets:wwise: applied asset override hook\n", encoding="utf-8")
        old_time = time.time() - 35
        os.utime(stalled, (old_time, old_time))
        with patch.object(Path, "home", return_value=self.root / "fakehome"):
            self.assertTrue(bridge._me3_early_stalled(old_time - 2, stale_seconds=25))
            self.assertFalse(bridge._me3_early_stalled(old_time + 1))
            bridge.previous_me3_logs = {stalled}
            self.assertFalse(bridge._me3_early_stalled(old_time - 2))
            bridge.previous_me3_logs.clear()
            other = log_dir/"other.log"
            other.write_text("assets:wwise:", encoding="utf-8")
            os.utime(other, (old_time, old_time))
            self.assertFalse(bridge._me3_early_stalled(old_time - 2))
            os.utime(other, (old_time-10, old_time-10))
            stalled.write_text("unknown", encoding="utf-8")
            os.utime(stalled, (old_time, old_time))
            self.assertFalse(bridge._me3_early_stalled(old_time - 2))
            stalled.write_text("assets:wwise:\nINFO assets:file_step:hook:device_manager: ok\n", encoding="utf-8")
            os.utime(stalled, (old_time, old_time))
            self.assertFalse(bridge._me3_early_stalled(old_time - 2, stale_seconds=25))


if __name__ == "__main__":
    unittest.main()
