"""Fixed Chinese routines, evaluated before any cloud eligibility checks."""

import re
import subprocess
from urllib.parse import quote

import app_index as apps
from routing import FORCE, JARVIS, PREFIXES, REVIEW, REVOKE, SENSITIVE, clean, local

FOLD = str.maketrans(
    "賈維幫開啟動請給發傳訊說書飛軟體電腦視訊頻電影網頁裡輸搜尋並後個讀標題這麼螢幕當前讓點擊號確聽樂來暫繼續條則經過於買畫雜錄轉簡層復將隻",
    "贾维帮开启动请给发传讯说书飞软体电脑视讯频电影网页里输搜寻并后个读标题这么屏幕当前让点击号确听乐来暂继续条则经过于买画杂录转简层复将只",
)
WIDTH = str.maketrans({i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)})
TRIM = "，,。 ！!？?、:："
POLITE = re.compile(
    r"^(?:(?:麻烦你|麻烦|请你|请|给我|帮我|帮忙|帮我把|帮我去|帮我来|能不能帮我|可不可以帮我)[，,、 ]*)+"
)
CHANNELS = {"微信": "com.tencent.xinWeChat", "飞书": "com.bytedance.macos.feishu"}
# Spoken aliases are scoped to a parsed platform or an exact application name.
# Never run a global correction on dictated text, participant names or search terms.
SPOKEN_BILI = ("地上", "b占", "b战", "哔站", "比站", "必站", "b里b里", "哔里哔里")
SITES = {
    **dict.fromkeys(SPOKEN_BILI, "B站"),
    "b站": "B站",
    "哔哩哔哩": "B站",
    "bilibili": "B站",
    "抖音": "抖音",
    "douyin": "抖音",
    "知乎": "知乎",
    "小红书": "小红书",
    "百度": "百度",
    "谷歌": "谷歌",
    "google": "谷歌",
    "youtube": "YouTube",
    "油管": "YouTube",
}
SITE = "(?:" + "|".join(sorted(SITES, key=len, reverse=True)) + ")"
OPEN = r"(?:打开|启动|开启|开一下|调出|切换到|切到|切回|开下)"
QUERY = r"(?:搜索一下|搜一下|搜一搜|搜索|查一下|查找|找一下|找一找|找找|搜下|搜|找|查询|播放一下|播放|放一下|放个|放|看一下|看)"
PLAY = r"(?:并且|然后|并|再|给我|帮我|直接|来|去|自动)*(?:点开播放|打开播放|播放一下|播放出来|播放|放一下|放出来|放给我看|播一下|播给我看|打开看看)"
PRE = re.compile(
    r"^(?:(?:打开|去|用|上|到|在|从|进入|切到|切换到|通过)\s*){0,2}("
    + SITE
    + r")(?:客户端|网站|网页|应用|app)?(?:上面|里面|上|里)?(?:[，,。 ]|然后|接着|帮忙|帮我|并且|再|并|给我|去|直接)*("
    + QUERY
    + r")\s*(.*)$",
    re.I,
)
CONFIRM = {"确认发送", "确认发出", "确定发送", "确认发消息"}
ORDINAL = str.maketrans("一二两三四五", "122345")
PAGE_MOVE = re.compile(
    r"(?:再|继续|再帮我|直接)?(?:向|往|朝)(上|下)(?:翻动?|滚动?|滑动?)(?:一下|一[页屏]|[二两三四五1-5][页屏]|[页屏])?(?:吧|就好)?$"
)
PAGE_EDGE = re.compile(
    r"(?:直接|快速|再)?(?:回|回去|返回|滑|翻|跳|滚|滚动|滑动|拉|拉回|移)?到(?:本页|页面|网页)?(最上面|最上边|最上方|最顶端|最顶部|顶端|最下面|最下边|最下方|最底下|最底部|最底端|底端)$"
)


def paging(s):
    m = PAGE_MOVE.fullmatch(s)
    if m:
        key = "pageup" if m[1] == "上" else "pagedown"
        count = re.search(r"([一二两三四五1-5])[页屏]", s)
        n = int(count[1].translate(ORDINAL)) if count else 1
        if n > 1:
            return ("pages", key, n)
    else:
        edge = PAGE_EDGE.fullmatch(s)
        if not edge:
            return
        key = "primary+up" if re.search("上|顶", edge[1]) else "primary+down"
    return ("key", dict(action="press", text=key, effect="none"))


