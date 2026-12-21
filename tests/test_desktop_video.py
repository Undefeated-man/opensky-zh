"""Native-first routing and visible selection. No live app, browser or model calls."""

import tempfile
import unittest
from contextlib import ExitStack, nullcontext
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from test_routes import request

import bridge
import desktop_video as v
import media


def sample():
    def item(i, kind, title, duration="", x=300, y=180):
        return dict(i=i, kind=kind, title=title, duration=duration, x=x, y=y, w=205, h=222)

    # Unordered, with a photo post and a promotion ahead of the actual videos.
    items = [
        item(0, "field", "猫咪"),
        item(1, "submit", "搜索"),
        item(2, "filter", "视频"),
        item(3, "card", "01:12 123 第二条", "01:12", 780, 180),
        item(4, "card", "推广", "01:45", 100),
        item(5, "card", "图集", "00:00", 325),
        item(6, "card", "00:20 12万 第一条", "00:20", 550, 182),
        item(7, "card", "第三条", "10:20", 330, 412),
    ]
    return dict(
        pid=456,
        win=[0, 45, 1430, 800],
        tabs=["综合", "视频", "用户", "筛选"],
        g=3,
        items=items,
        editing=False,
        player=False,
        titles=[],
        clock=[],
    )


def session(s, site=v.DOUYIN):
    return v.Results(site, "猫咪", s["pid"], tuple(s["win"]), tuple(map(v.identity, v.cards(s))))


