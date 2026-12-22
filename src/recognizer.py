"""Offline ASR adapters, selected only for Chinese voice input."""

import io
import os
import re
import wave

import app_index as apps
import daily
import routing as rules
from settings import CONFIG

ROOT = CONFIG.models
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
HINT = "贾维斯，Opensky，Codex，微信，飞书，抖音，B站，哔哩哔哩，剪映，词典，访达，百度网盘，QQ音乐，计算器，浏览器，打开，搜索，播放，滚动，标签页，屏幕，消息。"


# Only a plausible mixed-language launch gets this vocabulary on pass two.
BROWSER_HINT = HINT.replace("浏览器，", "浏览器，谷歌浏览器，Google Chrome，Chrome，")


def decode_pcm(raw):
    import numpy as np

    with wave.open(io.BytesIO(raw), "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    return data


def immediate(text):
    step = rules.local(text)
    if step and step.get("action") in ("press", "scroll", "open"):
        return True
    task = daily.parse(text)
    if not task:
        return False
    if task[0] == "app":
        return len(apps.lookup(task[1])) == 1
    return task[0] in ("title", "pick", "clock", "pages", "help") or (
        task[0] == "key" and task[1].get("action") in ("press", "scroll")
    )


def agreement(first, second):
    # Narrow, paired corrections only. Never turn a stray name into an order.
    a, b = rules.clean(first), rules.clean(second)
    # A damaged opening verb in one transcript is usable only if the
    # other contains 打开 and the target is present in the app index.
    m = re.fullmatch(r"(?:贾维斯)?(?:帮我|帮忙)?找开([a-z0-9一-龥]{2,18})", b)
    if m and len(apps.lookup(m[1])) == 1 and a.endswith("打开" + m[1]):
        return "打开" + m[1]
    if re.fullmatch(r"(贾维斯)?(?:帮我|帮忙)?打开分书", a) and b.endswith("找开飞书"):
        return "打开飞书"
    if re.fullmatch(r"(贾维斯)?(?:帮我|帮忙)?(?:展开|打开)b战", a) and b.endswith(
        ("打开闭上", "打开闭战")
    ):
        return "打开B站"
    return None


def declined(s):
    # A wake word or polite lead-in must not hide a refusal from either pass.
    s = rules.JARVIS.sub("", s, count=1)
    s = daily.POLITE.sub("", s, count=1)
    return re.match(r"^(?:我)?(?:不要|别|先别|不用|不想|不准|取消|停止|先不)", s)


def combine(first, second):
    """Both ASRs are local. A veto can only remove permission, never grant it."""
    if immediate(first):
        return first
    a, b = rules.clean(first), rules.clean(second)
    if not b or b == rules.clean(HINT):
        return ""
    first_step = rules.local(first)
    if first_step and first_step.get("action") == "type":
        step = rules.local(second)
        return second if step and step.get("action") == "type" else first
    if (
        rules.SENSITIVE.search(a)
        or rules.SENSITIVE.search(b)
        or re.match(
            r"^(?:我|你刚|你说|听见|他说|她说|举例|比如|如果|输入|写下|不要|别|先别|不用|取消|停止)", a
        )
        or declined(a)
        or declined(b)
    ):
        return "本机取消操作"
    da, db = daily.parse(first), daily.parse(second)
    # A message preview does not authorize sending. Negation inside the body
    # (e.g. 会议取消了) is content when both transcripts agree on the envelope.
    if da and da[0] == "message" and db and db[0] in ("message", "invalid"):
        if db[0] == "message" and da[1:3] != db[1:3]:
            return "联系人未确认"
        if db[0] == "invalid" and (rules.clean(da[1]) not in b or rules.clean(da[2]) not in b):
            return "联系人未确认"
        if not re.search(r"(?:取消发送|不要发|别发|停止发送|先别|先不发|不发了)", a + b):
            return second if db[0] == "message" else first
    if (
        rules.SENSITIVE.search(a)
        or rules.REVOKE.search(a)
        or re.match(
            "^(?:不要|别|我没|没有让|我刚才|刚才说|假如|不想让|不要让|先别|别叫|不用|停止|取消)", a
        )
    ):
        return "本机取消操作"
    if rules.SENSITIVE.search(b) or rules.REVOKE.search(b):
        return "本机取消操作"
    guess = daily.browser_guess(first)
    if guess:
        return daily.confirm_browser(guess, second)
    paired = agreement(first, second)
    if paired:
        return paired
    if da and da[0] == "video" and (not db or db[0] == "invalid"):
        return first
    if db and db[0] == "message":
        if not da or da[0] != "message" or da[1:3] != db[1:3]:
            return "联系人未确认"
        return second
    if db and db[0] in ("video", "title", "invalid", "pick", "player", "clock", "help"):
        return second
    if db and db[0] == "pages":
        direction = "下" if db[1] == "pagedown" else "上"
        if direction not in a or ("上" in a and "下" in a):
            return "滚动方向未确认"
        return second
    if db and db[0] == "key" and db[1].get("action") == "type":
        return second if da and da[0] == "key" and da[1].get("action") == "type" else "未确认输入内容"
    if db and db[0] == "confirm":
        return second if da == db else "未确认发送"
    if db and db[0] == "app":
        if apps.lookup(db[1]):
            if da and da[0] == "app" and not apps.lookup(da[1]) and apps.key(da[1]) != apps.key(db[1]):
                if (apps.key(da[1]), apps.key(db[1])) not in (("访答", "访达"),):
                    return "应用名称未确认"
            return second
        if da != db:
            return "应用名称未确认"
        return second
    if da and da[0] in ("app", "video", "message", "confirm") and not db:
        return "本机未确认指令"
    step = rules.local(second)
    if db and db[0] == "key":
        step = db[1]
    if step:
        if step.get("text") in ("primary+up", "primary+down"):
            # Page extremes must be unambiguous. An uncertain direction is not a key press.
            top = bool(re.search("顶|页首|最上", a))
            bottom = bool(re.search("底|页尾|最下", a))
            if top == bottom or top != (step["text"] == "primary+up"):
                return "滚动方向未确认"
        if step.get("action") == "scroll" or step.get("text") in ("pageup", "pagedown"):
            opposite = "上" if step.get("dy", 0) > 0 or step.get("text") == "pagedown" else "下"
            if re.search("(?:向|往|朝)" + opposite + "|" + opposite + "一?[页屏]", a):
                return "滚动方向未确认"
    if db and db[0] == "key":
        return second
    if rules.route(second)[0] == "terra" and re.search(
        "^(?:我|你刚|你说|听见|他说|她说|举例|比如|如果|输入|写下)", a
    ):
        return "本机未确认调用"
    if rules.jarvis_task(second) and rules.route(second)[0] == "terra" and a != b:
        # Do not send a screen to Terra when local recognizers disagree.
        return rules.REVIEW + second
    return second


class Recognizer:
    def __init__(self, model, fallback, normalize):
        self.model = model
        self.fallback = fallback
        self.normalize = normalize
        self.rec = None

    def start(self):
        if self.rec is not None:
            return
        if self.model == "dual":
            self.fast = Recognizer("sense", self.fallback, self.normalize)
            self.full = Recognizer("qwen", self.fallback, self.normalize)
            self.fast.start()
            # raw_text starts Qwen once, only if a second pass is needed.
            self.rec = True
        elif self.model == "sense":
            import sherpa_onnx

            self.rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(ROOT / "sense/model.int8.onnx"),
                tokens=str(ROOT / "sense/tokens.txt"),
                num_threads=4,
                language="auto",
                provider="cpu",
                use_itn=True,
            )
        elif self.model == "qwen":
            from mlx_qwen3_asr import Session

            self.rec = Session(model=str(ROOT / "qwen"))
        else:
            raise ValueError("Unknown speech model")

    def raw_text(self, wav, hint=HINT, pad=False):
        self.start()
        if self.model == "dual":
            first = self.fast.raw_text(wav)
            if immediate(first):
                return first
            if daily.browser_guess(first):
                return combine(first, self.full.raw_text(wav, hint=BROWSER_HINT))
            result = combine(first, self.full.raw_text(wav))
            # The streaming client may submit a short name after just 120 ms
            # of quiet. Retry only an unresolved launch, never a veto, a real
            # app or a successful command. Synthetic silence adds no timer.
            if (
                result in ("", "本机未确认指令")
                and len(wav) <= 64044
                and re.fullmatch(r"(?:打开|要开|启动|开启)[a-z0-9一-龥]{0,8}", rules.clean(first))
                and not rules.REVOKE.search(rules.clean(first))
                and not rules.SENSITIVE.search(rules.clean(first))
            ):
                retry = self.fast.raw_text(wav, pad=True)
                guess = daily.browser_guess(retry)
                if guess:
                    second = self.full.raw_text(wav, hint=BROWSER_HINT, pad=True)
                    return daily.confirm_browser(guess, second)
            return result
        data = decode_pcm(wav)
        if pad:
            import numpy as np

            data = np.pad(data, (0, 6400))  # 400 ms at 16 kHz
        if self.model == "sense":
            s = self.rec.create_stream()
            s.accept_waveform(16000, data)
            self.rec.decode_stream(s)
            text = s.result.text
        elif self.model == "qwen":
            text = self.rec.transcribe(
                data,
                language="Chinese",
                context=hint,
                max_new_tokens=min(512, max(80, int(len(data) / 16000 * 13))),
            ).text
        if self.model == "qwen":
            # Low-confidence speech sometimes echoes the last part of the vocabulary.
            words = rules.clean(text)
            if len(words) >= 10 and rules.clean(hint).endswith(words):
                return ""
        return text.strip()

    def transcribe(self, wav, language):
        if language != "zh":
            return self.fallback.transcribe(wav, language)
        text = self.raw_text(wav)
        if text.rstrip("。 .") == HINT.rstrip("。 ."):
            return ""
        return self.normalize(text)

    def close(self):
        self.rec = None
        if self.model == "dual":
            self.fast = self.full = None
        self.fallback.close()
