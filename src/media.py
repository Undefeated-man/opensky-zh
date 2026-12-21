"""Use the local Chrome 随行 CLI on one newly requested results tab.
No scripts, cookies, page storage, downloads, clipboard grants or arbitrary URLs.
"""

import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import app_index as apps
import daily
from settings import CONFIG

CLI = Path(CONFIG.chrome_pilot_cli).expanduser() if CONFIG.chrome_pilot_cli else None


def cli(args, timeout=6):
    proc = subprocess.run([str(CLI), *args], capture_output=True, timeout=timeout)
    if proc.returncode:
        raise ValueError("Chrome 随行 unavailable or paused")
    value = json.loads(proc.stdout)
    if isinstance(value, dict) and (value.get("error") or value.get("ok") is False):
        raise ValueError("Chrome 随行 paused")
    return value


def invoke(profile, op, **data):
    if op not in ("open", "snapshot", "tabs", "click"):
        raise ValueError("operation")
    return cli(
        [
            "call",
            json.dumps(dict(op=op, **data), ensure_ascii=False),
            "--profile",
            profile,
            "--timeout",
            "8000",
        ],
        10,
    )


def available():
    if not CLI or not CLI.is_file():
        return
    status = cli(["status"], 2)
    if status.get("paused") or any(p.get("paused") for p in status.get("profiles", [])):
        raise ValueError("Chrome 随行 paused")
    profiles = [
        p["profile"]["id"] for p in status.get("profiles", []) if p.get("ok") and p.get("connected")
    ]
    if len(profiles) > 1:
        raise ValueError("multiple profiles")
    return profiles[0] if profiles else None


def open_search(site, q, *, cancelled=lambda: False):
    profile = available()
    if cancelled():
        return False
    if profile is None:
        return None if daily.browse(site, q) else False
    url = daily.web_url(site, q)
    # Inspect the tab list before creating a new tab. Never reuse a preexisting tab.
    ids = {t["tabId"] for t in invoke(profile, "tabs")}
    # Chrome 随行 waits for the page to finish loading. Bring Chrome forward
    # once at the start, never pull focus back after the user switches away.
    if cancelled():
        return False
    if apps.native("front").get("bundle") != "com.google.Chrome":
        chrome = apps.lookup("Chrome")
        if len(chrome) == 1 and chrome[0]["id"] == "com.google.Chrome" and not cancelled():
            apps.launch(chrome[0])
    if cancelled():
        return False
    info = invoke(profile, "open", url=url, active=True)
    if cancelled():
        return False
    ident = info.get("tabId")
    if not isinstance(ident, int) or ident in ids:
        raise ValueError("tab")
    if not matches(info.get("url", ""), site, q):
        if not snapshot((profile, ident, site, q)):
            raise ValueError("redirected")
    return profile, ident, site, q


def matches(url, site, q):
    u = urlsplit(url)
    if u.scheme != "https":
        return False
    args = parse_qs(u.query)
    if site == "B站":
        return (
            u.netloc == "search.bilibili.com"
            and u.path in ("/video", "/all")
            and args.get("keyword") == [q]
        )
    return (
        site == "抖音"
        and u.netloc == "www.douyin.com"
        and unquote(u.path) == "/search/" + q
        and args.get("type") == ["video"]
        and not args.get("modal_id")
    )


def snapshot(session):
    profile, ident, site, q = session
    data = invoke(profile, "snapshot", tabId=ident, maxText=650, maxElements=85)
    if data.get("tabId") != ident:
        return
    f = next((x for x in data.get("frames", []) if x.get("frameId") == 0), None)
    if f and matches(f.get("url", ""), site, q):
        return f


def blocked_page(f):
    text = f.get("text", "") + " " + f.get("title", "")
    if re.search("安全验证|验证码|完成验证|请先登录|登录后查看|滑动验证|captcha", text, re.I):
        return "网页提示登录或验证，已停在搜索页。"
    if re.search("访问异常|访问过于频繁|网络异常|无搜索结果|没有找到", text):
        return "网页未返回可选结果，已停在搜索页。"


