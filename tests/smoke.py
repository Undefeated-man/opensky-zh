"""Real macOS integration test in a temporary home. No live preferences or client actions."""

import argparse
import http.client
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(repo), str(repo / "src")]
import daily  # noqa: E402
import manage as m  # noqa: E402


def post(port, path, ctype, data):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=26)
    try:
        c.request("POST", path, data, {"Content-Type": ctype})
        res = c.getresponse()
        assert res.status == 200, res.status
        return json.loads(res.read(65536))
    finally:
        c.close()


def submit(layout, text):
    state = json.loads((layout.root / "local.json").read_bytes())
    body = {"model": m.MODEL, "messages": [{"role": "user", "content": text}]}
    result = post(
        state["port"], state["path"] + "/chat/completions", "application/json", m.json_bytes(body)
    )
    return result["choices"][0]["message"]["content"]


def transcribe(layout, wav):
    boundary = secrets.token_hex(12)
    audio = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="command.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode()
        + wav
        + f"\r\n--{boundary}--\r\n".encode()
    )
    port = int((layout.root / "speech-port").read_text())
    return post(port, "/inference", "multipart/form-data; boundary=" + boundary, audio)["text"]


def run(tmp, cfg, second, wave):
    layout = m.Layout(tmp, "local.opensky.zh.test." + secrets.token_hex(7))
    prefs = {
        "provider": "previous",
        "models": {"custom": "previous-model", "other": "keep"},
        "reviewMode": "matters",
        "shortcut": "Alt+Shift+B",
        "autoListen": False,
    }
    original = m.json_bytes(prefs)
    m.atomic(layout.prefs, original)
    assert not any(map(m.registered, layout.labels))
    try:
        m.provision(layout, cfg, True)
        assert "现在是" in submit(layout, "现在几点了")
        assert "未启用" in submit(layout, "让 Codex 讲个笑话")
        if wave:
            text = transcribe(layout, wave)
            print(cfg.speech_engine, "识别结果", text[:26])
            assert text.strip()
        if second:
            m.configure(layout, second, True)
            assert "现在是" in submit(layout, "现在几点了")
            if wave:
                text = transcribe(layout, wave)
                print(second.speech_engine, "识别结果", text[:26])
                assert daily.parse(text) == ("pick", 2)
        events = [json.loads(line) for line in (layout.root / "usage.jsonl").read_text().splitlines()]
        assert all(row["route"] in ["blocked", "local"] for row in events)
        m.uninstall(layout, True)
        assert not any(map(m.registered, layout.labels))
        assert layout.prefs.read_bytes() == original
        assert not layout.launcher.exists()
        print("隔离验证通过。原偏好逐字节恢复，测试服务已卸载。")
    finally:
        m.stop(layout, layout.labels)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dual-config", type=Path)
    parser.add_argument(
        "--wav", type=Path, help="内容为“第二个就好”的 16 kHz 单声道 PCM16 WAV，仅本地转写"
    )
    parser.add_argument("--app", default="/Applications/Opensky.app")
    args = parser.parse_args()
    cfg = m.Settings(opensky_app=args.app)
    m.check(cfg)
    second = m.read_config(args.dual_config) if args.dual_config else None
    if second:
        assert second.speech_engine == "dual" and not second.codex_enabled
        m.check(second)
    with tempfile.TemporaryDirectory(prefix="opensky-zh-smoke-") as tmp:
        run(Path(tmp), cfg, second, args.wav.read_bytes() if args.wav else None)
