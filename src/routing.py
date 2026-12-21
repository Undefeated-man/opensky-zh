"""Deterministic local-first routing. Only the current instruction can opt into Codex."""

import re
import unicodedata


def clean(s):
    return (
        re.sub(r"[\s,，。!！?？:：、·.]+", "", unicodedata.normalize("NFKC", s))
        .lower()
        .translate(
            str.maketrans(
                "確認調讓說話還帶啟轉將過頁檢視單並後詢個碼處張釋譯錯誤條這碼診斷較違場與應該聯願語種類彙欄識讀驗鏈變結價錢統兩從帳戶據內頁當鍵強轉優邊點頂業緩簡單應該總麼試開復製濫務臺帳錄貼刪轉覽應詢內詳幾個與別條給編瀏覽氣擊開啟滾動頁籤個畫應備錄鍵號顯計機讀這裡總結對較銷額螢錯誤報幫體複雜執說將選擇視窗軟標頭題篩選數據圖請換貼寫輸單資為麽網門現訊從組詳檔訴",
                "确认调让说话还带启转将过页检视单并后询个码处张释译错误条这码诊断较违场与应该联愿语种类汇栏识读验链变结价钱统两从账户据内页当键强转优边点顶业缓简单应该总么试开复制滥务台账录贴删转览应询内详几个与别条给编浏览气击开启滚动页签个画应备录键号显计机读这里总结对较销额屏错误报帮体复杂执说将选择视窗软标头题筛选数据图请换贴写输单资为么网门现讯从组详档诉",
            )
        )
    )


# Complete utterances only. Never infer a hotkey from a partial match.
SHORTCUTS = {
    "ctrl+tab": "下一个标签页|下个标签页|切换标签页|切到下一个标签|下一个标签|切换到下一个标签页|下一个选项卡|切到下一个标签页",
    "ctrl+shift+tab": "上一个标签页|上个标签页|上一个标签|切换到上一个标签页|上一个选项卡",
    "primary+t": "新建标签页|先建标签页|新开标签页|开新标签页|打开新标签页|新建一个标签页|开个新标签页|新建标签|打开新标签|新建选项卡",
    "primary+l": "地址栏|选中地址栏",
    "primary+f": "查找|页内查找|在页面中查找",
    "primary+down": "到底部|滚动到底部|滚动到页面底部|到页面底部|滚到底|跳到底部|到页尾",
    "primary+up": "滚动到顶部|滚动到页面顶部|到页面顶部|回到顶部|返回顶部|到页首",
    "primary+a": "全选|全部选中|选择全部",
    "primary+c": "复制|复制选中内容|复制选中的文字",
    "primary+=": "放大|放大页面|放大网页|放大一点",
    "primary+-": "缩小|缩小页面|缩小网页|缩小一点",
    "primary+0": "恢复缩放|重置缩放",
    "primary+tab": "切换应用|切换应用程序",
    "left": "按向左键|按左键|向左键|按左方向键",
    "right": "按向右键|按右键|向右键|按右方向键",
    "up": "按向上键|向上键",
    "down": "按向下键|向下键",
    "pageup": "向上翻页|上一页|往上翻页",
    "pagedown": "向下翻页|下一页|往下翻页",
    "escape": "按退出键|按esc|按下esc",
}
APPS = {
    "notes": "备忘录",
    "calculator": "计算器|计算机",
    "browser": "浏览器|safari",
    "chrome": "谷歌浏览器|谷歌chrome|chrome",
    "calendar": "日历",
    "settings": "设置|系统设置",
    "music": "音乐",
    "textedit": "文本编辑|文本编辑器",
    "files": "访达|finder",
}


def local(text):
    name = re.sub(r"^(?:麻烦你|请你|请|帮我|麻烦)?(?:帮我)?", "", clean(text))
    # Normalize script and the common 页/也 and 页/夜 homophones in *navigation* only.
    name = re.sub("标签[也夜业译]$", "标签页", name)
    name = re.sub("(?:夜|椰|页|叶)面", "页面", name)
    name = name.replace("切缓到", "切换到").replace("王页", "网页")
    for key, options in SHORTCUTS.items():
        if name in options.split("|"):
            return dict(action="press", text=key, effect="none")
    for app, options in APPS.items():
        if re.fullmatch(r"(?:打开|启动|开启)(?:" + options + ")", name):
            return dict(action="open", text=app, effect="none")
    scroll = re.fullmatch(r"(?:往|向)?([上下])(?:滚动|滚|滑动|滑)(一点|一些|一下|一页)?", name)
    if scroll:
        return dict(
            action="scroll",
            dy=(200 if scroll[2] in ("一点", "一些") else 600) * (1 if scroll[1] == "下" else -1),
            effect="none",
        )
    entry = re.fullmatch(
        r"(?:请|请帮我|帮我)?(?:输入文字|输入文本|输入|打字|輸入文字|輸入)[：:，, ]?(.{1,500})",
        text.strip(),
    )
    if entry:
        return dict(action="type", text=entry[1], effect="none")
    return None