def clock_request(s):
    question = re.sub(r"^(?:告诉我|看下|看一下|看看|查一下|报一下|报下|请问)", "", s)
    question = re.sub(r"(?:了吗|了|呢|呀|啊|啦)$", "", question)
    if re.fullmatch(
        r"(?:现在|当前|本地)?(?:是)?几点(?:钟|几分)?|(?:现在|当前)(?:的)?时间(?:是几点|是多少)?|报时",
        question,
    ):
        return "time"
    if re.fullmatch(r"(?:今天|现在)(?:是)?(?:星期|周|礼拜)几", question):
        return "day"
    if re.fullmatch(
        r"(?:今天|现在)(?:是)?(?:几月)?几[号日](?:(?:星期|周|礼拜)几)?|今天的?日期(?:是什么|是多少)?",
        question,
    ):
        return "date"


TITLE = re.compile(
    r"^(?:看屏幕)?(?:帮我|请|帮忙)?(?:看一下|看看|读一下|读出|读|读取|告诉我|识别一下|识别|念一下|念出|看下|显示|说一下)?(?:这张|这个|当前的?|现在的?|目前的?)?(?:屏幕|窗口|页面|网页|画面|文档|图片|图|幻灯片|表格|ppt)?(?:上面|里|上的|上|中|最上面|顶上)?的?(?:主|大|窗口|页面)?标题(?:内容)?(?:写的是什么|写了什么|是什么字|是啥|是什么|叫什么名字|叫什么|是什么内容|是哪个|是多少|是什么呢|是啥呀|呢|叫什么呢)?$"
)
SHORTCUTS = {
    "ctrl+shift+tab": "切回上一个标签页|切到上一个标签页|切回上个标签页|切到上个标签页|上个选项卡",
    "ctrl+tab": "切到下个标签页|切换到下个标签页|下个选项卡",
    "primary+w": "关闭标签页|关掉标签页|关闭当前标签页|关闭这个标签页",
    "primary+shift+t": "恢复标签页|恢复关闭的标签页|重新打开刚才的标签页",
    "primary+r": "刷新|刷新页面|刷新网页|重新加载",
    "primary+[": "后退|返回上一页|网页后退",
    "primary+]": "前进|网页前进",
    "primary+v": "粘贴|黏贴|粘帖",
    "primary+z": "撤销|撤销上一步",
    "primary+shift+z": "重做",
    "primary+s": "保存|保存文件",
    "primary+m": "最小化窗口|最小化当前窗口",
    "primary+h": "隐藏窗口|隐藏当前应用",
    "ctrl+primary+f": "切换全屏|进入全屏|退出全屏",
    "escape": "退出全屏播放|退出搜索|按一下退出键",
    "primary+f": "页内搜索|打开查找",
    "primary+shift+n": "新建无痕窗口",
    "primary+n": "新建窗口",
    "primary+shift+]": "切换到下一个标签页",
}
KEYS = {w: k for k, words in SHORTCUTS.items() for w in words.split("|")}
# Unsupported recording commands must not become keystrokes or cloud tasks.
UNSUPPORTED_AUDIO = re.compile(
    r"^(?=先|把|将|输入框|这句|识别的?不准|语音|删|清|改|换|点开|重新|切换|发|录|我要发|听写)"
    r".{0,42}?(?:语音(?:输入|打字|[转拽]文[字本])|听写|说话打字|(?:发|录)(?:送|制)?(?:一?[个条段])?语音)"
    r"(?:模式|消息|把.{1,16}删了|一下|吧)?$"
)
# No remote search or model inference for incomplete, untrusted or mixed requests.
REJECT = re.compile(
    r"^(?:别|不|先别|无需|没有|不用|不要|不能|我说|听到|如果|举例|比如|他说|我刚才|假如|帮我不要|取消|停止)"
)
BAD_APP = re.compile(
    r"语音|录音|说话|听写|音转文|通话|流冷气|流览器|音量|电源|声音|亮度|飞行模式|勿扰|灯光|空调|闹钟设置|摄像头|麦克风|空白|垃圾桶|废纸篓|最近|两个|以及|或者|和|陌生|未知|这个|那个|某个|刚才|什么|东西|界面|页面|网页|网站|文件|文档|文件夹|标签|房间|项目|任务|目录|相机权限|权限|蓝牙|无线|热点|免打扰|网络|屏幕|标题|图片|简历|视频|电影|消息|信息给|窗口|链接|输入|下载|[上下]一|播放|然后|并|接着|再|搜索|查询|查找|帮我|给我|做什么|是什么|意思|行吗|好吗|可以吗|不行|怎么|为何|是不是|还是|一下子|刚刚|[呢吗呀啊吧嘛]$|^应用$|^程序$|^软件$|^app$"
)


