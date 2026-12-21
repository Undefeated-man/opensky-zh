"""Short-lived local control of two video clients. Only a missing client permits web fallback."""

import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import app_index as apps
from settings import CONFIG, LAUNCHER_NAME, STATE

BILI = "B站"
DOUYIN = "抖音"
IDS = {BILI: "tv.danmaku.bilianime", DOUYIN: "com.bytedance.douyin.desktop"}
NAMES = {BILI: "哔哩哔哩", DOUYIN: "抖音"}
HOME = {BILI: "https://www.bilibili.com/", DOUYIN: "https://www.douyin.com/"}
LAUNCHER = Path.home() / "Applications" / LAUNCHER_NAME
ROOT = Path.home() / STATE
EXCLUDE = re.compile("广告|推广|付费|试看|会员专享|直播间|立即购买|立即下载|购物车|去下单|赞助|充电专属")
ERRORS = {
    "access": "请在辅助功能里开启「Opensky 中文启动器」。",
    "focus": "视频客户端不在前台，已停止。",
    "window": "窗口已变化，请重新搜索。",
    "small": "请先放大视频窗口。",
    "dialog": "客户端提示登录、验证或没有结果，已停止。",
    "covered": "控件被遮挡，已停止。",
    "editor": "未能核对抖音搜索框，已停止。",
    "stale": "搜索结果已变化，请重新搜索。",
}


class Stopped(ValueError):
    pass


@dataclass(frozen=True)
class Results:
    site: str
    query: str
    pid: int
    window: tuple
    cards: tuple


def installed(site):
    hits = apps.lookup(site, refresh=True)
    verified = [item for item in hits if item["id"] == IDS[site] and apps.allowed(Path(item["path"]))]
    if len(verified) == 1:
        return verified[0]
    if hits or any((p / (NAMES[site] + ".app")).exists() for p in apps.APPS):
        raise Stopped("无法确认唯一的" + site + "客户端，已停止。")
    return None


def open_url(url, client=None):
    args = ["/usr/bin/open"]
    if client:
        args.extend(["-b", client])
    return (
        subprocess.run(
            args + [url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5
        ).returncode
        == 0
    )


def ensure(cancelled):
    if cancelled():
        raise Stopped("已停止。")


def activate(site, item, q, cancelled):
    ensure(cancelled)
    if site == BILI:
        ok = open_url("bilibili://search?keyword=" + quote(q, safe=""), IDS[site])
    else:
        ok = apps.launch(item)
    if not ok:
        raise Stopped("客户端启动失败，未打开网页。")
    until = time.monotonic() + 5
    while time.monotonic() < until:
        ensure(cancelled)
        if apps.native("front").get("bundle") == IDS[site]:
            return
        time.sleep(0.075)
    raise Stopped("客户端未就绪，未打开网页。")


@contextmanager
def connect(site, cancelled):
    """One private socket for one invocation. Only the random nonce and site appear in argv."""
    ensure(cancelled)
    if not LAUNCHER.is_dir():
        raise Stopped("找不到「Opensky 中文启动器」启动器。")
    token = secrets.token_hex(16)
    addr = ROOT / (".v-" + token)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(addr))
        try:
            os.chmod(addr, 0o600)
            server.settimeout(3)
            server.listen(1)
            subprocess.run(
                ["/usr/bin/open", "-gnj", "-a", str(LAUNCHER), "--args", "--video", token, site],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=True,
            )
            channel, _ = server.accept()
            with channel, channel.makefile("rwb") as io:
                channel.settimeout(3)

                def call(op=None, **fields):
                    ensure(cancelled)
                    if op:
                        io.write(json.dumps(dict(op=op, **fields), ensure_ascii=False).encode() + b"\n")
                        io.flush()
                    state = json.loads(io.readline(131072))
                    if not isinstance(state, dict) or state.get("error") or state.get("ok") is False:
                        key = state.get("error") if isinstance(state, dict) else ""
                        raise Stopped(ERRORS.get(key, "无法核对客户端控件，已停止。"))
                    return state

                if not call().get("ready"):
                    raise Stopped("无法连接中文启动器。")
                yield call
        finally:
            addr.unlink(missing_ok=True)


def norm(value):
    return re.sub(r"\s+", "", value).casefold()


def one(state, kind):
    items = [i for i in state["items"] if i["kind"] == kind]
    return items[0] if len(items) == 1 else None


def matches(state, q):
    field = one(state, "field")
    return bool(
        field and not state["editing"] and not state["player"] and norm(field["title"]) == norm(q)
    )


def cards(state):
    visible = []
    for item in state["items"]:
        if (
            item["kind"] == "card"
            and item["title"]
            and not EXCLUDE.search(item["title"])
            and re.fullmatch(r"(?:\d{1,2}:)?\d{1,3}:[0-5]\d", item["duration"])
            and any(c in "123456789" for c in item["duration"])
            and item["y"] + 0.36 * item["h"] < state["win"][3]
        ):
            visible.append(item)
    result = []
    # A cover can be a few points taller than a neighbour in the same grid row.
    while visible and len(result) < 5:
        top = min(item["y"] for item in visible)
        result.extend(sorted((i for i in visible if i["y"] <= top + 9), key=lambda i: i["x"]))
        visible = [i for i in visible if i["y"] > top + 9]
    return result[:5]


