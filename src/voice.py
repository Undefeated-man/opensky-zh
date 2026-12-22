"""Local-only Whisper endpoint for the signed Opensky app. No model credentials or screenshots."""

import ctypes
import http.client
import io
import json
import os
import re
import secrets
import select
import socket
import subprocess
import time
import wave
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import daily
from routing import clean, local
from settings import CONFIG

ROOT = Path(__file__).resolve().parent

VENDOR = CONFIG.vendor
VOCAB = CONFIG.whisper_prompt
LIMIT = 5 * 1024 * 1024


def command(text):
    # The macOS ARM64 wheel declaration in 0.9.7 loses its first delta.
    # Only rewrite a complete launch or navigation command. Dictation/negation/AI go unchanged.
    name = clean(text)
    if not name or name == clean(VOCAB):
        return ""
    a = local(text)
    if a is None or a["action"] == "open":
        parsed = daily.parse(text)
        if parsed == ("app", "浏览器"):
            # Chrome has an exact native command. The generic Opensky
            # "open browser" shortcut would force Safari on macOS.
            return "打开 Chrome" if daily.chrome_is_default() else "打开浏览器"
        if parsed == ("app", "chrome"):
            return "打开 Chrome"
        if parsed and parsed[0] == "key":
            a = parsed[1]
    if a and a["action"] == "scroll":
        return "page down" if a["dy"] > 0 else "page up"
    if a and a["action"] == "press" and a["text"] in ("pageup", "pagedown"):
        return "page down" if a["text"] == "pagedown" else "page up"
    # Only navigation keys recognized by the packaged local client. Other
    # tasks keep the original transcript, including any dictated payload.
    if (
        a
        and a["action"] == "press"
        and a["text"]
        in (
            "ctrl+tab",
            "ctrl+shift+tab",
            "primary+up",
            "primary+down",
            "primary+=",
            "primary+-",
            "primary+0",
        )
    ):
        return "press " + a["text"]
    if name in ("scrolldown", "scrollup"):
        return "page " + name[6:]
    return text


class Engine:
    child = None

    def close(self):
        if not self.child:
            return
        self.child.stdin.close()
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child = None

    def call(self, path, data=None, boundary=""):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10 if data else 0.4)
        try:
            c.request(
                "POST" if data else "GET",
                self.secret + path,
                data,
                {"Content-Type": "multipart/form-data; boundary=" + boundary} if data else {},
            )
            res = c.getresponse()
            if res.status != 200:
                raise ValueError("recognizer not ready")
            return json.loads(res.read(65536))
        finally:
            c.close()

    def start(self):
        if self.child and self.child.poll() is None:
            return
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.secret = "/" + secrets.token_hex(24)
        args = [
            str(VENDOR / "whisper-server"),
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--request-path",
            self.secret,
            "--model",
            str(CONFIG.whisper),
        ]
        self.child = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=VENDOR
        )
        until = time.monotonic() + 6
        while time.monotonic() < until and self.child.poll() is None:
            try:
                if self.call("/health").get("status") == "ok":
                    return
            except (OSError, ValueError, http.client.HTTPException):
                pass
            time.sleep(0.06)
        self.close()
        raise RuntimeError("local speech offline")

    def transcribe(self, wav, language):
        text = self.decode(wav, language, VOCAB)
        guess = daily.browser_guess(text) if language == "zh" else None
        if guess:
            # Supply vocabulary only, never a complete launch instruction.
            second = self.decode(
                wav,
                language,
                "浏览器，Chrome，谷歌浏览器，Google Chrome，Safari，计算器，打开，切换，滚动。",
            )
            text = daily.confirm_browser(guess, second)
        return command(text)

    def decode(self, wav, language, hint):
        self.start()
        boundary = "osvoice" + secrets.token_hex(20)
        sep = ("--" + boundary + "\r\nContent-Disposition: form-data; name=").encode()
        parts = [
            sep + b'"file"; filename="command.wav"\r\nContent-Type: audio/wav\r\n\r\n' + wav + b"\r\n"
        ]
        fields = {
            "temperature": "0",
            "translate": "false",
            "response_format": "json",
            "language": language,
        }
        if language == "zh" and hint:
            fields["prompt"] = hint
        for k, v in fields.items():
            parts.append(sep + ('"' + k + '"\r\n\r\n' + v + "\r\n").encode())
        parts.append(("--" + boundary + "--\r\n").encode())
        text = self.call("/inference", b"".join(parts), boundary)["text"].strip()
        return text


