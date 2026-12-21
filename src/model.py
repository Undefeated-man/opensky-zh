"""Use the signed-in local CLI for a bounded, ephemeral screen inference."""

import base64
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from settings import CONFIG

ROOT = Path(__file__).resolve().parent

CLI = Path(CONFIG.codex_cli).expanduser()
MODEL_ID = "gpt-6.1-terra"
# Per-process overrides only. Keep the account, sandbox and global instructions intact.
COMPACT_ARGS = [
    item
    for setting in (
        "skills.include_instructions=false",
        "include_environment_context=false",
        "include_apps_instructions=false",
        "include_collaboration_mode_instructions=false",
        "tools.experimental_request_user_input.enabled=false",
        "tools.update_plan.enabled=false",
    )
    for item in ("-c", setting)
]
for feature in ("sleep_tool", "view_image", "unified_exec", "goals", "tool_suggest"):
    COMPACT_ARGS.extend(["--disable", feature])


def obj(properties):
    return dict(
        type="object", properties=properties, required=list(properties), additionalProperties=False
    )


def choice(words):
    return dict(type="string", enum=words.split())


step = obj(
    dict(
        action=choice("open move click double_click right_click scroll press type label box line wait"),
        effect=choice("none pay delete run send move agree"),
        text={"type": ["string", "null"]},
        **{k: {"type": ["integer", "null"]} for k in ["x", "y", "w", "h", "dy"]},
    )
)
schema = obj(dict(answer={"type": "string"}, steps=dict(type="array", items=step)))


def infer(mode, text, image, prior=(), act=False, cancelled=lambda: False):
    if (
        not CONFIG.codex_enabled
        or (image and not CONFIG.codex_screenshots)
        or (act and not CONFIG.codex_suggest_actions)
    ):
        raise PermissionError("Codex capability disabled")
    if mode != "terra":
        raise ValueError("Only Terra is enabled in Opensky")
    # An API-key sign-in must never silently replace the subscribed account.
    env = dict(
        HOME=str(Path.home()),
        PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin",
        LANG="en_US.UTF-8",
        LC_ALL="en_US.UTF-8",
    )
    for key in ["USER", "LOGNAME", "TMPDIR", "__CF_USER_TEXT_ENCODING"]:
        if key in os.environ:
            env[key] = os.environ[key]
    with tempfile.TemporaryDirectory(prefix="opensky-frame-") as tmp:
        work = Path(tmp)
        auth = subprocess.run(
            [str(CLI), "login", "status"], cwd=tmp, env=env, capture_output=True, timeout=9
        )
        if auth.returncode or b"Logged in using ChatGPT" not in auth.stderr + auth.stdout:
            raise PermissionError("ChatGPT session required")
        instructions = ROOT / ("desktop.md" if act else "read.md")
        args = [
            str(CLI),
            "exec",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--ephemeral",
            "--json",
            "--no-subagents",
            "--sandbox",
            "read-only",
            "--model",
            MODEL_ID,
            "-c",
            'model_reasoning_effort="low"',
            "-c",
            "model_instructions_file=" + json.dumps(str(instructions)),
            "-c",
            "project_doc_max_bytes=0",
            "-c",
            'web_search="disabled"',
            *COMPACT_ARGS,
        ]
        if act:
            (work / "schema.json").write_text(json.dumps(schema))
            args += ["--output-schema", str(work / "schema.json")]
        for feature in (
            "apps",
            "plugins",
            "shell_tool",
            "multi_agent_v2",
            "image_generation",
            "memories",
        ):
            args.extend(["--disable", feature])
        if image:
            match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([a-zA-Z0-9+/=]+)", image)
            if not match:
                raise ValueError("image")
            frame = work / ("screen." + match[1])
            frame.write_bytes(base64.b64decode(match[2], validate=True))
            args += ["--image", str(frame)]
        args += ["-"]
        prompt = json.dumps(
            {
                "用户请求": text,
                "操作许可": "可提议操作，交给客户端审核" if act else "只读，无桌面操作",
                "已执行的步骤": prior,
            },
            ensure_ascii=False,
        )
        if not act:
            prompt = text
        if cancelled():
            raise InterruptedError
        proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp, env=env
        )
        try:
            start = time.monotonic()
            data = prompt.encode()
            while True:
                try:
                    out, err = proc.communicate(data, timeout=0.35)
                    break
                except subprocess.TimeoutExpired:
                    data = None
                    if cancelled():
                        raise InterruptedError
                    if time.monotonic() - start > 74:
                        raise TimeoutError
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        message, usage = None, None
        for line in out.splitlines():
            event = json.loads(line)
            if event.get("type") == "turn.completed":
                usage = event.get("usage")
            if event.get("type") == "item.completed":
                item = event["item"]
                if item["type"] == "agent_message":
                    message = item["text"]
                elif item["type"] not in ("reasoning", "plan"):
                    raise RuntimeError("Unwanted tool")
        if proc.returncode or not usage or not message:
            raise RuntimeError("No successful turn")
        counts = {
            k: int(usage.get(k) or 0) for k in ("input_tokens", "cached_input_tokens", "output_tokens")
        }
        if not act:
            return message.strip(), [], counts
        result = json.loads(message)
        steps = [{k: v for k, v in x.items() if v is not None} for x in result["steps"]] if act else []
        if len(steps) > 8:
            raise ValueError("steps")
        return result["answer"], steps, counts
