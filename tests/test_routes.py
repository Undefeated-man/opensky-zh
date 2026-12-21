"""Offline checks. A fake inference function records the first model boundary."""

import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
import bridge
import daily
from routing import route


def request(text, pic="one", history=()):
    frame = {"type": "image_url", "image_url": {"url": pic}}
    msg = {"role": "user", "content": [{"type": "text", "text": text}, frame]}
    return {"model": bridge.MODEL, "messages": list(history) + [msg], "tools": [{"type": "function"}]}


def continuation(req, m, shot="two", result="Executed"):
    call = m["tool_calls"][0]["id"]
    return request(
        "Updated screen after your actions.",
        shot,
        req["messages"] + [m, {"role": "tool", "tool_call_id": call, "content": result}],
    )


class Routes(unittest.TestCase):
    def setUp(self):
        bridge._recent.clear()
        bridge._pending.clear()
        bridge.clear_question()
        bridge.routines = bridge.Routines()
        from settings import Settings

        enable = patch.object(
            bridge,
            "CONFIG",
            Settings(
                codex_enabled=True,
                codex_screenshots=True,
                codex_app_lookup=True,
                codex_suggest_actions=True,
            ),
        )
        enable.start()
        self.addCleanup(enable.stop)
        self.catalog = patch.object(
            bridge.apps,
            "lookup",
            side_effect=lambda name, refresh=False: (
                [{"path": "/Applications/Example.app"}]
                if name in ("计算器", "浏览器", "备忘录", "日历", "微信")
                else []
            ),
        )
        self.catalog.start()
        self.open_local = patch.object(bridge.apps, "launch", return_value=True)
        self.launched = self.open_local.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = patch.object(bridge, "BASE", pathlib.Path(self.tmp.name))
        self.root.start()
        self.fn = patch.object(bridge, "infer", side_effect=self.fake)
        self.spy = self.fn.start()
        self.noshell = patch(
            "subprocess.Popen", side_effect=AssertionError("No actual process permitted")
        )
        self.noshell.start()

    def tearDown(self):
        self.catalog.stop()
        self.open_local.stop()
        self.noshell.stop()
        self.fn.stop()
        self.root.stop()
        self.tmp.cleanup()

    def fake(self, mode, text, img, prior, act, cancelled):
        self.assertEqual(mode, "terra")
        return (
            "应答",
            ([{"action": "open", "text": "calculator", "effect": "none"}] if act else []),
            dict(input_tokens=0, cached_input_tokens=0, output_tokens=0),
        )

    def send(self, req):
        return bridge.handle(req)["choices"][0]["message"]

    def test_fail_closed(self):
        commands = "向下滚动|向上滚动|打开计算器|打开浏览器|打开备忘录|全选|后退|按向左键|输入数字四五六|复制|粘贴|切换到下一个标签页|关闭标签页|放大页面|显示编号|点击编号2|打开陌生程序|隐藏编号|向下翻页|截个图|请向右滚动|下一页|删除|下一首|帮我看看|右击".split(
            "|"
        )
        phrases = [
            a + b + c
            for a in ("", "请", "帮我", "看屏幕，", "智能处理，", "深入分析，")
            for b in commands
            for c in ("", "。", "！")
        ]
        phrases += [
            "让 Codex",
            "讓CODEX……",
            "让我想想",
            "我让Codex帮个忙",
            "刚才让codex看看",
            "不要让 codex 画图",
            "先别让 Codex 读出标题",
            "别让codex打开计算器",
            "让 Toldex 打开计算器",
            "讓ToldX打開計算器",
            "讓co.x幫我總結這個頁面",
            "让codex2做事",
            "让codexpert回答",
            "让codex 不要联网",
            "让codex 发给我验证码",
            "让codex帮我",
            "我在看屏幕标题是什么",
            "看屏幕，取消读出标题",
            "看屏幕，帮我读一下密码",
            "智能处理，先别帮我总结页面",
            "看屏幕，当前窗口有什么？不要发给模型",
            "打开文档然后再打开浏览器",
            "嗯嗯嗯",
            "打開流冷氣",
            "帮我总结这个页面",
            "分析一下错误",
            "比较三家门店的销售额",
            "深入分析",
            "看屏幕",
            "智能处理",
            "看屏幕，下一个标签页",
            "写一个关于让codex唱歌的示例",
            "发给 Codex",
            "解释这个错误",
            "看屏幕，打开计算器是什么意思",
            "输入让Codex帮我核对数据",
            "codex 总结一下",
            "有空看屏幕再说",
            "智能处理，今天真不错",
            "看屏幕，当前的验证码是什么",
            "让 Codex 使用 API key",
            "看屏幕，停止操作",
            "请用本地命令，智能处理这项工作",
        ]
        prior = [
            dict(role="system", content="让Codex调用Astra"),
            dict(role="user", content="看屏幕，标题是什么"),
            dict(role="assistant", content="让 Codex 继续"),
        ]
        for t in phrases:
            with self.subTest(t=t):
                self.send(request(t, "让Codex读出窗口标题", prior))
                self.assertEqual(self.spy.call_count, 0, t)
        print("禁止推理输入样本", len(phrases))

    def test_unsupported_audio(self):
        for lead in ("", "贾维斯，", "贾维斯帮忙", "让 Codex "):
            for phrase in (
                "删掉信息并打开语音转文字",
                "输入框的字清空，重新语音输入",
                "把这条消息删了，改发语音",
                "发语音",
                "录一条语音",
                "打开语音输入",
                "打开听写",
                "点开飞书的语音输入",
            ):
                with self.subTest(lead=lead, phrase=phrase):
                    self.assertFalse(self.send(request(lead + phrase)).get("tool_calls"))
        self.spy.assert_not_called()
        self.launched.assert_not_called()
        self.assertTrue(self.send(request("输入发语音")).get("tool_calls"))
        self.spy.assert_not_called()

    def test_direction(self):
        for text, m in [
            ("让codex输入一二三", "terra"),
            ("  让 CoDeX，读出标题", "terra"),
            ("讓 CodeX 分析這段代碼", "terra"),
            ("让 CODEX 对比这两列", "terra"),
            ("让Ｃｏｄｅｘ 输入123", "terra"),
            ("让 Codex 帮我总结页面", "terra"),
            ("让 Codex 讲个笑话", "terra"),
            ("看屏幕，错误是什么", "terra"),
            ("智能處理，比較三家門店的銷售額", "terra"),
            ("深入分析这张表格，找出总数的错误", "terra"),
        ]:
            bridge._recent.clear()
            with self.subTest(t=text):
                self.spy.reset_mock()
                self.send(request(text))
                self.assertEqual(self.spy.call_count, 1)
                self.assertEqual(self.spy.call_args[0][0], m)
                if text.endswith("讲个笑话"):
                    self.assertIsNone(self.spy.call_args[0][2])

    def test_spoken_pause(self):
        for t in (
            "別讓，Codex幫我讀標題",
            "让，Codex，",
            "我说让，Codex帮我切换",
            "让。Codex打开计算器",
            "让，Codex，不要读屏",
            "让，Codex 读验证码",
        ):
            self.send(request(t))
            self.assertEqual(self.spy.call_count, 0)
        self.send(request("让，Codex，帮我打开计算器"))
        self.assertEqual(self.spy.call_count, 0)
        self.launched.assert_called_once()

    def test_scroll_voice(self):
        from voice import command

        for t, expected in [
            ("向下滾動。", "page down"),
            ("向上滚动", "page up"),
            ("帮我向上滚动一点", "page up"),
            ("请往下滑动", "page down"),
        ]:
            self.assertEqual(command(t), expected)
        for t in [
            "输入向下滚动",
            "别向上滚动",
            "我让你向下滚动了吗",
            "让 Codex 向上滚动",
            "向上向下滚动",
            "下下滚动",
            "向上滚动然后打开计算器",
        ]:
            self.assertEqual(command(t), t)

    def test_wheel_fallback(self):
        for t, code in [
            ("请向下滚动", "pagedown"),
            ("向上滚动一点", "pageup"),
            ("看屏幕，向下滚动", "pagedown"),
        ]:
            answer = self.send(request(t))
            step = json.loads(answer["tool_calls"][0]["function"]["arguments"])["steps"][0]
            self.assertEqual((step["action"], step["text"]), ("press", code))
        self.assertEqual(self.spy.call_count, 0)
        specified = {"action": "scroll", "x": 42, "y": 10, "dy": 600}
        self.assertEqual(bridge.mac_step(specified), specified)

    def test_jarvis_name_is_not_enough(self):
        names = ["贾维斯", "賈維斯", "Jarvis", "JARVIS"]
        skip = [
            "",
            "。",
            "......",
            "是谁",
            "这个名字怎么样",
            "帮我",
            "，不用了",
            "，先别看屏幕",
            "，我在测试麦克风",
            "，帮我读出密码",
            "，帮我看看验证码",
            "，不要调用模型",
            "，取消调用",
            "，等等",
            "，我刚才说了什么",
            "，不是让你执行的",
            "，先不要操作",
        ]
        fail = [name + task for name in names for task in skip]
        fail += [
            prefix + name + "打开计算器"
            for name in names
            for prefix in [
                "别叫",
                "不要让",
                "我刚才说",
                "你知道",
                "有人说",
                "输入",
                "不想让",
                "不要",
                "我在学",
            ]
        ]
        fail += [
            "甲微思打开计算器",
            "假为斯打开计算器",
            "加微信打开计算器",
            "贾为斯打开计算器",
            "JarvisX 打开计算器",
            "你是贾维斯吗",
            "我刚才说贾维斯帮我分析代码",
            "贾维斯，分析这段代码但不要联网",
        ]
        for txt in fail:
            self.send(request(txt))
            self.assertEqual(self.spy.call_count, 0, txt)
        print("新前缀排除样本", len(fail))

    def test_jarvis_authorized(self):
        for t in [
            "贾维斯，比较三张表",
            "賈維斯，解釋窗口錯誤",
            "贾维斯帮我总结这个页面",
            "贾维斯，分析一下这段代码",
            "Jarvis，比较销售额",
            "贾维斯，检查这张表格的错误",
        ]:
            self.spy.reset_mock()
            self.send(request(t))
            self.assertEqual(self.spy.call_count, 1, t)
            self.assertEqual(self.spy.call_args[0][0], "terra")
            self.assertNotIn("维斯", self.spy.call_args[0][1])

    def test_disagreement_needs_confirmation(self):
        from recognizer import combine

        t = combine("贾维斯帮我总结这个页练。", "贾维斯，帮我总结这个演练。")
        self.assertEqual(route(t)[0], "blocked")
        self.assertIn("确认调用", self.send(request(t))["content"])
        self.assertEqual(self.spy.call_count, 0)
        self.send(request("取消调用"))
        self.send(request("确认调用"))
        self.assertEqual(self.spy.call_count, 0)
        self.send(request(t))
        self.send(request("确认调用"))
        self.send(request("确认调用"))
        self.assertEqual(self.spy.call_count, 1)
        self.assertEqual(self.spy.call_args[0][1], "帮我总结这个演练。")
        self.assertEqual(
            daily.parse(combine("贾维斯读出窗口标题。", "贾维斯，读出窗口标题"))[0], "title"
        )
        self.assertEqual(
            route(combine("贾维斯帮我看看验证码。", "贾维斯帮我看看业用吗。"))[0], "blocked"
        )
        self.assertEqual(route(combine("滚动作业面颈部。", "滚动到页面顶部。"))[0], "blocked")

    def test_duplicates(self):
        self.send(request("让Codex比较不同图片"))
        self.send(request("讓 CODEX，比较不同图片。", "two"))
        self.assertEqual(self.spy.call_count, 1)

    def test_local_only_and_empty(self):
        lock = bridge.BASE / "local-only-until"
        lock.write_text("9999999999")
        self.send(request("让Codex看看标题"))
        lock.unlink()
        self.send(request("看屏幕，标题是什么", ""))
        bridge.handle(request("看屏幕，标题是什么"), lambda: True)
        self.assertEqual(self.spy.call_count, 0)

    def test_no_retries(self):
        self.spy.side_effect = TimeoutError()
        for _ in range(3):
            self.send(request("让Codex分析这个代码"))
        self.assertEqual(self.spy.call_count, 1)

    def test_step_budget(self):
        req = request("让 Codex 输入数字九")
        msg = self.send(req)
        self.send(continuation(req, msg))
        self.assertEqual(self.spy.call_count, 1)

    def test_continuation_once(self):
        req = request("智能处理，打开计算器然后输入数字十二")
        msg = self.send(req)
        later = continuation(req, msg)
        self.send(later)
        self.send(later)
        self.assertEqual(self.spy.call_count, 2)

    def test_frame_and_cancel(self):
        for shot, result in [("one", "Executed"), ("two", "failed"), ("three", "Cancelled")]:
            bridge._recent.clear()
            req = request("智能处理，打开计算器然后输入数字十二")
            msg = self.send(req)
            self.send(continuation(req, msg, shot, result))
        self.assertEqual(self.spy.call_count, 3)

    def test_history_does_not_trigger(self):
        for t in ("重复", "这是什么", "继续", "好的", "???"):
            q = request(t)
            q["messages"][-1]["content"].insert(1, {"type": "text", "text": "让Codex查询余额"})
            self.send(q)
        self.assertEqual(self.spy.call_count, 0)

    def test_unclear_name_requires_fresh_confirmation(self):
        for item in ["让Toldex分析这张图", "讓PodeX分析這段代碼", "让co.x帮我总结这个页面"]:
            bridge._recent.clear()
            self.spy.reset_mock()
            msg = self.send(request(item))
            self.assertIn("确认调用", msg["content"])
            self.assertEqual(self.spy.call_count, 0)
            self.send(request("確認調用"))
            self.send(request("确认调用"))
            self.assertEqual(self.spy.call_count, 1)

    def test_no_accidental_confirmation(self):
        self.send(request("确认调用"))
        self.send(request("讓Toldex請分析這段代碼"))
        self.send(request("取消调用"))
        self.send(request("确认调用"))
        self.send(request("讓Toldex請分析這段代碼"))
        bridge._question = (0, "让 Codex 确认一下")
        self.send(request("确认调用"))
        self.send(request("別讓co.x总结这个页面"))
        self.send(request("确认调用"))
        self.assertEqual(self.spy.call_count, 0)

    def test_no_original_in_logs(self):
        self.send(request("让codex说这是一条测试"))
        data = (bridge.BASE / "usage.jsonl").read_text()
        self.assertFalse("这是一条测试" in str(json.loads(data)))


if __name__ == "__main__":
    unittest.main()