def parse(typ, body):
    if "\n" in typ or "\r" in typ or len(typ) > 220:
        raise ValueError()
    msg = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + typ.encode() + b"\r\n\r\n" + body
    )
    if not msg.is_multipart() or msg.defects or len(msg.get_payload()) > 10:
        raise ValueError()
    parts = {
        p.get_param("name", header="Content-Disposition"): p.get_payload(decode=True)
        for p in msg.iter_parts()
    }
    audio = parts["file"]
    with wave.open(io.BytesIO(audio), "rb") as stream:
        if (stream.getsampwidth(), stream.getnchannels(), stream.getframerate()) != (2, 1, 16000):
            raise ValueError("wav")
        frames = stream.getnframes()
        if frames > 16000 * 130 or frames < 100 or len(stream.readframes(frames)) != frames * 2:
            raise ValueError("duration")
    lang = parts.get("language", b"auto").decode("ascii")
    if not re.fullmatch(r"auto|[a-z]{2,3}", lang):
        raise ValueError()
    return audio, "zh" if lang in ("auto", "zh") else lang


class Speech(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def permitted(self, path):
        return (
            self.client_address[0] == "127.0.0.1"
            and self.path == path
            and self.headers.get("Host") == self.server.addr
            and not any(
                k in self.headers for k in ("Origin", "Referer", "Sec-Fetch-Site", "Transfer-Encoding")
            )
        )

    def reply(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.permitted("/health"):
            return self.reply(404, {})
        try:
            self.server.engine.start()
        except Exception:
            return self.reply(503, {})
        self.reply(200, {"status": "ok"})

    def do_POST(self):
        if not self.permitted("/inference"):
            return self.reply(404, {})
        try:
            if self.headers.get_content_type() != "multipart/form-data":
                return self.reply(415, {})
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= LIMIT:
                return self.reply(413, {})
            wav, lang = parse(self.headers["Content-Type"], self.rfile.read(n))
        except Exception:
            return self.reply(400, {})
        try:
            text = self.server.engine.transcribe(wav, lang)
        except Exception:
            self.server.engine.close()
            return self.reply(503, {})
        self.reply(200, dict(text=text))


def serve():
    os.umask(0o077)
    fds = ctypes.POINTER(ctypes.c_int)()
    count = ctypes.c_size_t()
    if (
        ctypes.CDLL(None).launch_activate_socket(b"LocalSpeech", ctypes.byref(fds), ctypes.byref(count))
        or count.value != 1
    ):
        raise RuntimeError("missing launch socket")
    sock = socket.socket(fileno=fds[0])
    host, port = sock.getsockname()
    if host != "127.0.0.1":
        raise ValueError("unexpected listener")
    server = HTTPServer((host, port), Speech, bind_and_activate=False)
    server.socket.close()
    server.socket = sock
    server.addr = host + ":" + str(port)
    server.handle_error = lambda *args: None
    server.engine = Engine()
    if CONFIG.speech_engine != "whisper":
        from recognizer import Recognizer

        server.engine = Recognizer(CONFIG.speech_engine, server.engine, command)
    try:
        while select.select([sock], [], [], CONFIG.speech_idle_seconds)[0]:
            server.handle_request()
    finally:
        server.engine.close()
        server.server_close()


if __name__ == "__main__":
    serve()
