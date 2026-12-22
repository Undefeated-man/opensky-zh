"""One command at a time. No history lookup, contact store or screen uploads."""

import hashlib
import re
import subprocess
import time
from datetime import datetime

import app_index as apps
import daily
import desktop_video
import media
import vision
from settings import CONFIG

WAIT = dict(action="wait", effect="none")


def press(key, effect="none"):
    return dict(action="press", text=key, effect=effect)


def enter(text):
    return dict(action="type", text=text, effect="none")


def fingerprint(text):
    return hashlib.sha256(text.encode()).digest()


def calendar_reply(kind):
    now = datetime.now()
    day = "星期" + "一二三四五六日"[now.weekday()]
    if kind == "time":
        return f"现在是 {now:%H:%M}。"
    if kind == "day":
        return f"今天是{day}。"
    return f"今天是 {now.year} 年 {now.month} 月 {now.day} 日，{day}。"


class Routines:
    def __init__(self):
        self.next = None
        self.message = None
        self.search = None

    def expire(self):
        for name in ("next", "message", "search"):
            val = getattr(self, name)
            if val and val[0] < time.monotonic():
                setattr(self, name, None)

    def process(self, text, image, prior, body, respond, cancelled, mac_step, log, miss):
        self.expire()
        start = time.monotonic()
        call = body["messages"][-2].get("tool_call_id") if prior else None

        def reply(label, note="", steps=None, state=None):
            if cancelled():
                steps, note, state = None, "已停止。", None
            if steps and not body.get("tools"):
                steps, note, state = None, "当前客户端不能操作这个窗口。", None
            r = respond(note, steps)
            if steps:
                cid = r["choices"][0]["message"]["tool_calls"][0]["id"]
                self.next = (time.monotonic() + 35, cid, fingerprint(text), len(prior) + 1, steps, state)
            log("local", label, dict(input_tokens=0, cached_input_tokens=0, output_tokens=0), start)
            return r

        def stop(reason="当前画面无法核对，已停止。"):
            return reply("paused", reason)

        state = None
        if prior:
            if not self.next or self.next[1] != call:
                if daily.parse(text):
                    return stop("本机操作已结束，没有重复执行。")
                return
            _, _, digest, count, steps, state = self.next
            self.next = None
            if (
                fingerprint(text) != digest
                or count != len(prior)
                or count > 10
                or steps != prior[-1]["steps"]
                or re.search(
                    "failed|blocked|cancel|error|denied|paused|拒绝|取消|失败|停止|暂停",
                    prior[-1]["status"],
                    re.I,
                )
            ):
                return stop("操作中断，没有继续。")
            if not state:
                return reply("done", "本机指令已执行。")
            task = state[0]
        else:
            self.next = None
            task = daily.parse(text)
            if not task or task[0] != "confirm":
                self.message = None
            if not task or task[0] not in ("pick", "video"):
                self.search = None
            if not task:
                return
        if cancelled():
            return stop("已停止。")
        kind = task[0]
        if kind == "invalid":
            return stop(task[1])
        if kind == "help":
            return reply(
                "help",
                "试试“把飞书打开”“往下翻两页”“这页的标题是什么”或“在 B 站搜猫咪视频”。搜完可以接着说“第二个”。",
            )
        if kind == "key":
            return reply("shortcut", steps=[mac_step(task[1])])
        if kind == "pages":
            if task[1] not in ("pageup", "pagedown") or not 2 <= task[2] <= 5:
                return stop()
            return reply("paging", steps=[press(task[1]) for _ in range(task[2])])
        if kind == "clock":
            return reply("clock", calendar_reply(task[1]))
        if kind == "title":
            title = vision.heading(image)
            return reply(
                "title" if title else "no_title",
                "标题是「" + title + "」。" if title else "本机没读清标题，请把标题移到画面上方。",
            )
        if kind == "app":
            name = task[1]
            matches = apps.lookup(name, refresh=True)
            if not matches and name in ("浏览器", "chrome"):
                return stop("本机没有找到对应的浏览器，请检查默认浏览器或 Chrome 的安装位置。")
            if not matches:
                site = daily.SITES.get(name)
                if site in desktop_video.HOME:
                    try:
                        item = desktop_video.installed(site)
                    except desktop_video.Stopped as ex:
                        return stop(str(ex))
                    if not item:
                        if cancelled() or not desktop_video.open_url(desktop_video.HOME[site]):
                            return stop("未能打开网站。")
                        return reply("app_web", "没有找到客户端，已请求打开" + site + "网页。")
                    matches = [item]
            if not matches:
                return miss(name)
            if len(matches) > 1:
                return stop("有同名软件，请说完整名称。")
            if cancelled() or not apps.launch(matches[0]):
                return stop("本机启动失败，请检查应用。")
            return reply("app", "已请求打开" + apps.Path(matches[0]["path"]).stem + "。")
        if kind == "player":
            info = vision.frame(image, vision.BROWSERS | vision.PLAYER)
            if not info:
                return stop("请先把视频播放器放到前台。")
            a, rows = info
            if a["bundle"] in vision.BROWSERS and (
                not any(vision.site_ok(rows, s) for s in ["B站", "抖音"])
                or not re.search(r"\d{1,2}[:：]\d{2}\s*[/／]\s*\d{1,2}[:：]\d{2}", vision.words(rows))
            ):
                return stop("没有认出正在播放的视频。")
            if vision.obstructed(rows):
                return stop()
            cmd = task[1]
            key = (
                "escape"
                if cmd.startswith("退出")
                else "right"
                if "快进" in cmd
                else "left"
                if "后退" in cmd
                else "f"
                if "全屏" in cmd
                else "m"
                if "静音" in cmd
                else "space"
            )
            return reply("player", steps=[press(key)])
        if kind in ("video", "pick"):
            if kind == "pick":
                if not self.search:
                    return stop("没有可选的搜索结果。可以说“在 B 站搜猫咪视频”。")
                _, session = self.search
                rank = task[1]
                if isinstance(session, desktop_video.Results):
                    self.search = None
                    try:
                        return reply("desktop_pick", desktop_video.pick(session, rank, cancelled))
                    except desktop_video.Stopped as ex:
                        return stop(str(ex))
            else:
                site, q, play, rank = task[1:]
                self.search = None
                if site not in ("B站", "抖音"):
                    if not daily.browse(site, q):
                        return stop("搜索页未能打开。")
                    return reply("search", "已请求在" + site + "搜索「" + q + "」。")
                try:
                    item = desktop_video.installed(site)
                    if item:
                        note, session = desktop_video.search(
                            site, item, q, rank if play else 0, cancelled
                        )
                        if session and not cancelled():
                            self.search = (time.monotonic() + CONFIG.video_followup_seconds, session)
                        return reply("desktop_play" if play else "desktop_search", note)
                except desktop_video.Stopped as ex:
                    return stop(str(ex))
                try:
                    session = media.open_search(site, q, cancelled=cancelled)
                except (ValueError, OSError, subprocess.SubprocessError):
                    return stop("Chrome 随行未确认搜索页，已停止。")
                if session is False:
                    return stop("浏览器不可用。")
                if session is None:
                    return reply("search_web", "已请求用浏览器搜索，Chrome 随行未连接，请手动点选视频。")
                self.search = (time.monotonic() + CONFIG.video_followup_seconds, session)
                if not play:
                    return reply(
                        "search",
                        "已在"
                        + site
                        + "搜索「"
                        + q
                        + f"」。{CONFIG.video_followup_seconds} 秒内可以直接说“第二个”。",
                    )
            self.search = None
            return reply("video_select", media.select(session, rank, cancelled))
        if kind not in ("message", "confirm"):
            return stop()
        if not CONFIG.experimental_messages:
            return stop("未开启实验性消息功能。")
        if kind == "confirm":
            if not self.message:
                return stop("没有待发送的消息。")
            _, task = self.message
            self.message = None
            state = (task, "approved")
        _, channel, name, bodytext = task
        bundle = daily.CHANNELS[channel]

        def preview(manual=False):
            self.message = (time.monotonic() + 45, task)
            lead = "请先选对聊天并点空白输入框。" if manual else "请核对聊天和空白输入框。"
            return reply(
                "message_preview",
                channel
                + " · "
                + name
                + "「"
                + bodytext
                + "」。"
                + lead
                + "45 秒内说“确认发送”，或说“取消”。",
            )

        if not state:
            hits = [r for r in apps.lookup(channel, refresh=True) if r["id"] == bundle]
            if len(hits) != 1:
                return stop("没找到对应的聊天软件。")
            if not apps.launch(hits[0]):
                return stop("无法打开聊天软件。")
            if not body.get("tools"):
                return preview(True)
            # Never use the pre-launch screenshot to target a contact or a message.
            return reply("open_chat", steps=[WAIT], state=(task, "start", 0))
        phase = state[1]
        if phase == "sent":
            return reply("send_requested", "已执行发送按键，请以聊天窗口显示为准。")
        info = vision.frame(image, {bundle})
        if not info:
            if phase == "start" and state[2] < 2:
                return reply("waiting_chat", steps=[WAIT], state=(task, "start", state[2] + 1))
            return stop("前台窗口不匹配，未发送。")
        a, rows = info
        if vision.obstructed(rows):
            return stop("需要先处理登录或验证，未发送。")
        is_target = vision.header(rows, name)
        if phase == "start":
            if is_target:
                return preview()
            # Search only from the verified app. Never use Enter to pick the top result.
            return reply(
                "find_contact",
                steps=[press("primary+f" if channel == "微信" else "primary+k"), WAIT],
                state=(task, "searching"),
            )
        if phase == "searching":
            fields = [
                r
                for r in rows
                if r[2] < 390
                and re.match(r"^(?:搜索|查找|搜一搜|快速切换|Search|Quick Switch)", r[0], re.I)
            ]
            if not fields:
                return preview(True)
            return reply("query_contact", steps=[enter(name), WAIT], state=(task, "results"))
        if phase == "results":
            found = vision.contact(rows, name)
            if not found:
                return preview(True)
            return reply("select_contact", steps=[vision.click(a, found), WAIT], state=(task, "chat"))
        if phase == "chat":
            return preview(not is_target)
        if not is_target:
            return stop("未能核对当前聊天标题，未发送。")
        if phase == "approved":
            # The user has checked the exact transcript and chosen an empty input.
            # Don't write over visible text. No automatic retries or fallback to a model.
            if any(
                x > 245
                and y > 815
                and re.search(r"[一-龥A-Za-z0-9]", s)
                and not re.fullmatch(
                    r"发送(?:\(S\)|（S）)?|Send|输入消息|输入文字|输入信息|发消息|给.+发消息|Message.*",
                    s,
                )
                for s, x, y, w, h, c in rows
            ):
                return stop("输入区可能有草稿，未写入、未发送。")
            return reply("draft", steps=[enter(bodytext), WAIT], state=(task, "verify", a))
        if phase == "verify":
            if state[2] != a or not vision.draft(rows, bodytext):
                return stop("无法核对草稿，未按发送键。请检查输入框。")
            # Opensky must still present its native side-effect review.
            return reply("review_send", steps=[press("enter", "send")], state=(task, "sent"))
        return stop()