def trimmed(s):
    return s.strip(TRIM + '《》「」『』“”"‘’')


# These substitutions are valid only for the entire target of an app launch.
# A short or ambiguous sound needs independent confirmation from the audio.
BROWSER_NAMES = {
    **dict.fromkeys(
        (
            "浏览器",
            "默认浏览器",
            "系统浏览器",
            "系统默认浏览器",
            "流览器",
            "流滥器",
            "浏揽器",
            "流揽器",
            "浏览气",
            "流览气",
        ),
        "浏览器",
    ),
    **dict.fromkeys(
        (
            "chrome",
            "googlechrome",
            "goglechrome",
            "谷歌chrome",
            "chrome浏览器",
            "googlechrome浏览器",
            "谷歌浏览器",
            "谷歌流览器",
            "谷歌流滥器",
            "谷歌浏览气",
            "克罗姆",
            "克洛姆",
            "谷歌克罗姆",
            "谷歌克洛姆",
        ),
        "chrome",
    ),
}
UNCLEAR_BROWSER = {
    **dict.fromkeys(("流冷气", "流来气", "流來气", "流暖气", "流来器", "流暖器"), "浏览器"),
    **dict.fromkeys(("show", "showmer", "mer", "锁om", "鎖om", "克隆", "克龙", "克朗"), "chrome"),
}


def browser_guess(text):
    s = clean(text.translate(FOLD))
    s = POLITE.sub("", JARVIS.sub("", s, count=1), count=1)
    m = re.fullmatch(r"(?:打开|要开|开启|启动)(.{1,8})", s)
    if m and m[1] in UNCLEAR_BROWSER and not apps.lookup(m[1]):
        return UNCLEAR_BROWSER[m[1]]


def chrome_is_default():
    default = apps.lookup("浏览器")
    return (
        len(default) == 1
        and default[0].get("id") == "com.google.Chrome"
        and default == apps.lookup("chrome")
    )


def confirm_browser(guess, second):
    # A generic second reading can confirm Chrome only if both would open
    # the same indexed installation. Never reinterpret an unrelated app.
    task = parse(second)
    if task == ("app", guess):
        return "打开" + guess
    if guess == "chrome" and task == ("app", "浏览器") and chrome_is_default():
        return "打开chrome"
    return "应用名称未确认"


