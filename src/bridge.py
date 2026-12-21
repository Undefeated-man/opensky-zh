"""A macOS launchd socket-activated adapter for Opensky. No global Codex changes."""

import ctypes
import hashlib
import json
import os
import re
import secrets
import select
import socket
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import app_index as apps
from model import MODEL_ID, infer
from routines import Routines
from routing import (
    SENSITIVE,
    clean,
    explicit,
    may_act,
    misheard,
    multi_step,
    needs_screen,
    route,
)
from settings import CONFIG

routines = Routines()
BASE = Path(__file__).resolve().parent
MODEL = "opensky-local-first"
LIMIT = 10 * 1024 * 1024
# Single-threaded service. Screen and request contents are never logged.
_recent = {}
_pending = {}
_question = None  # At most 20 seconds, in RAM, never includes a screenshot.


def clear_question():
    global _question
    _question = None


def stamp(value):
    return hashlib.sha256(value.encode()).digest()


def expire(now):
    for cache in (_recent, _pending):
        for k in list(cache):
            if cache[k][0] < now:
                del cache[k]


def log(mode, status, counts=None, start=None):
    # No paths, transcripts, answers, image data or secrets in usage logs.
    info = {
        "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "route": mode,
        "status": status,
    }
    if mode == "terra":
        info["model"] = MODEL_ID
    if counts is not None:
        info.update(counts)
    if start:
        info["seconds"] = round(time.monotonic() - start, 3)
    path = BASE / "usage.jsonl"
    if path.exists() and path.stat().st_size > 2000000:
        path.replace(BASE / "usage.previous.jsonl")
    with path.open("a") as out:
        out.write(json.dumps(info) + "\n")


