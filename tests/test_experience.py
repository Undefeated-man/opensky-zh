"""Offline checks of everyday speech and tab state. All external actions are mocked."""

import json
import tempfile
import time
import unittest
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from test_routes import continuation, request

import app_index as apps
import bridge
import daily
import media
import recognizer
import routines
import voice


def steps(msg):
    if not msg.get("tool_calls"):
        return []
    return json.loads(msg["tool_calls"][0]["function"]["arguments"])["steps"]


class Experience(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        use = stack.enter_context
        self.base = Path(use(tempfile.TemporaryDirectory()))
        use(patch.object(bridge, "BASE", self.base))
        use(patch.object(bridge, "routines", routines.Routines()))
        bridge._recent.clear()
        bridge._pending.clear()
        bridge.clear_question()

        def lookup(name, refresh=False):
            return (
                [{"id": name, "path": "/Applications/" + name + ".app"}]
                if name in ("飞书", "计算器", "b站", "浏览器", "录音机")
                else []
            )

        self.lookup = use(patch.object(apps, "lookup", side_effect=lookup))
        self.launch = use(patch.object(apps, "launch", return_value=True))
        use(patch("desktop_video.installed", return_value=None))
        self.search = use(
            patch.object(media, "open_search", return_value=("test-profile", 8, "B站", "黄山日出"))
        )
        self.select = use(patch.object(media, "select", return_value="已选择"))
        self.model = use(patch.object(bridge, "infer", side_effect=AssertionError("model invocation")))
        use(patch("subprocess.Popen", side_effect=AssertionError("real process")))

    def send(self, text):
        return bridge.handle(request(text))["choices"][0]["message"]

    def test_open(self):
        for t, app in [
            ("贾维斯，帮忙把飞书打开", "飞书"),
            ("麻烦把计算器打开一下", "计算器"),
            ("让 Codex 把地上打开", "b站"),
            ("帮我将浏览器调出来", "浏览器"),
            ("贾维斯打开飞书这个 App", "飞书"),
            ("请打开录音机", "录音机"),
        ]:
            self.launch.reset_mock()
            self.send(t)
            self.launch.assert_called_once()
            self.assertEqual(self.launch.call_args[0][0]["id"], app)
        self.model.assert_not_called()

    def test_dont_act(self):
        for t in [
            "别把飞书打开",
            "我说把飞书打开",
            "贾维斯，别把飞书打开",
            "把飞书和浏览器打开",
            "不要翻页",
            "向上向下翻页",
            "往下翻十页",
            "贾维斯向上滑六屏",
            "翻到第八个",
            "贾维斯，把这个文件打开",
            "在抖音搜小狗，别播放第二个",
            "在B站搜电影，播放第十个",
            "播放第二个",
            "第二个就好",
            "贾维斯，别往下滚动",
            "先别告诉我时间",
        ]:
            with self.subTest(t=t):
                self.assertFalse(steps(self.send(t)))
        for spy in (self.launch, self.search, self.select, self.model):
            spy.assert_not_called()

    def test_local_answers(self):
        with patch.object(routines, "datetime") as calendar:
            calendar.now.return_value = datetime(2026, 12, 21, 9, 7)
            for t, part in [
                ("贾维斯现在几点了", "09:07"),
                ("今天是星期几", "星期一"),
                ("告诉我今天几月几号", "12 月 21 日"),
                ("贾维斯，你能做什么", "把飞书打开"),
                ("有哪些口令", "往下翻两页"),
            ]:
                self.assertIn(part, self.send(t)["content"])
        self.assertEqual(daily.parse("贾维斯看看这页标题是什么"), ("title",))
        self.assertIsNone(daily.parse("让 Codex 总结页面"))
        self.model.assert_not_called()

    def test_paging_once(self):
        for t, chord, n in [
            ("贾维斯，再往下翻两页", "pagedown", 2),
            ("请向上滑3屏", "pageup", 3),
            ("帮我往下滚动五页", "pagedown", 5),
        ]:
            msg = self.send(t)
            self.assertEqual([s["text"] for s in steps(msg)], [chord] * n)
            follow = continuation(request(t), msg)
            for _ in range(2):
                self.assertFalse(steps(bridge.handle(follow)["choices"][0]["message"]))
        self.assertIn("1 到 5", self.send("往上翻六页")["content"])
        self.model.assert_not_called()

    def test_direct_keys_and_literal_text(self):
        for src, dest in [
            ("贾维斯，往下翻一页", "page down"),
            ("帮我往上滑一屏", "page up"),
            ("帮我切回上一个标签页", "press ctrl+shift+tab"),
            ("贾维斯切到下一个标签页", "press ctrl+tab"),
            ("回到最上面", "press primary+up"),
            ("翻到最底下", "press primary+down"),
        ]:
            self.assertEqual(voice.command(src), dest, src)
        for s in (
            "输入帮我把飞书打开",
            "输入往上翻一页",
            "不要往下翻一页",
            "向上滚动三页",
            "让 Codex 向下滚动",
            "打开飞书然后输入正文",
            "贾维斯关闭当前标签页",
        ):
            self.assertEqual(voice.command(s), s)
        self.assertEqual(recognizer.combine("方向是上", "往下翻两页"), "滚动方向未确认")
        self.assertEqual(recognizer.combine("往下", "请向上滚动"), "滚动方向未确认")
        self.assertEqual(recognizer.combine("向上", "往下滑一屏"), "滚动方向未确认")
        self.assertEqual(recognizer.combine("听不清", "向上翻三页"), "滚动方向未确认")
        self.assertEqual(recognizer.combine("贾维斯我不想搜", "在B站找猫"), "本机取消操作")
        self.assertEqual(self.send("输入帮我把飞书打开")["tool_calls"][0]["function"]["name"], "desktop")
        self.launch.assert_not_called()

    def test_video_context(self):
        for site in ("B站", "B 站", "B里B里", "地上", "哔哩哔哩"):
            txt = "贾维斯，帮忙在" + site + "搜一下黄山日出的视频，再放第二条"
            self.assertEqual(daily.parse(txt), ("video", "B站", "黄山日出", True, 2))
        self.assertEqual(daily.parse("在抖音搜地上的猫")[2], "地上的猫")
        self.send("在 B 站搜黄山日出")
        self.send("第二个就好")
        self.assertEqual(self.select.call_args[0][1], 2)
        self.send("第二个就好")
        self.send("在 B 站搜黄山日出")
        bridge.routines.search = (0, bridge.routines.search[1])
        self.send("第二个")
        self.send("在 B 站搜黄山日出")
        self.send("取消")
        self.send("第二个")
        self.select.assert_called_once()
        self.model.assert_not_called()

    def test_lookup_cooldown_across_restarts(self):
        from settings import Settings

        cfg = patch.object(bridge, "CONFIG", Settings(codex_enabled=True, codex_app_lookup=True))
        cfg.start()
        self.addCleanup(cfg.stop)
        self.model.side_effect = None
        self.model.return_value = ("NONE", [], dict(input_tokens=4, output_tokens=2))
        now = time.time()
        with patch.object(bridge.time, "time", return_value=now) as wall:

            def ask(app, after, n):
                bridge._recent.clear()
                bridge.routines = routines.Routines()
                wall.return_value = now + after
                self.send("贾维斯，打开" + app)
                self.assertEqual(self.model.call_count, n)

            ask("红松鼠", 0, 1)
            ask("绿松鼠", 30, 1)
            ask("绿松鼠", 50, 2)
            ask("红松鼠", 180, 2)
            ask("红松鼠", 599, 2)
            ask("红松鼠", 601, 3)
            ask("飞书", 605, 3)
        self.launch.assert_called_once()
        p = self.base / "lookup-cooldown.json"
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("松鼠", p.read_text())
        self.assertTrue(
            all(call[0][0] == "terra" and call[0][2] is None for call in self.model.call_args_list)
        )

    def test_lock_does_not_consume_cooldown(self):
        (self.base / "local-only-until").write_text(str(time.time() + 10))
        self.send("打开红松鼠")
        self.model.assert_not_called()
        self.assertFalse((self.base / "lookup-cooldown.json").exists())

    def test_no_extra_model_for_short_commands(self):
        engine = recognizer.Recognizer("dual", Mock(), voice.command)
        with patch.object(recognizer, "Recognizer") as cls:
            fast, full = Mock(), Mock()
            cls.side_effect = [fast, full]
            fast.raw_text.side_effect = [
                "请把飞书打开",
                "贾维斯往下翻两页",
                "现在几点",
                "贾维斯打开B站搜索猫咪视频",
            ]
            full.raw_text.return_value = "贾维斯打开B站搜索猫咪视频"
            for _ in range(3):
                engine.transcribe(b"", "zh")
            full.start.assert_not_called()
            full.raw_text.assert_not_called()
            engine.transcribe(b"", "zh")
            full.raw_text.assert_called_once()


class BrowserState(unittest.TestCase):
    session = ("profile", 10, "B站", "猫")

    def test_cannot_steal_focus_at_load_completion(self):
        events = []

        def call(profile, op, **kw):
            events.append(op)
            return [] if op == "tabs" else dict(tabId=10, url=daily.web_url("B站", "猫"))

        with (
            patch.object(media, "available", return_value="profile"),
            patch.object(media, "invoke", side_effect=call),
            patch.object(apps, "native", return_value={"bundle": "other"}),
            patch.object(apps, "lookup", return_value=[dict(id="com.google.Chrome")]),
            patch.object(apps, "launch", side_effect=lambda _: events.append("focus")),
        ):
            self.assertEqual(media.open_search("B站", "猫"), self.session)
            self.assertEqual(events, ["tabs", "focus", "open"])
            self.assertFalse(media.open_search("B站", "猫", cancelled=lambda: True))
            self.assertEqual(events, ["tabs", "focus", "open"])

    def test_wrong_page_and_cancellation(self):
        for frame in [
            None,
            dict(text="请先登录"),
            dict(text="请完成安全验证"),
            dict(text="没有找到相关结果"),
            dict(viewport=dict(scrollY=205)),
        ]:
            with (
                patch.object(media, "snapshot", return_value=frame) as snap,
                patch.object(media, "invoke") as mutation,
                patch.object(media.time, "sleep") as wait,
            ):
                self.assertNotIn("已打开", media.select(self.session, 1, lambda: False))
                mutation.assert_not_called()
                snap.assert_called_once()
                wait.assert_not_called()
        with patch.object(media, "snapshot") as snap:
            self.assertEqual(media.select(self.session, 1, lambda: True), "已停止。")
            snap.assert_not_called()

    def test_changed_focus_blocks_click(self):
        tab = dict(tabId=10, active=True, url=daily.web_url("B站", "猫"))
        with (
            patch.object(media, "snapshot", return_value=dict(text="结果")),
            patch.object(media, "cards", return_value=[{"ref": "cp-test"}]),
            patch.object(media, "invoke", return_value=[tab]) as call,
            patch.object(apps, "native", return_value={"bundle": "other"}),
        ):
            self.assertIn("切换", media.select(self.session, 1, lambda: False))
            call.assert_called_once_with("profile", "tabs")

    def test_pause(self):
        with (
            patch.object(media, "CLI") as cli,
            patch.object(media, "cli", return_value={"paused": True, "profiles": []}),
            patch.object(daily, "browse") as openurl,
        ):
            cli.is_file.return_value = True
            with self.assertRaises(ValueError):
                media.open_search("B站", "猫")
            openurl.assert_not_called()


if __name__ == "__main__":
    unittest.main()