# No model is used for classification. In particular the screenshot, ASR hints
# and previous conversation do not affect cloud eligibility.
PREFIXES = ("看屏幕", "智能处理", "深入分析")
POLITE = re.compile(r"^(?:请帮我|帮我|请你|请|麻烦你|给我)?")
REVOKE = re.compile(
    r"取消|停下|停止|算了|不用了|先别|不开启|仅本地|只在本机|只用本地|离线|撤销|不需要|禁止|(?:不|别|勿|无需)(?:要|用|准|想|许)?(?:再|去|给我)?(?:联网|用|发|上|转|提交|调用|跑|走|让|接入|处理|分析|操作|执行|打开|读|看|动|点|传|接|分享|交|请求|请|消耗|烧|花|访问|连接|codex|ai)|不要|别再|stop|cancel"
)
SENSITIVE = re.compile(
    r"密码|口令|验证码|密钥|助记词|银行卡|支付码|私钥|通行密钥|登录凭证|授权码|apikey|accesstoken|password|one.time.code",
    re.I,
)
SINGLE = re.compile(
    r"^(?:请|帮我|先|再|麻烦)?(?:打开|启动|开启|关闭|退出|关掉|新建|切换|按|点|双击|右击|复制|粘贴|黏贴|剪切|全选|选择|刷新|返回|回到|前进|后退|滚|放大|缩小|翻页|滑动|向[上下左右]|往[上下左右]|上一|下一|显示编号|隐藏编号|输入|打字|播放|暂停|截图|最小化|最大化|锁屏|删除|清空|粘帖|拷贝|保存)"
)
MULTI = re.compile(
    r"^(?:先)?(?:打开|复制|选择|切换|点击|在|从|把|查找|提取|整理|比较|填写|输入|滚动|选中).{1,70}(?:然后|接着|并且|再|并)(?:把|将|帮我)?(?:打开|复制|切换|粘贴|点击|输入|导出|整理|比较|填入|核对|检查|查找|选中|标注|搜索|总结|提取|计算|统计|汇总|保存).{1,80}$"
)
VISUAL = re.compile(
    r"解释|翻译|识别|读出|读取|看看|告诉我|显示的|是什么|什么意思|是什么意思|在哪|哪个|哪里|什么问题|什么原因|多少|哪一|哪家|哪里有|指出|标出|描述|怎么回事|如何|为什么|怎么解决|总结|帮我看"
)
PROCESS = re.compile(
    r"比较|对比|分析|整理|汇总|筛选|提取|计算|统计|核对|总结|归纳|规划|检查|分类|匹配|判断|找出|排序|生成|填写|导出|翻译|标注|标出|查找|列出|定位|写入|验证|搜索|填入|同步|合并"
)
DEEP = re.compile(
    r"原因|异常|错误|问题|代码|表格|数据|算法|报错|这张表|这段|结果|差异|崩溃|失败|性能|趋势|日志|方案|漏洞|风险|为什么|哪里|诊断|找出|检查|计算|核对|推理|分析|逻辑"
)
# Only a literal leading request is an override. Never guess a product name
# from a near-homophone in ambient speech. Keep the original task unmodified.
FORCE = re.compile(
    r"^\s*[让讓]\s*[,、]?\s*co\s*[-‐‑]?\s*de\s*x(?![a-zA-Z0-9_-])(?:\s|[，。！：、,:.!?？…])*", re.I
)
# A name in ordinary conversation is not authorization. Require an exact
# standalone prefix + actionable Chinese request in the same utterance.
JARVIS = re.compile(
    r"^\s*(?:[贾賈]\s*[維维]\s*斯|jarvis)(?![a-z0-9_-])(?:[\s，。！：、,:.!?？…])*", re.I
)
JARVIS_REQUEST = re.compile(
    r"^(?:打开|启动|总结|看看|读出|解释|翻译|分析|比较|对比|检查|整理|统计|提取|核对|查找|寻找|识别|讲|说一下|告诉我|读一下|写|这是什么|现在几点|怎么|为什么|能不能|能否|能帮我|执行|切换|点击|输入|计算|看一下|看下|看屏幕|关掉|关闭|搜索|诊断|找出|重构|标出|标注|给我|如何|把这|把当前|列出|判断|概括|描述|请问|查一下)"
)


def jarvis_task(text):
    normalized = unicodedata.normalize("NFKC", text)
    m = JARVIS.match(normalized)
    if not m:
        return None
    rest = normalized[m.end() :].strip()
    simple = POLITE.sub("", clean(rest))
    if not JARVIS_REQUEST.match(simple):
        return None
    return rest


def explicit(text):
    m = FORCE.match(unicodedata.normalize("NFKC", text))
    if m:
        return unicodedata.normalize("NFKC", text)[m.end() :].strip()
    return jarvis_task(text)