def parse(messages):
    # Prior chats are never forwarded. Only assistant/tool replies after this user's command belong to it.
    end = len(messages) - 1
    if messages[end]["role"] != "user":
        raise ValueError("user")
    i = end
    prev = []
    while (
        i >= 3 and messages[i - 1].get("role") == "tool" and messages[i - 2].get("role") == "assistant"
    ):
        call = messages[i - 2]["tool_calls"][0]
        if call.get("id") != messages[i - 1].get("tool_call_id"):
            raise ValueError("tool")
        prev.insert(
            0,
            {
                "steps": json.loads(call["function"]["arguments"])["steps"],
                "status": str(messages[i - 1].get("content", ""))[:240],
            },
        )
        i -= 3
    original = messages[i]
    if original["role"] != "user":
        raise ValueError("history")
    body = original["content"]
    text = body if isinstance(body, str) else body[0]["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > 4800:
        raise ValueError("text")
    frame = messages[end]["content"]
    images = (
        [m["image_url"]["url"] for m in frame if m.get("type") == "image_url"]
        if isinstance(frame, list)
        else []
    )
    if len(images) > 1:
        raise ValueError("too many images")
    return text.strip(), images[0] if images else None, prev


def mac_step(step):
    # Opensky 0.9.7 arm64 passes a zero wheel delta. Only substitute a key
    # for foreground navigation. Never silently move it to another target.
    if (
        step.get("action") == "scroll"
        and step.get("dy")
        and step.get("x") is None
        and step.get("y") is None
    ):
        return dict(
            action="press",
            text="pagedown" if step["dy"] > 0 else "pageup",
            effect=step.get("effect", "none"),
        )
    return step


def respond(text, steps=None):
    message = {"role": "assistant", "content": text}
    if steps:
        message["tool_calls"] = [
            dict(
                id="call_" + secrets.token_hex(10),
                type="function",
                function=dict(
                    name="desktop", arguments=json.dumps({"steps": steps}, ensure_ascii=False)
                ),
            )
        ]
    return {
        "object": "chat.completion",
        "model": MODEL,
        "choices": [dict(index=0, message=message, finish_reason="tool_calls" if steps else "stop")],
    }


def reserve_lookup(name):
    # The adapter exits after 60 idle seconds. Preserve only short-lived app
    # fingerprints and timestamps across launches, never a model suggestion.
    path = BASE / "lookup-cooldown.json"
    now = time.time()
    rows = {}
    if path.exists() and path.stat().st_mtime > now - 600:
        items = json.loads(path.read_text())
        if not isinstance(items, dict):
            raise ValueError("cooldown")
        rows = {k: t for k, t in items.items() if isinstance(t, (int, float)) and now - 600 < t <= now}
    key = stamp("app:" + apps.key(name)).hex()
    if key in rows or any(t > now - 45 for t in rows.values()):
        return False
    rows[key] = now
    with tempfile.NamedTemporaryFile("w", dir=BASE, delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(rows, f)
            f.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return True


def app_miss(name, cancelled):
    # One text-only attempt. No image, contacts, path or local inventory in the prompt.
    zero = dict(input_tokens=0, cached_input_tokens=0, output_tokens=0)

    def skip(reason, answer):
        log("blocked", reason, zero)
        return respond(answer)

    if not CONFIG.codex_enabled or not CONFIG.codex_app_lookup:
        return skip("local_only_app", "本机没有找到这个应用，未请求 Codex。")
    start = time.monotonic()
    lock = BASE / "local-only-until"
    if cancelled() or (lock.is_file() and float(lock.read_text()) > time.time()):
        return skip("local_only_app", "本机找不到这个应用，未请求 Codex。")
    try:
        if not reserve_lookup(name):
            return skip("recent_lookup", "刚查过软件名，未重复调用 Codex。可以改说应用的完整名称。")
    except (ValueError, OSError):
        return skip("lookup_unavailable", "本机暂时无法检查重复请求，未调用 Codex。")
    if cancelled():
        return skip("cancelled_before_start", "已停止。")
    try:
        q = (
            "以下是口述的应用名称。只返回对应 Mac 软件的一个标准名称，不确定只答 NONE，不执行任何操作。名称「"
            + name
            + "」。"
        )
        alias, _, counts = infer("terra", q, None, (), False, cancelled)
        log("terra", "ok", counts, start)
    except Exception as ex:
        log("terra", type(ex).__name__, start=start)
        return respond("未找到软件，名称查询未成功，已停止。")
    label = alias.strip('「」“”"。 ')
    if (
        not cancelled()
        and re.fullmatch(r"[A-Za-z0-9一-龥 +._-]{1,52}", label)
        and label.lower() != "none"
        and not SENSITIVE.search(clean(label))
    ):
        found = apps.lookup(label)
        if len(found) == 1 and apps.launch(found[0]):
            return respond("已按别名请求打开" + label + "。")
    return respond("本机仍未找到对应应用，未安装或下载任何软件。")


def handle(body, cancelled=lambda: False):
    global _question
    if body.get("model") != MODEL:
        raise ValueError("model")
    text, image, prior = parse(body["messages"])
    zero = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
    now = time.monotonic()
    question = _question
    clear_question()
    if clean(text) == "确认调用":
        if prior:
            return respond("已执行本组操作，未再次调用 Codex。")
        if not question or question[0] <= now:
            log("blocked", "no_pending_task", zero)
            return respond("没有待确认的指令，未调用 Codex。")
        text = question[1]
    elif not prior:
        candidate = misheard(text)
        if candidate and CONFIG.codex_enabled:
            routines.message = None
            routines.search = None
            routines.next = None
            _question = (now + 20, candidate)
            log("blocked", "ask_locally", zero)
            return respond("是要“" + candidate + "”吗？若是，20 秒内说“确认调用”。")
    try:
        answer = routines.process(
            text,
            image,
            prior,
            body,
            respond,
            cancelled,
            mac_step,
            log,
            lambda name: app_miss(name, cancelled),
        )
        if answer is not None:
            return answer
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, IndexError, TypeError) as ex:
        log("blocked", "local_" + type(ex).__name__, zero)
        return respond("本机没能完成操作，已停止。")
    mode, step = route(text)
    if mode == "blocked":
        log(mode, "no_call", zero)
        # Short, local diagnostic for a misheard command. No transcript logging.
        heard = text.strip()
        if SENSITIVE.search(clean(heard)):
            return respond("可能涉及敏感信息，未调用 Codex。")
        if len(heard) <= 18 and all("\u3400" <= ch <= "\u9fff" or ch in "，。 " for ch in heard):
            return respond("未调用 Codex。听到“" + heard + "”，请换个说法。")
        return respond("未调用 Codex。本机没识别出指令，请换个说法。")
    if mode == "local":
        log(mode, "local", zero)
        if prior:
            return respond("本机指令已执行。")
        return respond("", [mac_step(step)])
    if mode != "terra":
        log("blocked", "model_not_allowed", zero)
        return respond("Opensky 只启用了 Terra，未调用其他模型。")
    if not CONFIG.codex_enabled:
        log("blocked", "codex_disabled", zero)
        return respond("未启用 Codex，只处理本地口令。")
    if needs_screen(text) and not CONFIG.codex_screenshots:
        log("blocked", "screen_disabled", zero)
        return respond("未允许发送屏幕，已停在本机。")
    # A timed local-only window is useful when testing live speech.
    lock = BASE / "local-only-until"
    if lock.is_file() and float(lock.read_text()) > time.time():
        log("blocked", "local_only_" + mode, zero)
        return respond("正在本机测试，没有发送屏幕或指令。")
    start = time.monotonic()
    expire(start)

    def skip(reason, message):
        log("blocked", reason, zero)
        return respond(message)

    if cancelled():
        return skip("cancelled_before_start", "已停止。")
    if needs_screen(text) and not image:
        return skip("no_frame", "没有新的画面，未调用 Codex。")
    key = stamp(clean(text))
    picture = stamp(image or "")
    if prior:
        if not multi_step(text) or len(prior) > 1:
            return skip("step_limit", "已执行本组操作，未继续调用 Codex。请核对结果。")
        call_id = body["messages"][-2].get("tool_call_id")
        pending = _pending.pop(call_id, None)
        if not pending or pending[1] != key or pending[3] != prior[0]["steps"]:
            return skip("unmatched", "已暂停，未匹配到本次操作。")
        if pending[2] == picture:
            return skip("same_frame", "画面没有变化，已停止重复调用。")
        if any(
            t in prior[0]["status"].lower()
            for t in ("failed", "blocked", "cancel", "error", "denied", "拒绝", "取消", "失败", "停止")
        ):
            return skip("action_failed", "操作没有完成，已停止重试。")
    elif key in _recent:
        return skip("repeat", "刚刚已收到这条请求，60 秒内不重复调用。")
    _recent[key] = (start + 60,)
    allowed = CONFIG.codex_suggest_actions and bool(body.get("tools")) and may_act(text)
    prompt = explicit(text) or text
    try:
        answer, steps, counts = infer(
            mode, prompt, image if needs_screen(text) else None, prior, allowed, cancelled
        )
        log(mode, "ok", counts, start)
        _recent[key] = (time.monotonic() + 60,)
        steps = [mac_step(s) for s in steps] if allowed else []
        if prior and steps and steps == prior[-1]["steps"]:
            return respond("上一组操作没有产生预期的变化，已停止重复。")
        result = respond(answer or ("正在操作" if steps else "没有足够信息，请补充要求。"), steps)
        if not prior and steps and multi_step(text):
            call = result["choices"][0]["message"]["tool_calls"][0]["id"]
            _pending[call] = (time.monotonic() + 55, key, picture, steps)
        return result
    except PermissionError:
        log(mode, "login_required", start=start)
        return respond("请检查 Codex 的 ChatGPT 登录状态。不会切到 API 付费。")
    except InterruptedError:
        log(mode, "cancelled", start=start)
        return respond("已停止。")
    except Exception as ex:
        log(mode, type(ex).__name__, start=start)
        return respond("本次 Codex 请求没有成功，已停止。请检查网络或订阅额度。")


class Adapter(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def allowed(self, endpoint):
        return (
            self.client_address[0] == "127.0.0.1"
            and self.headers.get("Host") == self.server.localaddr
            and not any(
                k in self.headers for k in ("Origin", "Referer", "Transfer-Encoding", "Sec-Fetch-Site")
            )
            and secrets.compare_digest(self.path.encode(), (self.server.root + endpoint).encode())
        )

    def reply(self, code, data):
        data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed("/models"):
            return self.reply(404, {})
        self.reply(200, {"data": [{"id": MODEL, "object": "model"}]})

    def do_POST(self):
        if not self.allowed("/chat/completions"):
            return self.reply(404, {})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= LIMIT:
                return self.reply(413, {})

            def closed():
                if not select.select([self.connection], [], [], 0)[0]:
                    return False
                return not self.connection.recv(1, socket.MSG_PEEK)

            req = json.loads(self.rfile.read(size))
            if closed():
                return
            answer = handle(req, closed)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            return self.reply(400, {})
        self.reply(200, answer)


def main():
    os.umask(0o077)
    root = json.loads((BASE / "local.json").read_text())["path"]
    # macOS keeps the loopback socket bound. The helper wakes on demand and exits when idle.
    fds = ctypes.POINTER(ctypes.c_int)()
    n = ctypes.c_size_t()
    err = ctypes.CDLL(None).launch_activate_socket(b"LocalOpensky", ctypes.byref(fds), ctypes.byref(n))
    if err or n.value != 1:
        raise RuntimeError("launchd socket unavailable")
    listener = socket.socket(fileno=fds[0])
    host, port = listener.getsockname()
    if host != "127.0.0.1":
        raise RuntimeError("Expected loopback")
    server = HTTPServer((host, port), Adapter, bind_and_activate=False)
    server.socket.close()
    server.socket = listener
    server.root = root
    server.localaddr = host + ":" + str(port)
    server.timeout = 10
    server.handle_error = lambda *a: None
    start = time.monotonic()
    while time.monotonic() - start < 60:
        if _question and _question[0] <= time.monotonic():
            clear_question()
        routines.expire()
        idle = max(0, 60 - (time.monotonic() - start))
        for entry in (routines.next, routines.message, routines.search):
            if entry:
                idle = min(idle, max(0, entry[0] - time.monotonic()))
        if _question:
            idle = min(idle, max(0, _question[0] - time.monotonic()))
        if select.select([listener], [], [], idle)[0]:
            server.handle_request()
            start = time.monotonic()
    server.server_close()


if __name__ == "__main__":
    main()
