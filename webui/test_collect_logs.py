"""Unit tests for sanitized diagnostic log collection and Bridge error recording."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from webui import collect_logs
from webui.server import Server


class CollectLogsTests(unittest.TestCase):
    def test_sanitize_text_redacts_secrets_and_home(self):
        fake_home = Path("/home/deck")
        raw = (
            "Authorization: Bearer abc.def.ghi "
            "password=mySecret123 token=tok_9999 "
            "esr://room-secret-xyz/relay "
            "path=/home/deck/HajimiDeck/account.enc steam=76561198012345678"
        )
        cleaned = collect_logs.sanitize_text(raw, home=fake_home)
        for leaked in ("abc.def.ghi", "mySecret123", "tok_9999", "room-secret-xyz", "/home/deck", "76561198012345678"):
            self.assertNotIn(leaked, cleaned)
        self.assertIn("~/HajimiDeck/account.enc", cleaned)
        self.assertIn("esr://<REDACTED>", cleaned)
        self.assertIn("<STEAMID>", cleaned)

    def test_steam_libraryfolders_detects_sd_card_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam_root = root / "Steam"
            default_apps = steam_root / "steamapps"
            default_apps.mkdir(parents=True)
            sd_lib = root / "sdcard"
            sd_game = sd_lib / "steamapps/common/ELDEN RING NIGHTREIGN/Game"
            sd_game.mkdir(parents=True)
            (sd_game / "nightreign.exe").write_bytes(b"MZ")
            (sd_lib / "steamapps/appmanifest_2622380.acf").write_text('"StateFlags"\t\t"4"\n', encoding="utf-8")
            (default_apps / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n  "0" {{ "path" "{steam_root.as_posix()}" }}\n'
                f'  "1" {{ "path" "{sd_lib.as_posix()}" }}\n}}\n',
                encoding="utf-8",
            )
            info = collect_logs._inspect_steam_and_game(steam_root, root)
            self.assertEqual(len(info["foundGames"]), 1)
            self.assertFalse(info["foundGames"][0]["isDefaultInternal"])
            self.assertTrue(info["foundGames"][0]["hasExe"])
            self.assertEqual(info["foundGames"][0]["stateFlags"], "4")

            report = {
                "preview": False,
                "runtimes": {"localDotnet": {"exists": False}, "me3": {"exists": False}},
                "meta": {"files": {}, "profileSummary": {"enabledNativePlugins": 25}},
                "steam": info,
                "readiness": {"issues": ["缺少 Proton 11"], "profileError": "仅适用 2.8.1"},
                "recentBridgeErrors": [],
            }
            highlights = collect_logs._build_highlights(report)
            joined = "\n".join(highlights)
            self.assertIn("SD 卡", joined)
            self.assertIn(".NET 8", joined)
            self.assertIn("ME3", joined)
            self.assertIn("Proton 11.0", joined)

    def test_record_bridge_error_and_collect_and_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            line = collect_logs.record_bridge_error(
                root, "account.login", "RuntimeError", detail="password=topsecret failed", returncode=1
            )
            self.assertNotIn("topsecret", line)
            self.assertIn("cmd=account.login", line)
            self.assertIn("rc=1", line)

            out_dir = root / "Diagnostics"
            res = collect_logs.collect_and_save(
                root, preview=True, output_dir=out_dir, copy_to_desktop=False
            )
            self.assertTrue(res["ok"])
            saved = Path(res["path"])
            self.assertTrue(saved.is_file())
            content = saved.read_text("utf-8")
            self.assertIn("HajimiDeck 排障日志报告", content)
            self.assertIn("cmd=account.login", content)
            self.assertNotIn("topsecret", content)

    def test_bridge_rpc_collect_report_and_error_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            webroot = Path(tmp) / "WebRoot"
            (webroot / "assets/app").mkdir(parents=True)
            (webroot / "index.html").write_text("<html><head></head><body></body></html>", encoding="utf-8")
            (webroot / "assets/app/launcher.js").write_text("// stub", encoding="utf-8")
            (webroot / "assets/app/launcher.css").write_text("/* stub */", encoding="utf-8")
            server = Server(webroot=webroot, host="127.0.0.1", port=0, preview=True)
            try:
                server.bridge._record_error("account.status", "FileNotFoundError", "dotnet missing token=abc123")
                result = server.bridge.handle_command("diagnostics.collectReport", {"copyToDesktop": False})
                self.assertTrue(result["ok"])
                self.assertIsInstance(result["highlights"], list)
                self.assertIn("cmd=account.status", result["summaryText"])
                self.assertNotIn("abc123", result["summaryText"])
            finally:
                server.server_close()

    def test_quick_menu_exposes_collect_logs_button(self):
        js = (Path(__file__).resolve().parent / "static/deck-gamepad.js").read_text("utf-8")
        self.assertIn('data-qm="collectlogs"', js)
        self.assertIn('diagnostics.collectReport', js)
        self.assertIn("#deck-diag-backdrop.open", js)


if __name__ == "__main__":
    unittest.main()