def cards(f, site):
    if not f or blocked_page(f):
        return []
    links = [
        e
        for e in f.get("elements", [])
        if e.get("tag") == "a" and not e.get("disabled") and e.get("ref", "").startswith("cp-")
    ]
    excluded = re.compile(
        r"广告|推广|赞助|付费|课程|试看|会员专享|充电专属|购买|立即下载|立即安装|官方商城|直播中|直播间|去下单|购物车|验证码"
    )
    result = []
    for el in links:
        if not (el.get("height", 0) >= 65 and el.get("width", 0) >= 112 and el.get("y", 0) >= 95):
            continue
        label = el.get("name", "").strip()
        if excluded.search(label):
            continue
        duration = r"(?:\d{1,2}:)?\d{1,3}:[0-5]\d"
        if site == "B站":
            if not re.search(r"(?:^|\s)" + duration + "$", label):
                continue
            caption = next(
                (
                    a
                    for a in links
                    if abs(a["x"] - el["x"]) <= 6
                    and abs(a["width"] - el["width"]) < 18
                    and -3 <= a["y"] - el["y"] - el["height"] <= 40
                    and 14 <= a["height"] <= 68
                    and a.get("name")
                ),
                None,
            )
            if not caption or excluded.search(caption["name"]):
                continue
        elif site == "抖音":
            if not re.match(r"^" + duration + r"\s+\S+\s+.{2,}", label):
                continue
        else:
            continue
        result.append(el)
    return sorted(result, key=lambda e: (e["y"], e["x"]))[:5]


def video_url(url, site):
    u = urlsplit(url)
    if u.scheme != "https":
        return False
    if site == "B站":
        return u.netloc == "www.bilibili.com" and bool(
            re.fullmatch(r"/video/(?:BV[\w]{10}|av\d+)/?", u.path)
        )
    return u.netloc == "www.douyin.com" and (
        bool(re.fullmatch(r"/video/\d{12,24}/?", u.path))
        or bool(re.fullmatch(r"\d{12,24}", parse_qs(u.query).get("modal_id", [""])[0]))
    )


def select(session, rank, cancelled):
    profile, ident, site, q = session
    if not 1 <= rank <= 5:
        raise ValueError("rank")
    for wait in (0, 0.35, 0.7, 1.0):
        if cancelled():
            return "已停止。"
        if wait:
            time.sleep(wait)
        if cancelled():
            return "已停止。"
        f = snapshot(session)
        if not f:
            return "原搜索页已变化，未点开视频。"
        if f.get("viewport", {}).get("scrollY", 0) > 110:
            return "搜索页已经滚动，未自动点开。"
        reason = blocked_page(f)
        if reason:
            return reason
        options = cards(f, site)
        if len(options) >= rank:
            break
    else:
        return "没有找到足够的普通视频，已停在搜索页。"
    if cancelled():
        return "已停止。"
    live = invoke(profile, "tabs")
    ids = {t["tabId"] for t in live}
    if (
        not any(t["tabId"] == ident and t.get("active") and matches(t["url"], site, q) for t in live)
        or apps.native("front").get("bundle") != "com.google.Chrome"
        or cancelled()
    ):
        return "前台或搜索页已切换，未点开视频。"
    # Just one click on a reference obtained from this snapshot. Never replay mutations.
    try:
        invoke(profile, "click", tabId=ident, target=options[rank - 1]["ref"])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    for wait in (0.12, 0.45, 0.8):
        time.sleep(wait)
        if cancelled():
            break
        for tab in invoke(profile, "tabs"):
            if (
                (tab["tabId"] == ident or tab["tabId"] not in ids)
                and tab.get("active")
                and video_url(tab.get("url", ""), site)
            ):
                return "已打开第" + str(rank) + "个匹配视频，播放取决于网站设置。"
    return "未能确认视频是否已打开，没有重复点击。"
