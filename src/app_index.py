"""Only real local .app bundles can be opened. Voice input is never a path."""

import json
import os
import subprocess
import time
from pathlib import Path

from routing import clean
from settings import CONFIG

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
APPS = (Path("/Applications"), Path("/System/Applications"), HOME / "Applications")
FINDER = Path("/System/Library/CoreServices/Finder.app")
CACHE = ROOT / "applications.json"
# macOS system app Chinese names may live in the sealed OS locale cache.
EXTRA = {
    "Safari": "苹果浏览器|Safari浏览器",
    "Finder": "访达|访答|文件管理器",
    "Calendar": "日历|日程",
    "Calculator": "计算器|计算机",
    "Chrome": "谷歌|谷歌浏览器|谷歌Chrome|Chrome浏览器",
    "ChatGPT": "Chat GPT",
    "WeChat": "微信|微信电脑版|微信客户端",
    "Lark": "飞书|Feishu|飞书客户端",
    "Visual Studio Code": "VS Code",
    "Adobe Photoshop 2026": "PS|Photoshop|Adobe Photoshop",
    "Adobe Audition 2026": "AU|Audition|Adobe Audition",
    "Quark": "夸克浏览器",
    "VideoFusion-macOS": "剪映|剪映专业版",
    "哔哩哔哩": "B站|bilibili|哔站|哔哩|比站|必站|B占|B战|Bilibili客户端|哔哩哔哩动画",
    "抖音": "抖音电脑版|Douyin",
    "BaiduNetdisk": "百度网盘|百度云盘|百度云",
    "QQMusic": "扣扣音乐|QQ音乐",
    "QQ": "扣扣",
    "wechatwebdevtools": "微信开发工具|小程序开发工具",
    "Antigravity": "反重力|谷歌反重力",
    "Keynote": "幻灯片|演讲",
    "Pages": "文稿",
    "Opensky 中文启动器": "中文语音助手",
    "Clock": "时钟|闹钟",
    "Mail": "邮件|邮箱",
    "Notes": "备忘录|苹果备忘录",
    "Reminders": "提醒事项",
    "Contacts": "通讯录|联系人",
    "Dictionary": "词典|字典",
    "Maps": "地图|苹果地图",
    "App Store": "应用商店|苹果商店",
    "Music": "音乐|苹果音乐|Apple Music",
    "Photos": "照片|相册",
    "Preview": "预览",
    "Podcasts": "播客",
    "Messages": "信息|短信|iMessage",
    "Books": "图书",
    "Freeform": "无边记",
    "Home": "家庭",
    "FindMy": "查找",
    "Find My": "查找",
    "Voice Memos": "语音备忘录|录音机",
    "Terminal": "终端|终端机",
    "TextEdit": "文本编辑|文本编辑器",
    "System Settings": "设置|系统设置|系统偏好设置",
    "Shortcuts": "快捷指令",
    "Activity Monitor": "活动监视器|活动监控器|任务管理器",
    "Disk Utility": "磁盘工具",
    "System Information": "系统信息",
    "Screen Sharing": "屏幕共享",
    "Screenshot": "截屏|截图工具",
    "Stickies": "便笺|便签",
    "Stocks": "股市|股票",
    "Weather": "天气",
    "Console": "控制台",
    "QuickTime Player": "QuickTime|快速播放器",
    "Photo Booth": "照片亭",
    "Font Book": "字体册",
    "Chess": "国际象棋",
    "Journal": "手记",
    "Phone": "电话",
    "iPhone Mirroring": "iPhone镜像|手机镜像",
    "Time Machine": "时间机器",
    "Automator": "自动操作",
    "Games": "游戏",
    "Passwords": "密码",
    "Image Capture": "图像捕捉",
    "Script Editor": "脚本编辑器",
    "Tips": "提示",
    "Magnifier": "放大器",
    "ColorSync Utility": "色彩同步实用工具",
    "AirPort Utility": "AirPort实用工具",
}


def key(s):
    return clean(s).translate(
        str.maketrans("書飛軟體網盤詞辭達訪訊樂蘋訊視電腦鐘", "书飞软体网盘词辞达访讯乐苹讯视电脑钟")
    )


