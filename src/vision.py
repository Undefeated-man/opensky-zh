"""Local Apple Vision. Never persist OCR, pixels, contact names or message contents."""

import base64
import re

import app_index as apps
from routing import SENSITIVE, clean

BROWSERS = {
    "com.google.Chrome",
    "com.apple.Safari",
    "org.mozilla.firefox",
    "com.microsoft.edgemac",
    "com.quark.desktop",
    "company.thebrowser.Browser",
}
PLAYER = {
    "tv.danmaku.bilianime",
    "com.bytedance.douyin.desktop",
    "com.apple.QuickTimePlayerX",
    "com.mac.utility.media.player",
}


def ocr(image, title=False):
    m = re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,([a-zA-Z0-9+/=]+)", image or "")
    if not m:
        return {}
    return apps.native("title" if title else "ocr", base64.b64decode(m[1], validate=True))


def heading(image):
    found = []
    for text, x, y, w, h, c in ocr(image, True).get("rows", []):
        text = text.strip()
        if (
            not (2 <= len(text) <= 68 and 34 <= y <= 340 and h >= 12 and c >= 0.55)
            or SENSITIVE.search(clean(text))
            or re.search(
                r"https?://|www\.|[•|]|^[-+0-9:,\. /]+$|^(?:文件|编辑|视图|窗口|帮助|历史记录|收藏夹|书签|搜索|打开|设置|工具|显示|个人资料|格式)$",
                text,
            )
        ):
            continue
        if h < 21 and (y > 160 or abs(x - 500) > 210):
            continue
        found.append((h * (1.04 - min(y, 300) / 1000) + (4 if abs(x - 500) < 115 else 0), text))
    found.sort(reverse=True)
    if not found or (len(found) > 1 and found[0][0] < 1.10 * found[1][0] and found[0][1] != found[1][1]):
        return
    return found[0][1]


def front():
    return apps.native("front")


def frame(image, allowed):
    a = front()
    if a.get("bundle") not in allowed or not a.get("bounds"):
        return
    pixels = ocr(image)
    if abs(pixels.get("ratio", 0) - a["ratio"]) > 0.025 or front() != a:
        return
    left, top, w, h = a["bounds"]
    if w < 270 or h < 280 or left < -5 or top < -5 or left + w > 1006 or top + h > 1006:
        return
    rows = [
        (
            st,
            round((x - left) * 1000 / w),
            round((y - top) * 1000 / h),
            round(b * 1000 / w),
            round(c * 1000 / h),
            conf,
        )
        for st, x, y, b, c, conf in pixels["rows"]
        if conf >= 0.25 and left < x < left + w and top < y < top + h
    ]
    return a, rows


def click(a, row):
    left, top, w, h = a["bounds"]
    return dict(
        action="click",
        x=round(left + w * row[1] / 1000),
        y=round(top + h * row[2] / 1000),
        effect="none",
    )


def words(rows):
    return " ".join(x[0] for x in rows)


def obstructed(rows):
    return bool(
        re.search(
            r"验证码|扫码登录|登录后(?:才能|继续|可见)|安全验证|完成验证|验证身份|滑动验证|加载失败|登录已过期|确认登录|暂时无法|操作频繁|请先登录|请登录后|网络异常|页面走丢|没有找到|无相关结果|扫描二维码|新设备登录|captcha",
            words(rows),
            re.I,
        )
    )


def site_ok(rows, site):
    # Only a browser address bar, never a phrase inside a result card.
    loc = " ".join(t.replace(" ", "").lower() for t, x, y, w, h, c in rows if y < 137 and x < 870)
    regex = (
        r"(?<![a-z0-9.-])(?:search\.|www\.)?bilibili\.com(?=/| |$)"
        if site == "B站"
        else r"(?<![a-z0-9.-])(?:www\.)?douyin\.com(?=/| |$)"
    )
    return bool(re.search(regex, loc))


def person_key(name):
    # Do not remove punctuation, digits, accents or inner spaces for identity checks.
    return name.strip()


def header(rows, name):
    h = [
        r
        for r in rows
        if r[5] >= 0.72
        and person_key(r[0]) == person_key(name)
        and 245 < r[1] < 810
        and 8 <= r[2] < 140
        and r[4] >= 10
    ]
    return (
        len(h) == 1
        and not obstructed(rows)
        and not any(
            re.search(
                r"搜索结果|聊天记录|添加朋友|新建群聊|群聊\s*[(（]|查找联系人|快速切换|综合搜索|搜索历史",
                r[0],
            )
            for r in rows
        )
    )


def contact(rows, name):
    if obstructed(rows):
        return
    groups = [
        r
        for r in rows
        if clean(r[0])
        in (
            "联系人",
            "好友",
            "通讯录",
            "人员",
            "常用联系人",
            "同事",
            "用户",
            "contacts",
            "people",
            "friends",
        )
        and r[2] < 765
    ]
    if not groups:
        return
    found = [
        r for r in rows if person_key(r[0]) == person_key(name) and r[2] > min(g[2] for g in groups)
    ]
    if any(r[5] < 0.70 for r in found):
        return
    if len(found) != 1:
        return
    candidate = found[0]
    if not any(0 < candidate[2] - g[2] < 210 and -30 < candidate[1] - g[1] < 320 for g in groups):
        return
    if re.search(
        "添加到通讯录|添加好友|查找陌生人|搜索更多|外部联系人|群聊|群组|网络查找",
        words([r for r in rows if abs(r[2] - candidate[2]) < 52]),
    ):
        return
    return candidate


def draft(rows, body):
    def norm(v):
        return re.sub(r"\s+", "", v)

    possible = [
        r for r in rows if r[1] > 245 and r[2] > 795 and r[5] >= 0.72 and norm(r[0]) == norm(body)
    ]
    if len(possible) != 1:
        return False
    return not any(
        245 < r[1]
        and r[2] > 795
        and r != possible[0]
        and r[0].strip() not in ("发送", "发送(S)", "发送（S）", "发送(S)", "Send", "输入消息")
        and re.search("[一-龥a-zA-Z0-9]", r[0])
        for r in rows
    )