def parse_message(t, raw):
    """Extract by offsets, keeping punctuation, case and original script in dictated text."""
    prefix = re.match(
        r"^(?:(?:打开|在|用|到|通过|去|从)\s*){0,2}(微信|飞书|wechat|feishu|lark)(?:客户端|app)?(?:上面|里面|上|里)?[，,、 ]*(?:(?:然后|并|再|帮我|帮忙|请|给我|直接)\s*)*",
        t,
        re.I,
    )
    if not prefix:
        return
    app = "微信" if prefix[1].lower() in ("微信", "wechat") else "飞书"
    pos = prefix.end()
    part = t[pos:]
    if not re.match(r"^(?:给|向|发|传|把|告诉|跟|帮|联系|找|私信|说)", part):
        return
    if re.search(
        "发(?:送)?(?:条|个|一条)?短信|先别|取消发送|不要发送|以后再发|发给所有人|群发|定时发", part
    ):
        return ("invalid", "未发送，请只指定一个聊天对象。")
    send = r"(?:发送|发|传)(?:一条|一个|条|个)?(?:微信消息|一?句话|消息|信息|讯息|微信)?"
    sep = r"[\s,，、:：]*(?:内容是|内容为|内容|告诉他|告诉她|就说|说)?[\s,，、:：]*"
    msg = r"(?:消息|信息|讯息|微信消息|微信)"
    who = r"(?P<who>[\u3400-\u9fffA-Za-z0-9_.· -]{1,24}?)"
    patterns = [
        r"(?:给|向)" + who + r"[，, ]*" + send + sep + r"(?P<body>.+)",
        send + r"[\s,，]*给" + who + r"(?:信息|消息|讯息)" + sep + r"(?P<body>.+)",
        send + r"[\s,，]*给" + who + r'(?=[，,：:「“"\s]|说|内容|就说)' + sep + r"(?P<body>.+)",
        r"(?:跟|告诉)" + who + r"(?:说|，|,|：|:)" + sep + r"(?P<body>.+)",
        r"(?:发送|发|传)(?:一条|一个|条|个)?(?:"
        + msg
        + r"[，,:： ]*)?(?P<body>.+?)(?:的?"
        + msg
        + r")?[\s，,]*给\s*"
        + who,
        r"把(?P<body>.+?)(?:这条|这段|这句)?(?:消息|信息|话)?(?:发送|发)给" + who,
    ]
    for pattern in patterns:
        m = re.fullmatch(pattern, part)
        if not m:
            continue

        def span(field):
            return raw[pos + m.start(field) : pos + m.end(field)]

        name = span("who").strip()
        body = span("body").strip().lstrip("，,、：: ").strip()
        if len(body) > 1 and (body[0], body[-1]) in (
            ("“", "”"),
            ("「", "」"),
            ('"', '"'),
            ("《", "》"),
            ("‘", "’"),
        ):
            body = body[1:-1]
        if (
            any(c in raw for c in ("\n", "\r", "\t"))
            or not 1 <= len(name) <= 24
            or not 1 <= len(body) <= 220
            or not re.search("[一-龥a-zA-Z0-9]", name)
            or re.search(
                r"然后|消息|信息|发给|并且|和|还有|群发|所有人|全部|他们|大家|联系人|[取消停]止|另外|再发|再给|或者|以及|^(他|她|它|谁|别人|对方|你|我|这个|那个|xxx)$",
                clean(name),
            )
            or re.search(
                r"[\r\n\t]|然后(?:再|打开|发|去)|并(?:发送|打开)|再给.{1,12}发|不要发|别发|停止发送|取消发送|先不发|别发送|^取消$|^(?:一条|一个|条|个)?(?:信息|消息|微信|讯息|说|内容|给)$",
                clean(body),
            )
            or REVOKE.search(clean(t[:pos]))
            or SENSITIVE.search(clean(raw))
        ):
            break
        return ("message", app, name, body)
    return ("invalid", "请说清一位联系人和正文，例如“在微信给张三发消息说我到了”。")


def media(t):
    t = re.sub(r"(?i)^((?:(?:在|去|用|打开|上|到|进入|切到|切换到|通过)\s*){0,2}b)\s+站", r"\1站", t)
    t = t.replace("《", "").replace("》", "")
    m = PRE.fullmatch(t)
    if not m:
        return
    if m[1] == "地上":
        # 地上放着一本书 and 在地上找钥匙 are not playback requests.
        if not (
            re.match("^(?:打开|切到|切换到|进入|去|用|上|到)地上", clean(t))
            or m[2].startswith(("搜", "播放"))
            or re.search("视频|电影|影片|播放", m[3])
        ):
            return ("invalid", "未调用 Codex。请明确搜索或播放指令。")
    site = SITES[m[1].lower()]
    q = trimmed(m[3])
    play = bool(re.search(r"放|看", m[2]))
    # Parse a *ranked* follow-up separately so bare 放 in a title stays literal.
    suffix = re.search(
        r"(?:然后|接着|再|并且|并|直接|帮我|给我)*(?:播放|点开|打开|放|播|看)第([一二两三四五12345])(?:个|条|集|部)?(?:视频|结果|电影)?(?:吧|一下|就好)?$",
        q,
    )
    rank = int(suffix[1].translate(ORDINAL)) if suffix else 1
    if suffix is None:
        suffix = re.search(PLAY + r"(?:吧|一下)?$", q)
    if suffix and suffix.start():
        play = True
        q = trimmed(q[: suffix.start()])
        if re.search(r"(?:别|不要|不想|无需|不用|不准|不)$", q):
            return ("invalid", "没有播放，请只说要搜索的内容。")
    q = re.sub(r"^(?:一个|一部|一下|个|关于|有关|一条|一段|一下子)", "", q)
    movie = bool(re.search("电影|影片", q))
    q = trimmed(re.sub("(?:的?(?:相关)?(?:视频|影片|短视频|电影)|相关的?视频|的视频吧|的短片)$", "", q))
    if movie and q and "电影" not in q:
        q += " 电影"
    if (
        not q
        or len(q) > 110
        or q in ("视频", "一下", "一个", "第一个", "这个", "什么", "那个")
        or re.search(
            r"(?:播放|点开|放|播)第[零一二两三四五六七八九十0-9]+(?:个|条|集|部)?(?:视频|结果)?$", q
        )
        or re.search(
            r"[\r\n\t]|然后|并发|发给|再给|再帮|发消息|加好友|私信|打开网址|链接|https?[:：]|[.。]com\b|搜索一下怎么|不要|别播放|不播放|不要播放",
            q,
            re.I,
        )
    ):
        return ("invalid", "请只说一个搜索关键词。")
    return ("video", site, q, play and site in ("B站", "抖音"), rank)


