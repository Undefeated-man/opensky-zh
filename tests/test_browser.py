"""Browser launch grammar and routing, without opening an app or contacting a model."""

import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from test_routes import request

import app_index as apps
import bridge
import daily
import recognizer
import voice
from settings import Settings


class BrowserCommands(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        use = stack.enter_context
        base = Path(use(tempfile.TemporaryDirectory())).resolve()
        self.chrome = dict(
            id="com.google.Chrome", path=str(base / "Google Chrome.app"), names=["Google Chrome"]
        )
        self.other = dict(id="example.other", path=str(base / "Other.app"), names=["Other"])
        for app in (self.chrome, self.other):
            Path(app["path"]).mkdir()
        self.default = self.chrome["path"]

        def native(action):
            if action == "apps":
                return [self.chrome, self.other]
            self.assertEqual(action, "default-browser")
            return {"path": self.default}

        for k, v in dict(
            ROOT=base,
            CACHE=base / "apps.json",
            APPS=(base,),
            _index={},
            _stamp=None,
            _data={},
            native=native,
        ).items():
            use(patch.object(apps, k, v))
        apps.rebuild()
        use(patch.object(bridge, "BASE", base))
        use(patch.object(bridge, "routines", bridge.Routines()))
        self.launch = use(patch.object(apps, "launch", return_value=True))
        self.infer = use(patch.object(bridge, "infer", side_effect=AssertionError("unexpected model")))
        self.miss = use(
            patch.object(bridge, "app_miss", side_effect=AssertionError("unexpected name lookup"))
        )

    def test_default_changes_and_explicit_chrome(self):
        self.assertEqual(voice.command("打开浏览器。"), "打开 Chrome")
        self.default = self.other["path"]
        self.assertEqual(voice.command("打开浏览器"), "打开浏览器")
        for text, expected in [
            ("打开浏览器", self.other),
            ("帮我把浏览器打开", self.other),
            ("切到系统默认浏览器", self.other),
            ("贾维斯，打开 Chrome", self.chrome),
            ("打开谷歌浏览器", self.chrome),
            ("打开Google Chrome", self.chrome),
        ]:
            with self.subTest(text=text):
                bridge.handle(request(text))
                self.assertEqual(self.launch.call_args.args[0]["path"], expected["path"])
        self.assertEqual(self.launch.call_count, 6)
        self.assertEqual(daily.parse("打开苹果浏览器"), ("app", "苹果浏览器"))

    def test_configured_browser_alias_and_conflicts(self):
        with patch.object(apps, "CONFIG", Settings(app_aliases={"Other": ["浏览器"]})):
            apps.rebuild()
            self.assertEqual(apps.lookup("浏览器")[0]["id"], self.other["id"])
            self.assertEqual(voice.command("打开浏览器"), "打开浏览器")
            self.assertEqual(voice.command("打开 Chrome"), "打开 Chrome")
        aliases = {"Other": ["浏览器"], "Google Chrome": ["浏览器"]}
        with patch.object(apps, "CONFIG", Settings(app_aliases=aliases)):
            apps.rebuild()
            bridge.handle(request("打开浏览器"))
            self.launch.assert_not_called()
            self.miss.assert_not_called()

    def test_no_default_or_unindexed_handler_never_asks_codex(self):
        for self.default in ("", "/not-indexed/Browser.app"):
            bridge.handle(request("贾维斯，帮我打开浏览器"))
        with patch.object(apps, "lookup", return_value=[]):
            bridge.handle(request("打开 Chrome"))
        self.launch.assert_not_called()
        self.miss.assert_not_called()
        self.infer.assert_not_called()

    def test_whole_names_only(self):
        for text in ("打開流濫器。", "请打开流览器", "要开浏览器", "把瀏覽器打開", "帮我切到浏览器"):
            self.assertEqual(daily.parse(text), ("app", "浏览器"), text)
        for text in ("打开gogle Chrome", "打开克罗姆", "打開谷歌流覽器", "请启动 Chrome 浏览器"):
            self.assertEqual(daily.parse(text), ("app", "chrome"), text)
        for text in (
            "浏览器",
            "Chrome",
            "别打开浏览器",
            "贾维斯，不要打开Chrome",
            "我说打开浏览器",
            "不要开浏览器",
            "打开Chrome然后搜索天气",
            "输入打开流览器",
            "打开空调",
            "打开冷气",
            "打开流冷气",
            "打开克隆",
            "打开 show",
            "打开预览",
            "打开夸克浏览器",
            "打开浏览器插件",
            "在B站搜索打开浏览器的方法",
            "请打开Chrome和Safari",
        ):
            self.assertNotIn(voice.command(text), ("打开 Chrome", "打开浏览器"), text)
        self.assertEqual(voice.command("输入打开流览器"), "输入打开流览器")
        self.assertEqual(daily.parse("在B站搜索流览器")[2], "流览器")

    def test_ambiguous_name_requires_compatible_second_pass(self):
        combine = recognizer.combine
        self.assertEqual(voice.command(combine("打开 show", "打开浏览器")), "打开 Chrome")
        self.assertEqual(voice.command(combine("打开克隆", "打开 Chrome")), "打开 Chrome")
        self.assertEqual(voice.command(combine("打开流冷气", "打开流览器")), "打开 Chrome")
        self.default = self.other["path"]
        for a, b in [
            ("打开 show", "打开浏览器"),
            ("打开马达", "打开浏览器"),
            ("打开克隆", "打开设置"),
            ("不要打开克隆", "打开 Chrome"),
            ("打开克隆", "不要打开Chrome"),
            ("打开流冷气", "打开冷气"),
            ("打开 show", recognizer.BROWSER_HINT),
        ]:
            self.assertNotIn(voice.command(combine(a, b)), ("打开 Chrome", "打开浏览器"), (a, b))

    def test_whisper_retry_cannot_turn_dictation_into_a_command(self):
        engine = voice.Engine()
        for first, second, expected in [
            ("打開流冷氣", "打开流览器。", "打开 Chrome"),
            ("打开锁om", "打开，Chrome，", "打开 Chrome"),
            ("打开流冷气", "别打开浏览器", "应用名称未确认"),
            ("输入打开流冷气", "", "输入打开流冷气"),
            ("打开计算器", "", "打开计算器"),
        ]:
            with patch.object(engine, "decode", side_effect=[first, second]) as decode:
                self.assertEqual(engine.transcribe(b"fake", "zh"), expected)
                self.assertEqual(decode.call_count, 2 if second else 1)

    def test_fast_path_does_not_start_second_model(self):
        engine = recognizer.Recognizer("dual", None, voice.command)
        engine.rec = True
        engine.fast, engine.full = Mock(), Mock()
        engine.fast.raw_text.side_effect = ["打开浏览器", "打开 Chrome", "打开流览器", "打开 show"]
        engine.full.raw_text.return_value = "打开浏览器"
        for i in range(3):
            self.assertEqual(engine.transcribe(b"fake", "zh"), "打开 Chrome")
        engine.full.raw_text.assert_not_called()
        self.assertEqual(engine.transcribe(b"fake", "zh"), "打开 Chrome")
        engine.full.raw_text.assert_called_once_with(b"fake", hint=recognizer.BROWSER_HINT)

    def test_short_unresolved_launch_can_retry_but_never_override_a_veto(self):
        for second, expected, attempts in [
            ("没听清", "打开 Chrome", 2),
            ("别打开浏览器", "本机取消操作", 1),
        ]:
            engine = recognizer.Recognizer("dual", None, voice.command)
            engine.rec = True
            engine.fast, engine.full = Mock(), Mock()
            engine.fast.raw_text.side_effect = ["打开 show门", "打开 show"]
            engine.full.raw_text.side_effect = [second, "打开浏览器"]
            self.assertEqual(engine.transcribe(b"short", "zh"), expected)
            self.assertEqual(engine.fast.raw_text.call_count, attempts)
            self.assertEqual(engine.full.raw_text.call_count, attempts)
            if attempts == 2:
                engine.fast.raw_text.assert_called_with(b"short", pad=True)
                engine.full.raw_text.assert_called_with(b"short", hint=recognizer.BROWSER_HINT, pad=True)
