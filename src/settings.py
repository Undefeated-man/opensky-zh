"""One validated settings file, used by the installer, ASR and request handler."""

import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = "Library/Application Support/OpenskyZh"
LAUNCHER_NAME = "Opensky 中文启动器.app"
APP_ID = "app.opensky.desktop"
VENDOR = "Contents/Resources/whisper"


@dataclass(frozen=True)
class Settings:
    opensky_app: str = "/Applications/Opensky.app"
    speech_engine: str = "whisper"
    speech_python: str = "~/Library/Application Support/OpenskyZhModels/venv/bin/python"
    model_directory: str = "~/Library/Application Support/OpenskyZhModels"
    whisper_model: str = ""
    whisper_prompt: str = ""
    speech_idle_seconds: int = 180
    video_followup_seconds: int = 50
    app_aliases: dict = field(default_factory=dict)
    codex_enabled: bool = False
    codex_cli: str = "~/.local/bin/codex"
    codex_screenshots: bool = False
    codex_app_lookup: bool = False
    codex_suggest_actions: bool = False
    experimental_messages: bool = False
    chrome_pilot_cli: str = ""

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError("配置必须是 JSON 对象")
        types = {f.name: f.type for f in fields(cls)}
        for k, v in raw.items():
            if k not in types or type(v) is not types[k]:
                raise ValueError("未知设置或类型不正确 " + str(k))
        s = cls(**raw)
        if s.speech_engine not in ("whisper", "sense", "qwen", "dual"):
            raise ValueError("speech_engine 只能是 whisper、sense、qwen 或 dual")
        for k in (
            "opensky_app",
            "speech_python",
            "model_directory",
            "whisper_model",
            "codex_cli",
            "chrome_pilot_cli",
        ):
            value = getattr(s, k)
            if value == "" and k in ("whisper_model", "chrome_pilot_cli"):
                continue
            if not value.startswith(("/", "~/")) or re.search(r"[\0\r\n]", value):
                raise ValueError(k + " 需要绝对路径或 ~/ 开头的路径")
        if len(s.whisper_prompt) > 240 or re.search(r"[\0\r\n]", s.whisper_prompt):
            raise ValueError("whisper_prompt 不能有换行，最多 240 个字符")
        if not 30 <= s.speech_idle_seconds <= 3600 or not 5 <= s.video_followup_seconds <= 55:
            raise ValueError("识别服务空闲时间须在 30 到 3600 秒内，续选时间为 5 到 55 秒")
        if not s.codex_enabled and any(
            (s.codex_screenshots, s.codex_app_lookup, s.codex_suggest_actions)
        ):
            raise ValueError("先启用 codex_enabled 才能配置 Codex 的附加权限")
        if s.codex_suggest_actions and not s.codex_screenshots:
            raise ValueError("操作建议需要单独允许发送屏幕")

        def valid_name(name):
            return (
                isinstance(name, str)
                and 1 <= len(name.strip()) <= 64
                and not re.search(r"[/\\|\0\r\n]", name)
            )

        for name, nicknames in s.app_aliases.items():
            if (
                not valid_name(name)
                or not isinstance(nicknames, list)
                or not nicknames
                or not all(map(valid_name, nicknames))
            ):
                raise ValueError("app_aliases 需为应用名到非空别名列表的映射")
        return s

    @property
    def app(self):
        return Path(self.opensky_app).expanduser()

    @property
    def vendor(self):
        return self.app / VENDOR

    @property
    def whisper(self):
        if self.whisper_model:
            return Path(self.whisper_model).expanduser()
        return self.vendor / "ggml-base-q5_1.bin"

    @property
    def models(self):
        return Path(self.model_directory).expanduser()

    @property
    def python(self):
        return (
            Path("/usr/bin/python3")
            if self.speech_engine == "whisper"
            else Path(self.speech_python).expanduser()
        )

    def dump(self):
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


def read_config(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("重复配置项 " + key)
            result[key] = value
        return result

    return Settings.parse(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique))


def runtime():
    # The source tree has no active profile. A deployed service must never
    # silently enable cloud requests if its configuration is missing.
    path = ROOT / "runtime.json"
    if path.exists():
        return read_config(path)
    if (ROOT / "local.json").exists():
        raise FileNotFoundError("runtime.json")
    return Settings()


CONFIG = runtime()