def web_url(site, q):
    token = quote(q, safe="")
    return {
        "B站": "https://search.bilibili.com/"
        + ("all" if " 电影" in q else "video")
        + "?keyword="
        + token,
        "抖音": "https://www.douyin.com/search/" + token + "?type=video",
        "知乎": "https://www.zhihu.com/search?type=content&q=" + token,
        "小红书": "https://www.xiaohongshu.com/search_result?keyword=" + token,
        "百度": "https://www.baidu.com/s?wd=" + token,
        "谷歌": "https://www.google.com/search?q=" + token,
        "YouTube": "https://www.youtube.com/results?search_query=" + token,
    }[site]


def browse(site, q):
    return (
        subprocess.run(
            ["/usr/bin/open", web_url(site, q)],
            timeout=4,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def parse(text):
    if text.startswith(REVIEW):
        return
    raw = text.strip()
    if not raw:
        return
    if len(raw) > 600:
        return ("invalid", "请缩短这条指令。") if re.search("发|搜索|打开", raw) else None
    # Preserve the user's characters for messages. Prefixes are stripped only at the beginning.
    fold = raw.translate(FOLD).translate(WIDTH)
    force = FORCE.match(fold)
    lead = force or JARVIS.match(fold)
    if lead:
        raw = raw[lead.end() :]

    def polite(x):
        return x[POLITE.match(x.translate(FOLD)).end() :] if POLITE.match(x.translate(FOLD)) else x

    raw = polite(raw).strip().rstrip("。 ")
    prefix = next((s for s in PREFIXES if raw.translate(FOLD).startswith(s)), None)
    if prefix:
        raw = polite(raw[len(prefix) :].lstrip(TRIM))
    t = raw.translate(FOLD)
    s = clean(t)
    if not s or REJECT.match(s):
        return
    if (
        not force
        and not prefix
        and s
        in (
            "怎么用",
            "你能做什么",
            "你会什么",
            "你能干什么",
            "有哪些口令",
            "常用口令",
            "有哪些指令",
            "有什么指令",
            "怎么控制",
        )
    ):
        return ("help",)
    if SENSITIVE.search(s):
        return
    if UNSUPPORTED_AUDIO.match(s):
        return ("invalid", "本机不支持这条语音操作，未调用 Codex。")
    if s.startswith(("输入", "打字")):
        if lead and not force and not prefix:
            entry = local(raw)
            return ("key", entry) if entry else ("invalid", "请说要输入的文字。")
        return
    # Recipient-first variant such as 给小王发微信说我到了.
    other = re.fullmatch(
        r"(?:给|向)([\u3400-\u9fffA-Za-z0-9_.· -]{1,24}?)(?:发送|发)(?:一条|条|个)?(微信|飞书)(?:消息|信息)?(?:说|内容是|[，,：: ])*(.+)",
        t,
    )
    if other:
        raw = (
            "在"
            + other[2]
            + "给"
            + raw[other.start(1) : other.end(1)]
            + "发消息说"
            + raw[other.start(3) :]
        )
        t = raw.translate(FOLD)
    msg = parse_message(t, raw)
    if msg:
        return msg
    if REVOKE.search(s) and s not in KEYS:
        return
    if not prefix:
        result = media(t)
        if result:
            return result
        pick = re.fullmatch(
            r"(?:播放|点开|打开|放|看|选|就放|就选|就要)?(?:刚才的?|搜索结果中的?)?第([一二两三四五1-5])(?:个|条|部)(?:视频|结果|电影)?(?:就好|就行|吧|播放)?",
            s,
        )
        if pick:
            return ("pick", int(pick[1].translate(ORDINAL)))
    if s in CONFIRM and not prefix:
        return ("confirm",)
    title = re.sub(r"^(看看|看下|看一下|读一下|读出|告诉我)?(?:这一页|这页|本页|此页)", r"\1当前页面", s)
    if not force and TITLE.fullmatch(title):
        return ("title",)
    if not force and not prefix:
        clock = clock_request(s)
        if clock:
            return ("clock", clock)
        page = paging(s)
        if page:
            return page
        if re.fullmatch(
            r"(?:再|继续|直接)?(?:向|往|朝)[上下](?:翻动?|滚动?|滑动?)[零一二两三四五六七八九十百\d]+[页屏](?:吧|就好)?",
            s,
        ):
            return ("invalid", "一次可以翻 1 到 5 页。试试“往下翻两页”。")
        step = local(t)
        if step and step["action"] in ("press", "scroll"):
            return ("key", step)
        if s in KEYS:
            return ("key", dict(action="press", text=KEYS[s], effect="none"))
    if (
        not force
        and not prefix
        and s
        in (
            "播放暂停",
            "暂停播放",
            "继续播放",
            "暂停视频",
            "继续视频",
            "视频全屏",
            "全屏播放",
            "退出视频全屏",
            "静音视频",
            "取消视频静音",
            "快进五秒",
            "后退五秒",
            "快进5秒",
            "后退5秒",
        )
    ):
        return ("player", s)
    if re.search(
        r"^(?:打开|在|用|去|到|从|上|进入)?(?:微信|飞书|wechat|feishu|lark|抖音|b站|哔哩哔哩|bilibili|[a-z一-龥]{1,4}站)(?:上|里)?.*(?:搜索|查找|播放|私信|发消息|发信息|给.{1,18}发|发.{0,80}给)",
        s,
    ):
        return ("invalid", "未能确认应用、搜索词或联系人，请换个说法。")
    # 把…打开 must be a complete request. Do not reinterpret typed or quoted text.
    reverse = re.fullmatch(
        r"(?:把|将)(.{1,36}?)(?:给我|帮我)?(?:打开|启动|调出来)(?:一下)?(?:吧|呗|好吗)?", s
    )
    if reverse:
        if REVOKE.search(s) or re.search(
            r"不要|别|不|先|再|然后|顺便|并|打开|关闭|删|文件|消息|网页|链接", reverse[1]
        ):
            return ("invalid", "请只说要打开的软件名。")
        s = "打开" + reverse[1]
    # 要开 is an affirmative verb here, never a general fuzzy match for 打开.
    if s.startswith("要开") and s[2:] in BROWSER_NAMES:
        return ("app", BROWSER_NAMES[s[2:]])
    launch = re.fullmatch(
        OPEN
        + r"(?:一下|我的|一个)?(.{1,40}?)(?:(?:这个)?(?:应用程序|软件|客户端|应用|app))?(?:一下)?(?:吧|呗|好吗|好不好|就好)?",
        s,
    )
    if launch:
        name = launch[1]
        if name in BROWSER_NAMES:
            return ("app", BROWSER_NAMES[name])
        if name in ("冷气", "暖气", "空调"):
            return ("invalid", "未匹配到本机应用，未调用 Codex。")
        if name in UNCLEAR_BROWSER and not apps.lookup(name):
            return ("invalid", "没听清应用名，请说“打开浏览器”或“打开谷歌浏览器”。")
        if name in SPOKEN_BILI:
            name = "b站"
        if "地上" in name:
            return ("invalid", "未调用 Codex。请只说要打开的软件名。")
        if re.search(
            r"(然后|并且|接着|再)(?:帮我)?(?:输入|复制|点击|打开|标注|选择|比较|填入|计算|导出)", name
        ):
            return
        if name in ("新标签页", "新建标签页") or re.search("新标签页", name):
            return
        if apps.lookup(name):
            return ("app", name)
        if (
            prefix
            or BAD_APP.search(name)
            or not re.fullmatch(r"[a-z0-9一-龥+_-]{2,32}", name)
            or any(c in raw for c in "/\\:=@?？.。；;、，,")
            or s.startswith(("切换到", "切到", "切回"))
        ):
            return ("invalid", "未调用 Codex。没有匹配到明确的应用名。")
        return ("app", name)
    if (
        lead
        and not force
        and re.match(
            r"^(?:打开|开启|启动|切换|点击|关掉|关闭|输入|滚动|播放|暂停|按|向上|向下|搜索|给.{1,15}发|发送|新建|复制|粘贴)",
            s,
        )
    ):
        return ("invalid", "未调用 Codex。请说完整的本机操作。")
    if not prefix and re.match(
        r"^(?:在|打开|去|用).{1,10}(?:搜|找|播放|发消息|发信息|给.{1,15}发|发.+给)", s
    ):
        return ("invalid", "未匹配到本地指令，请说清应用和要做的事。")
    return None