def identity(item):
    # Do not retain result titles in follow-up state. Ignore changing Douyin play counts.
    title = re.sub(r"^\d+(?::\d+){1,2}\s+[\d.,万亿]+\s+", "", item["title"])
    return (
        hashlib.sha256(norm(title).encode()).digest(),
        item["duration"],
        item["x"],
        item["y"],
        item["w"],
        item["h"],
    )


def selected(site, state, card):
    if not state["player"]:
        return False
    if site == DOUYIN:
        return len(state["clock"]) >= 2 and state["clock"][-1] == card["duration"]
    title = norm(card["title"]).rstrip("…")
    return bool(title and any(norm(s).startswith(title) for s in state["titles"]))


def choose(call, site, q, rank, state, items):
    if not 1 <= rank <= len(items):
        return "可见的普通视频不足，已停在搜索页。"
    card = items[rank - 1]
    call("card", g=state["g"], i=card["i"], q=q)
    # A slow or blocked player is never a reason to click a second time.
    end = time.monotonic() + 2.6
    while time.monotonic() < end:
        time.sleep(0.085)
        current = call("read")
        if selected(site, current, card):
            return f"已在{site}客户端打开第{rank}个视频。"
    return "已点选一次，未能核对播放器，没有重复点击。"


def prepare_douyin(call, q):
    until = time.monotonic() + 4.0
    returned = False
    while time.monotonic() < until:
        state = call("read")
        if state["player"]:
            if not returned:
                call("return", g=state["g"])
                returned = True
        elif one(state, "field") and one(state, "submit"):
            old = tuple(map(identity, cards(state)))
            if old and matches(state, q):
                return ()
            call("query", g=state["g"], i=one(state, "field")["i"], q=q)
            return old
        time.sleep(0.09)
    raise Stopped("未找到可用的抖音搜索框，已停止。")


def clear_tab(state):
    # Chromium can report a blurred search field while the suggestions still cover row one.
    # Suggestions, if present, precede the search-category bar in the accessibility tree.
    return state["tabs"][:2] == ["综合", "视频"]


def wait_results(call, site, q, old):
    start = time.monotonic()
    last = None
    filtered = False
    while time.monotonic() - start < 6.5:
        state = call("read")
        if matches(state, q):
            items = cards(state)
            keys = tuple(map(identity, items))
            if site == DOUYIN and not filtered:
                # Explicitly focus the video category even if Douyin retained this tab.
                # Wait for results or the category bar to settle before dismissing suggestions.
                tab = one(state, "filter")
                if (
                    tab
                    and "综合" in state["tabs"]
                    and "筛选" in state["tabs"]
                    and (items or time.monotonic() - start > 0.55)
                ):
                    call("filter", g=state["g"], i=tab["i"])
                    filtered = True
            elif keys and keys != old and (site != DOUYIN or clear_tab(state)):
                if keys == last:
                    return state, items, keys
                last = keys
            else:
                last = None
        else:
            last = None
        time.sleep(0.085 if last else 0.115)
    raise Stopped("未读到稳定的普通视频列表，已停在" + site + "客户端。")


def search(site, item, q, rank, cancelled):
    activate(site, item, q, cancelled)
    with connect(site, cancelled) as call:
        old = prepare_douyin(call, q) if site == DOUYIN else ()
        state, items, keys = wait_results(call, site, q, old)
        if rank:
            return choose(call, site, q, rank, state, items), None
        session = Results(site, q, state["pid"], tuple(state["win"]), keys)
        return (
            f"已在{site}客户端搜索「{q}」。{CONFIG.video_followup_seconds} 秒内可以说“第二个就好”。",
            session,
        )


def pick(session, rank, cancelled):
    # Never re-activate a window on a bare ordinal. A single fresh read suffices here.
    with connect(session.site, cancelled) as call:
        state = call("read")
        # Electron may initially expose only the window while rebuilding its AX tree.
        until = time.monotonic() + 0.65
        while (
            session.site == DOUYIN
            and not state["items"]
            and not state["player"]
            and time.monotonic() < until
        ):
            time.sleep(0.055)
            state = call("read")
        items = cards(state)
        if (
            state["pid"] != session.pid
            or tuple(state["win"]) != session.window
            or not matches(state, session.query)
            or (session.site == DOUYIN and not clear_tab(state))
            or tuple(map(identity, items[:rank])) != session.cards[:rank]
            or rank > len(session.cards)
        ):
            raise Stopped("搜索页或排序已变化，请重新搜索。")
        return choose(call, session.site, session.query, rank, state, items)