def native(command, data=b""):
    p = subprocess.run(
        [str(ROOT / "MacLocal"), command],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=12 if command in ("ocr", "title") else 5,
        check=True,
    )
    return json.loads(p.stdout)


def allowed(path):
    if path == FINDER:
        return path.is_dir()
    if path == Path("/Applications/Safari.app"):
        return (
            path.is_dir()
            and path.resolve() == Path("/System/Cryptexes/App/System/Applications/Safari.app").resolve()
        )
    if path.suffix.lower() != ".app" or any(s.startswith(".") for s in path.parts):
        return False
    if not any(root in path.parents and len(path.relative_to(root).parts) <= 3 for root in APPS):
        return False
    if any(p.suffix.lower() == ".app" for p in path.parents):
        return False
    return path.is_dir() and path.resolve() == path


def snapshot():
    return [d.stat().st_mtime_ns if d.is_dir() else 0 for d in APPS]


def rebuild():
    records = {}
    apps = native("apps")
    # Apple's signed Safari is a symlink to the sealed system image.
    if allowed(Path("/Applications/Safari.app")):
        apps.append(dict(path="/Applications/Safari.app", id="com.apple.Safari", names=["Safari"]))
    for item in apps:
        p = Path(item["path"])
        if not allowed(p):
            continue
        # Deduplicate copies with the same identifier and name, prefer /Applications.
        ident = (item["id"], p.stem.casefold())
        if ident in records:
            continue
        names = set(item["names"]) | {p.stem}
        if item["id"] == "com.google.Chrome":
            names.update(("Chrome", "Google Chrome"))
        for label in list(names):
            if label in EXTRA:
                names.update(EXTRA[label].split("|"))
            names.update(CONFIG.app_aliases.get(label, []))
        # macOS can expose both Siri.app and Siri AI.app as "Siri".
        if p.stem == "Siri AI":
            names.discard("Siri")
        records[ident] = dict(path=str(p), id=item["id"], names=sorted(names))
    payload = dict(built=time.time(), roots=snapshot(), apps=list(records.values()))
    if not records:
        raise ValueError("empty application index")
    tmp = CACHE.with_suffix("." + str(os.getpid()) + ".new")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    tmp.chmod(0o600)
    tmp.replace(CACHE)
    return payload


_stamp = None
_index = {}
_data = {}


def index():
    global _stamp, _index, _data
    version = CACHE.stat().st_mtime_ns if CACHE.is_file() else 0
    if version == _stamp:
        return _index
    _data = json.loads(CACHE.read_text()) if version else {"apps": []}
    table = {}
    for item in _data["apps"]:
        for name in set(key(x) for x in item["names"]):
            if name:
                table.setdefault(name, []).append(item)
    _index, _stamp = table, version
    return table


def lookup(name, refresh=False):
    k = key(name)
    browser = None
    if k == "浏览器" and not any(
        key(alias) == k for aliases in CONFIG.app_aliases.values() for alias in aliases
    ):
        try:
            browser = native("default-browser")["path"]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            return []
        if not browser:
            return []

    def matches():
        table = index()
        if browser is None:
            return table.get(k, [])
        # Resolve only Safari's approved system link. Launch only indexed bundles.
        return [
            x
            for x in _data["apps"]
            if x["path"] == browser
            or (x["path"] == "/Applications/Safari.app" and str(Path(x["path"]).resolve()) == browser)
        ]

    hits = matches()
    if hits and all(Path(x["path"]).is_dir() for x in hits):
        return hits
    if refresh and (
        snapshot() != _data.get("roots") or time.time() - _data.get("built", 0) > 3600 or hits
    ):
        rebuild()
        return matches()
    return []


def launch(item):
    p = Path(item["path"])
    if not allowed(p):
        return False
    args = ["/usr/bin/open", str(p)]
    return (
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5).returncode
        == 0
    )


if __name__ == "__main__":
    items = rebuild()
    print(
        "Local applications",
        len(items["apps"]),
        "distinct keys",
        len(index()),
        "ambiguous",
        sum(len(v) > 1 for v in index().values()),
    )
