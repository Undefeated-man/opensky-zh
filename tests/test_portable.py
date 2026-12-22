"""Packaging, path isolation, opt-ins and rollback. No live applications touched."""

import json
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from test_routes import request

import app_index
import bridge
import manage
import model
from settings import Settings, read_config


class ConfigTests(unittest.TestCase):
    def test_doctor_checks_only_children_of_running_opensky(self):
        running = subprocess.CompletedProcess([], 0, "42\n")
        found = subprocess.CompletedProcess([], 0)
        absent = subprocess.CompletedProcess([], 1)
        with patch("manage.subprocess.run", return_value=absent) as run:
            self.assertFalse(manage.using_bundled_speech())
            run.assert_called_once()
        with patch("manage.subprocess.run", side_effect=[running, found]) as run:
            self.assertTrue(manage.using_bundled_speech())
            self.assertEqual(
                run.call_args.args[0], ["/usr/bin/pgrep", "-P", "42", "-x", "whisper-server"]
            )
        with patch("manage.subprocess.run", side_effect=[running, absent]):
            self.assertFalse(manage.using_bundled_speech())

    def test_shipped_examples_are_offline(self):
        for filename in ("config.example.json", "config.dual.json"):
            cfg = read_config(manage.HERE / filename)
            self.assertFalse(
                any(
                    (
                        cfg.codex_enabled,
                        cfg.codex_screenshots,
                        cfg.codex_app_lookup,
                        cfg.codex_suggest_actions,
                        cfg.experimental_messages,
                        cfg.chrome_pilot_cli,
                    )
                )
            )
        self.assertEqual(read_config(manage.HERE / "config.example.json"), Settings())

    def test_fail_closed(self):
        for raw in (
            [],
            {"codex_enabled": "false"},
            {"codex_enable": True},
            {"speech_engine": "online"},
            {"codex_app_lookup": True},
            {"codex_screenshots": True},
            {"codex_enabled": True, "codex_suggest_actions": True},
            {"video_followup_seconds": 60},
            {"speech_idle_seconds": 0},
            {"whisper_model": "relative.bin"},
            {"app_aliases": {"Finder": "别名"}},
            {"app_aliases": {"Finder": ["../f"]}},
            {"whisper_prompt": "a\nb"},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                Settings.parse(raw)

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "input.json"
            p.write_text('{"codex_enabled":false,"codex_enabled":true}')
            with self.assertRaises(ValueError):
                read_config(p)

    def test_paths(self):
        cfg = Settings.parse(
            {"opensky_app": "~/Applications/A B.app", "whisper_model": "/tmp/音频模型.bin"}
        )
        self.assertEqual(cfg.app, Path.home() / "Applications/A B.app")
        self.assertEqual(cfg.whisper, Path("/tmp/音频模型.bin"))
        self.assertEqual(cfg.python, Path("/usr/bin/python3"))

    def test_custom_alias_cannot_overwrite_other_app(self):
        cfg = Settings.parse({"app_aliases": {"Example": ["小例子"], "Other": ["小例子"]}})
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            use = stack.enter_context
            base = Path(tmp).resolve()
            items = [dict(path=str(base / (n + ".app")), names=[n], id=n) for n in ("Example", "Other")]
            for item in items:
                Path(item["path"]).mkdir()
            use(patch.object(app_index, "CONFIG", cfg))
            use(patch.object(app_index, "APPS", (base,)))
            use(patch.object(app_index, "CACHE", base / "test-index.json"))
            use(patch.object(app_index, "_stamp", None))
            use(patch.object(app_index, "_index", {}))
            use(patch.object(app_index, "_data", {}))
            use(patch.object(app_index, "native", return_value=items))
            app_index.rebuild()
            self.assertEqual(len(app_index.lookup("小例子")), 2)


class Installation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.layout = manage.Layout(Path(tmp.name))
        self.prefs = {
            "provider": "old",
            "models": {"custom": "old", "other": "untouched"},
            "reviewMode": "matters",
            "autoListen": True,
            "shortcut": "F8",
        }
        self.url = "http://127.0.0.1:10001/isolated/v1"

    def test_migration(self):
        for before in ({}, self.prefs, {"models": {}}, {"reviewMode": "all", "voice": False}):
            original = json.loads(json.dumps(before))
            new = manage.preferences(before, self.url)
            self.assertEqual(before, original)
            self.assertEqual(new["reviewMode"], "all")
            self.assertEqual(manage.restored(before, new, self.url), original)

    def test_later_preferences_survive(self):
        new = manage.preferences(self.prefs, self.url)
        new.update(language="en", shortcut="F7")
        new["models"]["other"] = "new-choice"
        after = manage.restored(self.prefs, new, self.url)
        self.assertEqual(
            (after["language"], after["shortcut"], after["models"]["other"]), ("en", "F7", "new-choice")
        )
        self.assertEqual(after["models"]["custom"], "old")

    def test_setup_preserves_unrelated_installation(self):
        self.layout.launcher.mkdir(parents=True)
        sentinel = self.layout.launcher / "sentinel"
        sentinel.write_text("original")
        with self.assertRaises(ValueError):
            manage.provision(self.layout, Settings(), False)
        self.assertEqual(sentinel.read_text(), "original")
        self.assertFalse(self.layout.root.exists())

    def test_failure_leaves_previous_preferences(self):
        manage.atomic(self.layout.prefs, manage.json_bytes(self.prefs))
        with (
            patch.object(manage, "build", side_effect=RuntimeError("example")),
            self.assertRaises(RuntimeError),
        ):
            manage.provision(self.layout, Settings(), False)
        self.assertEqual(json.loads(self.layout.prefs.read_text()), self.prefs)
        self.assertFalse(self.layout.root.exists())
        self.assertFalse(any(self.layout.agent(n).exists() for n in self.layout.labels))

    def test_loopback_and_isolation(self):
        specs = manage.agents(self.layout, Settings(), 12222, 13333)
        self.assertEqual(len(specs), 2)
        for raw in specs.values():
            job = plistlib.loads(raw)
            self.assertNotIn("EnvironmentVariables", job)
            self.assertNotIn("RunAtLoad", job)
            self.assertNotIn("KeepAlive", job)
            self.assertEqual(next(iter(job["Sockets"].values()))["SockNodeName"], "127.0.0.1")
            self.assertEqual(Path(job["ProgramArguments"][-1]).parent, self.layout.root)


class CloudPolicy(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        use = stack.enter_context
        use(patch.object(bridge, "BASE", Path(use(tempfile.TemporaryDirectory()))))
        use(patch.object(bridge, "routines", bridge.Routines()))
        use(patch.object(bridge, "CONFIG", Settings()))
        use(patch.object(app_index, "lookup", return_value=[]))
        self.infer = use(
            patch.object(bridge, "infer", side_effect=AssertionError("unexpected inference"))
        )
        use(patch("subprocess.Popen", side_effect=AssertionError("external action")))
        bridge.clear_question()
        bridge._recent.clear()
        bridge._pending.clear()

    def test_disabled_even_with_direct_request(self):
        for text in (
            "让 Codex 讲个笑话",
            "贾维斯总结这个页面",
            "在飞书给小林发消息说到了",
            "打开一只测试松鼠",
            "看屏幕，错误是什么",
        ):
            response = bridge.handle(request(text))["choices"][0]["message"]
            self.assertNotIn("tool_calls", response)
        self.infer.assert_not_called()
        with self.assertRaises(PermissionError):
            model.infer("terra", "example", None)

    def test_text_opt_in_does_not_enable_screenshots_or_app_lookups(self):
        with patch.object(bridge, "CONFIG", Settings(codex_enabled=True)):
            bridge.handle(request("贾维斯，总结这个页面"))
            bridge.handle(request("打开一只测试松鼠"))
            self.infer.assert_not_called()
            self.infer.side_effect = None
            self.infer.return_value = (
                "ok",
                [],
                dict(input_tokens=1, cached_input_tokens=0, output_tokens=2),
            )
            bridge.handle(request("让 Codex 讲个笑话"))
            self.infer.assert_called_once()
            self.assertIsNone(self.infer.call_args.args[2])
            self.assertFalse(self.infer.call_args.args[4])