class DesktopRouting(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        use = stack.enter_context
        use(patch.object(bridge, "BASE", Path(use(tempfile.TemporaryDirectory()))))
        use(patch.object(bridge, "routines", bridge.Routines()))
        bridge.clear_question()
        self.model = use(patch.object(bridge, "infer", side_effect=AssertionError("model")))
        self.catalog = use(patch.object(v, "installed", return_value={"id": "local"}))
        self.search = use(patch.object(v, "search", return_value=("就绪", session(sample()))))
        self.pick = use(patch.object(v, "pick", return_value="第二条"))
        self.web = use(patch.object(media, "open_search", return_value=("profile", 42, "B站", "猫咪")))
        self.web_pick = use(patch.object(media, "select", return_value="网页"))
        use(patch("subprocess.Popen", side_effect=AssertionError("unexpected shell")))

    def say(self, text):
        return bridge.handle(request(text))["choices"][0]["message"]["content"]

    def test_client_then_one_pick(self):
        self.assertEqual(self.say("贾维斯，帮我在抖音搜索猫咪的视频"), "就绪")
        self.assertEqual(self.say("第二个就好"), "第二条")
        self.assertIn("没有可选", self.say("第二个就好"))
        self.pick.assert_called_once()
        self.assertEqual(self.pick.call_args[0][1], 2)
        self.web.assert_not_called()
        self.web_pick.assert_not_called()
        self.model.assert_not_called()

    def test_direct_and_expiry(self):
        self.say("在地上搜猫咪视频，然后放第二条")
        self.assertEqual(self.search.call_args[0][0:4], ("B站", {"id": "local"}, "猫咪", 2))
        self.say("在抖音搜猫咪视频")
        bridge.routines.search = (0, bridge.routines.search[1])
        self.assertIn("没有可选", self.say("第二个就好"))
        self.pick.assert_not_called()
        self.web.assert_not_called()

    def test_present_but_failed_never_opens_web(self):
        for error in (v.Stopped("客户端需要授权"), OSError("lost connection"), ValueError("stale")):
            self.search.side_effect = error
            self.say("贾维斯，在B站搜猫咪视频并播放")
            self.assertIsNone(bridge.routines.search)
        self.catalog.side_effect = v.Stopped("客户端冲突")
        self.say("让 Codex 在抖音搜索猫咪的视频")
        self.web.assert_not_called()
        self.model.assert_not_called()

    def test_missing_client_uses_previous_browser_path(self):
        self.catalog.return_value = None
        self.say("在B站搜索猫咪视频")
        self.assertEqual(self.say("第二个就好"), "网页")
        self.web.assert_called_once()
        self.search.assert_not_called()
        self.model.assert_not_called()

    def test_missing_plain_open_only_uses_homepage(self):
        self.catalog.return_value = None
        with (
            patch.object(v.apps, "lookup", return_value=[]),
            patch.object(v, "open_url", return_value=True) as op,
        ):
            self.say("贾维斯，打开地上")
            op.assert_called_once_with(v.HOME[v.BILI])
        self.model.assert_not_called()

    def test_replaced_search_and_intervening_command(self):
        self.say("在抖音搜猫咪视频")
        self.say("今天星期几")
        self.say("第二个就好")
        self.pick.assert_not_called()
        self.say("在抖音搜猫咪视频")
        self.pick.side_effect = v.Stopped("窗口已变化")
        self.assertIn("已变化", self.say("第二个就好"))
        self.assertIn("没有可选", self.say("第二个就好"))
        self.web_pick.assert_not_called()


class VisibleCards(unittest.TestCase):
    def test_sort_and_identity(self):
        s = sample()
        self.assertEqual([x["i"] for x in v.cards(s)], [6, 3, 7])
        before = session(s)
        s["items"][3]["title"] = "01:12 125 第二条"
        self.assertEqual(before, session(s))
        s["items"][3]["title"] = "01:12 125 已换片"
        self.assertNotEqual(before, session(s))

    def test_switch_or_reorder_no_click(self):
        state = sample()
        prior = session(state)
        for change in [
            "pid",
            "win",
            "query",
            "rank",
            "viewport",
            "suggestions",
            "editing",
            "player",
            "missing",
        ]:
            s = deepcopy(state)
            if change == "pid":
                s["pid"] += 1
            if change == "win":
                s["win"][0] += 20
            if change == "query":
                s["items"][0]["title"] = "流星"
            if change == "rank":
                s["items"][3]["title"] = "新视频"
            if change == "viewport":
                s["items"][6]["y"] -= 11
            if change == "suggestions":
                s["tabs"].insert(0, "视频")
            if change == "editing":
                s["editing"] = True
            if change == "player":
                s["player"] = True
            if change == "missing":
                s["items"] = s["items"][:-2]
            call = Mock(return_value=s)
            with self.subTest(change=change), patch.object(v, "connect", return_value=nullcontext(call)):
                with self.assertRaises(v.Stopped):
                    v.pick(prior, 2, lambda: False)
                call.assert_called_once_with("read")

    def test_early_blank_ax_tree_and_second(self):
        s = sample()
        call = Mock(
            side_effect=[
                dict(s, items=[]),
                s,
                {"ok": True},
                dict(s, player=True, clock=["00:00", "01:12"]),
            ]
        )
        with patch.object(v, "connect", return_value=nullcontext(call)), patch.object(v.time, "sleep"):
            self.assertIn("第2个", v.pick(session(s), 2, lambda: False))
        self.assertEqual(call.call_args_list[2].kwargs, dict(g=3, i=3, q="猫咪"))

    def test_no_reclick_on_wrong_overlay(self):
        s = sample()
        call = Mock(return_value=dict(s, player=True, clock=["00:00", "02:33"]))
        with patch.object(v.time, "monotonic", side_effect=[0, 0.5, 3]), patch.object(v.time, "sleep"):
            self.assertIn("未能核对", v.choose(call, v.DOUYIN, "猫咪", 2, s, v.cards(s)))
        self.assertEqual([c.args[0] for c in call.call_args_list], ["card", "read"])

    def test_wait_for_visible_douyin_category(self):
        s = sample()
        covered = dict(s, tabs=["视频"] + s["tabs"])
        call = Mock(side_effect=[covered, {"ok": True}, covered, s, s])
        with patch.object(v.time, "sleep"):
            result = v.wait_results(call, v.DOUYIN, "猫咪", ())
        self.assertEqual(result[0], s)
        self.assertEqual(
            [c.args[0] for c in call.call_args_list], ["read", "filter", "read", "read", "read"]
        )

    def test_bili_must_match_title(self):
        s = dict(sample(), player=True, titles=["第三条"])
        self.assertTrue(v.selected(v.BILI, s, v.cards(s)[2]))
        self.assertFalse(v.selected(v.BILI, s, v.cards(s)[0]))

    def test_cancel_before_activation(self):
        with patch.object(v, "open_url") as op:
            with self.assertRaises(v.Stopped):
                v.activate(v.BILI, {}, "猫咪", lambda: True)
            op.assert_not_called()

    def test_bili_search_quoted_and_bound_to_client(self):
        with (
            patch.object(v, "open_url", return_value=True) as op,
            patch.object(v.apps, "native", return_value={"bundle": v.IDS[v.BILI]}),
        ):
            v.activate(v.BILI, {}, "猫&狗 电影", lambda: False)
            op.assert_called_once_with(
                "bilibili://search?keyword=%E7%8C%AB%26%E7%8B%97%20%E7%94%B5%E5%BD%B1", v.IDS[v.BILI]
            )