# ASR near-misses are only invitations to ask a local question. They do
# not enter route() as authorizations. Restrict the suggestion to observed
# spellings with a leading 让 and a concrete, non-sensitive task.
SUSPECT = re.compile(
    r"^\s*[让讓]\s*(?:toldex|toldx|co\.x|cozix|podex|covx|covux|codux)(?:\s|[，。！：、,:.!?？…])*([一-龥].{1,150})$",
    re.I,
)
REVIEW = "语音待确认："


def misheard(text):
    # Local-only review of differing transcripts. The marker never initiates a request.
    if text.startswith(REVIEW):
        spoken = text[len(REVIEW) :].strip()
        if len(spoken) <= 160 and jarvis_task(spoken) and route(spoken)[0] == "terra":
            return spoken
        return None
    match = SUSPECT.fullmatch(unicodedata.normalize("NFKC", text.strip()))
    if not match:
        return
    candidate = "让 Codex " + match[1].strip()
    if route(candidate)[0] == "terra":
        return candidate


def authorized(text):
    # Phrases only control eligibility and desktop permissions. No model selection.
    cmd = explicit(text)
    if cmd is not None:
        task = POLITE.sub("", clean(cmd))
        return "explicit", task
    s = POLITE.sub("", clean(text))
    for prefix in PREFIXES:
        if s.startswith(prefix):
            return prefix, POLITE.sub("", s[len(prefix) :])
    return None, ""


def route(text):
    cmd = explicit(text)
    if cmd is not None:
        _, t = authorized(text)
        if (
            len(t) < 2
            or len(t) > 1200
            or not re.search("[a-z0-9一-龥]", t)
            or re.fullmatch(
                "一下|一下子|那个|那个啥|这个|帮我|想想|等下|试试|等等|一下吧|呃+|嗯+|啊+|怎么用|是什么意思",
                t,
            )
            or REVOKE.search(t)
            or SENSITIVE.search(t)
            or re.match("^(?:别|不必|无需|别再|等等|先别)", t)
        ):
            return "blocked", None
        return "terra", None
    step = local(text)
    if step:
        return "local", step
    mode, task = authorized(text)
    if (
        not mode
        or len(task) < 4
        or len(task) > 1200
        or REVOKE.search(task)
        or SENSITIVE.search(task)
        or any(key in task for key in PREFIXES)
    ):
        return "blocked", None
    # The user may accidentally add a cloud prefix to a navigation command.
    # Only treat fully recognized navigation as local. Never reconstruct dictated text.
    multi = bool(MULTI.search(task))
    if not multi:
        action = local(task)
        if action and action["action"] != "type":
            return "local", action
        if action or SINGLE.search(task):
            return "blocked", None
    # A model name alone, filler, background chatter and raw questions are not opt-in.
    if re.match(
        r"^(?:不要|别|不想|不用|举个例子|比如|这句话|用法|我们|我先|我想|你说|算了|说的|没事|测试口令|我刚才|说一下口令)",
        task,
    ):
        return "blocked", None
    if mode == "看屏幕" and VISUAL.search(task):
        return "terra", None
    if mode == "智能处理" and (PROCESS.search(task) or multi):
        return "terra", None
    if mode == "深入分析" and DEEP.search(task):
        return "terra", None
    return "blocked", None


def may_act(text):
    mode, t = authorized(text)
    if explicit(text) is not None and not re.search(
        "只读|不操作|只需|只要|不执行|别动|怎么|如何|为什么", t
    ):
        return bool(
            SINGLE.search(t)
            or MULTI.search(t)
            or re.search("填入|写入|标注|标出|执行|切换到|导出到|粘贴到", t)
        )
    if mode != "智能处理" or re.search("只读|只需|只要|不要|不操作|只告诉|不许|禁止|无需", t):
        return False
    return bool(
        MULTI.search(t)
        or re.search("标注|标出|填入|写到|写入|粘贴到|填写|复制到|输入到|保存到|导出到", t)
    )


def multi_step(text):
    mode, t = authorized(text)
    return mode in ("智能处理", "explicit") and may_act(text) and bool(MULTI.search(t))


def needs_screen(text):
    # Simple explicit requests to Codex can use words alone.
    cmd = explicit(text)
    if cmd is None:
        return True
    _, task = authorized(text)
    if re.fullmatch(r"(?:打开|启动|开启)(?:计算器|浏览器|备忘录|日历|设置|chrome|访达)", task):
        return False
    return not bool(
        re.match(r"^(?:说|讲|写一首|写一个|写一段|算一下|回答|告诉我|翻译成)", task)
        and not re.search(
            "屏|窗口|页面|画面|桌面|这里|这个|这些|当前|上面|下方|左侧|右侧|选中|图中|表中|文档|内容|这段|图里|刚才|标题",
            task,
        )
    )
