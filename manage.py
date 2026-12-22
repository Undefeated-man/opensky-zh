#!/usr/bin/env python3
"""Build and manage a per-user macOS installation of Opensky 中文启动器."""

import argparse
import http.client
import json
import os
import platform
import plistlib
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src"
sys.path.insert(0, str(SOURCE))
from models import prepare  # noqa: E402
from session_agent import LoginItem  # noqa: E402
from settings import APP_ID, LAUNCHER_NAME, STATE, Settings, read_config  # noqa: E402

PREFIX = "local.opensky.zh"
BUNDLE_ID = PREFIX + ".launcher"
DOMAIN = f"gui/{os.getuid()}"
FILES = (
    "settings.py",
    "app_index.py",
    "daily.py",
    "bridge.py",
    "routines.py",
    "routing.py",
    "desktop_video.py",
    "media.py",
    "vision.py",
    "voice.py",
    "recognizer.py",
    "model.py",
    "desktop.md",
    "read.md",
)
PYTHON = Path("/usr/bin/python3")
MODEL = "opensky-local-first"


@dataclass(frozen=True)
class Layout:
    home: Path
    prefix: str = PREFIX

    @property
    def root(self):
        return self.home / STATE

    @property
    def launcher(self):
        return self.home / "Applications" / LAUNCHER_NAME

    @property
    def exe(self):
        return self.launcher / "Contents/MacOS/VoiceLauncher"

    @property
    def prefs(self):
        return self.home / "Library/Application Support/Opensky/preferences.json"

    @property
    def labels(self):
        return (self.prefix + ".bridge", self.prefix + ".speech")

    @property
    def login(self):
        return LoginItem(self.root, self.prefix + ".session")

    def agent(self, label):
        return self.home / "Library/LaunchAgents" / (label + ".plist")


def atomic(path, data, mode=0o600):
    if path.is_symlink():
        raise ValueError(f"不写入符号链接 {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.close()
            tmp.chmod(mode)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def executable(p):
    if not p.is_file() or not os.access(p, os.X_OK):
        raise ValueError(f"找不到可执行文件 {p}")


def check(cfg):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("当前版本面向原生 Apple Silicon macOS")
    for p in (PYTHON, Path("/usr/bin/swiftc"), cfg.python, cfg.vendor / "whisper-server"):
        executable(p)
    info = plistlib.loads((cfg.app / "Contents/Info.plist").read_bytes())
    if info.get("CFBundleIdentifier") != APP_ID:
        raise ValueError("不是受支持的 Opensky 应用")
    executable(cfg.app / "Contents/MacOS" / info["CFBundleExecutable"])
    version = info.get("CFBundleShortVersionString", "?")
    print(
        "Opensky",
        version,
        "· 本机识别",
        cfg.speech_engine,
        "· Codex",
        "开启" if cfg.codex_enabled else "关闭",
    )
    if version in ("0.9.9", "0.9.10"):
        print("此版本已验证隔离安装和本机语音。桌面选片等行为请单独确认。")
    elif version != "0.9.7":
        print("当前版本尚未验证，请先做隔离测试。")
    if not cfg.whisper.is_file():
        raise ValueError("未找到 Whisper 模型")
    if cfg.codex_enabled:
        executable(Path(cfg.codex_cli).expanduser())
    if cfg.chrome_pilot_cli:
        executable(Path(cfg.chrome_pilot_cli).expanduser())
    if cfg.speech_engine != "whisper":
        count = prepare(cfg.speech_engine, cfg.models)
        modules = ["numpy"]
        if cfg.speech_engine in ("sense", "dual"):
            modules.append("sherpa_onnx")
        if cfg.speech_engine in ("qwen", "dual"):
            modules.append("mlx_qwen3_asr")
        subprocess.run(
            [str(cfg.python), "-I", "-B", "-c", "import " + ",".join(modules)], check=True, timeout=45
        )
        print("已校验本地模型文件", count)


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(2)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return tuple(sock.getsockname()[1] for sock in sockets)


def preferences(before, url):
    if not isinstance(before, dict) or not isinstance(before.get("models", {}), dict):
        raise ValueError("Opensky 设置格式无法识别")
    result = {
        **before,
        "provider": "custom",
        "customBaseUrl": url,
        "models": {**before.get("models", {}), "custom": MODEL},
        "language": "zh-Hans",
        "voice": True,
        "localVoice": True,
        "shareControls": False,
        "reviewMode": "all",
        "asksLess": False,
        "onboarded": True,
    }
    result.setdefault("shortcut", "Alt+Shift+Z")
    result.setdefault("autoListen", False)
    return result


def restored(before, current, url):
    """Restore only our fields. Preserve preferences edited after installation."""
    written = preferences(before, url)
    merged = dict(current)
    for key in (
        "provider",
        "customBaseUrl",
        "language",
        "voice",
        "localVoice",
        "shareControls",
        "reviewMode",
        "asksLess",
        "onboarded",
        "shortcut",
        "autoListen",
    ):
        if current.get(key) != written.get(key):
            continue
        if key in before:
            merged[key] = before[key]
        else:
            merged.pop(key, None)
    active = current.get("models", {})
    if isinstance(active, dict) and active.get("custom") == MODEL:
        models = dict(active)
        if "custom" in before.get("models", {}):
            models["custom"] = before["models"]["custom"]
        else:
            models.pop("custom", None)
        if models or "models" in before:
            merged["models"] = models
        else:
            merged.pop("models", None)
    return merged


def endpoint(state):
    return f"http://127.0.0.1:{state['port']}{state['path']}"


def agents(layout, cfg, port, speech):
    specs = [
        (layout.labels[0], "LocalOpensky", PYTHON, "bridge.py", port),
        (layout.labels[1], "LocalSpeech", cfg.python, "voice.py", speech),
    ]
    result = {}
    for label, key, python, module, number in specs:
        result[label] = plistlib.dumps(
            {
                "Label": label,
                "ProgramArguments": [str(python), "-E", "-s", "-B", str(layout.root / module)],
                "WorkingDirectory": str(layout.root),
                "ProcessType": "Interactive",
                "LimitLoadToSessionType": "Aqua",
                "Umask": 0o077,
                "StandardErrorPath": str(layout.root / (module + ".log")),
                "Sockets": {
                    key: {
                        "SockNodeName": "127.0.0.1",
                        "SockServiceName": str(number),
                        "SockFamily": "IPv4",
                        "SockType": "stream",
                        "SockPassive": True,
                    }
                },
            }
        )
    return result


def registered(label):
    return (
        subprocess.run(["/bin/launchctl", "print", DOMAIN + "/" + label], capture_output=True).returncode
        == 0
    )


def stop(layout, labels):
    for label in labels:
        if registered(label):
            subprocess.run(["/bin/launchctl", "bootout", DOMAIN + "/" + label], check=True)
            for _ in range(40):
                if not registered(label):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("本机服务仍在退出，请稍后重试")


def start(layout):
    started = []
    try:
        for label in layout.labels:
            if registered(label):
                raise RuntimeError("已有同名服务，未接管")
            result = subprocess.run(
                ["/bin/launchctl", "bootstrap", DOMAIN, str(layout.agent(label))], capture_output=True
            )
            if result.returncode:
                raise RuntimeError(
                    "无法注册 " + label + " " + result.stderr.decode(errors="replace")[:180]
                )
            started.append(label)
        health(layout)
    except BaseException:
        stop(layout, started)
        raise


def using_bundled_speech():
    """Positive evidence of a bypass, without inspecting process environments."""
    parents = subprocess.run(
        ["/usr/bin/pgrep", "-u", str(os.getuid()), "-x", "Opensky"],
        capture_output=True,
        text=True,
    )
    if parents.returncode == 1:
        return False
    parents.check_returncode()
    pids = ",".join(parents.stdout.split())
    child = subprocess.run(["/usr/bin/pgrep", "-P", pids, "-x", "whisper-server"], capture_output=True)
    if child.returncode == 1:
        return False
    child.check_returncode()
    return True


def health(layout):
    state = json.loads((layout.root / "local.json").read_text())
    speech = int((layout.root / "speech-port").read_text())
    for port, path, field in [
        (state["port"], state["path"] + "/models", "data"),
        (speech, "/health", "status"),
    ]:
        con = http.client.HTTPConnection("127.0.0.1", port, timeout=35)
        try:
            con.request("GET", path)
            response = con.getresponse()
            parsed = json.loads(response.read(65536))
            expected = "ok" if field == "status" else [{"id": MODEL, "object": "model"}]
            if response.status != 200 or parsed.get(field) != expected:
                raise RuntimeError("本地服务未就绪")
        finally:
            con.close()


def build(layout):
    for f in FILES:
        atomic(layout.root / f, (SOURCE / f).read_bytes())
    contents = layout.launcher / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    info = {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": layout.launcher.stem,
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "VoiceLauncher",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "0.1.0",
        "LSUIElement": True,
        "LSMinimumSystemVersion": "13.0",
    }
    atomic(contents / "Info.plist", plistlib.dumps(info))
    for sources, target in [
        (("MacLocal.swift",), layout.root / "MacLocal"),
        (("VoiceLauncher.swift", "VideoAccess.swift"), layout.exe),
    ]:
        subprocess.run(
            [
                "/usr/bin/swiftc",
                "-target",
                "arm64-apple-macosx13.0",
                "-O",
                *(str(SOURCE / f) for f in sources),
                "-o",
                str(target),
            ],
            check=True,
        )
        target.chmod(0o700)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(layout.launcher)], check=True)
    validate_launcher(layout)


def validate_launcher(layout):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(layout.launcher)], check=True)
    subprocess.run([str(layout.exe), "--check", str(layout.root)], check=True)


def rebuild_index(layout):
    subprocess.run(
        [str(PYTHON), "-E", "-s", "-B", str(layout.root / "app_index.py")], check=True, timeout=30
    )


def write_config(layout, cfg, state, speech):
    atomic(layout.root / "runtime.json", cfg.dump().encode())
    for name, data in agents(layout, cfg, state["port"], speech).items():
        atomic(layout.agent(name), data)


def provision(layout, cfg, activate):
    targets = [layout.root, layout.launcher, *(layout.agent(n) for n in layout.labels)]
    if any(os.path.lexists(p) for p in targets) or (activate and any(map(registered, layout.labels))):
        raise ValueError("已有同名安装或服务，请使用 configure 或先核对安装目录")
    if layout.prefs.is_symlink():
        raise ValueError("不自动改写链接形式的偏好文件")
    raw = layout.prefs.read_bytes() if layout.prefs.exists() else None
    before = json.loads(raw) if raw is not None else {}
    port, speech = ports()
    state = {"port": port, "path": "/" + secrets.token_hex(24) + "/v1"}
    new = preferences(before, endpoint(state))
    layout.root.mkdir(mode=0o700, parents=True)
    running = False
    try:
        atomic(layout.root / "local.json", json_bytes(state))
        atomic(layout.root / "speech-port", str(speech).encode())
        atomic(
            layout.root / "owner.json",
            json_bytes({"prefix": layout.prefix, "had_preferences": raw is not None}),
        )
        if raw is not None:
            atomic(layout.root / "preferences.before.json", raw)
        write_config(layout, cfg, state, speech)
        build(layout)
        rebuild_index(layout)
        if activate:
            start(layout)
            running = True
        # Publish the new provider only after the two endpoints are available.
        if raw != (layout.prefs.read_bytes() if layout.prefs.exists() else None):
            raise RuntimeError("安装期间偏好发生变化，未写入")
        atomic(layout.prefs, json_bytes(new))
    except BaseException:
        if running:
            stop(layout, layout.labels)
        for name in layout.labels:
            layout.agent(name).unlink(missing_ok=True)
        if layout.launcher.exists():
            shutil.rmtree(layout.launcher)
        shutil.rmtree(layout.root)
        raise


def owned(layout):
    if layout.root.is_symlink() or layout.launcher.is_symlink():
        raise ValueError("安装目录指向链接，已停止")
    owner = json.loads((layout.root / "owner.json").read_text())
    if owner.get("prefix") != layout.prefix:
        raise ValueError("不属于这个安装")
    info = plistlib.loads((layout.launcher / "Contents/Info.plist").read_bytes())
    if info.get("CFBundleIdentifier") != BUNDLE_ID:
        raise ValueError("启动器身份已变化")
    for label, script in zip(layout.labels, ("bridge.py", "voice.py")):
        path = layout.agent(label)
        job = plistlib.loads(path.read_bytes())
        if (
            path.is_symlink()
            or job.get("Label") != label
            or job.get("ProgramArguments", [])[-1:] != [str(layout.root / script)]
        ):
            raise ValueError("已发现不同的启动项，未改动")
    return owner


def configure(layout, cfg, activate):
    owned(layout)
    state = json.loads((layout.root / "local.json").read_text())
    speech = int((layout.root / "speech-port").read_text())
    files = [
        layout.root / "runtime.json",
        layout.root / "applications.json",
        *(layout.agent(n) for n in layout.labels),
    ]
    prior = {f: f.read_bytes() for f in files}
    if activate:
        stop(layout, layout.labels)
    try:
        write_config(layout, cfg, state, speech)
        validate_launcher(layout)
        rebuild_index(layout)
        if activate:
            start(layout)
    except BaseException:
        for p, data in prior.items():
            atomic(p, data)
        if activate:
            start(layout)
        raise


def uninstall(layout, activate):
    meta = owned(layout)
    state = json.loads((layout.root / "local.json").read_text())
    if layout.prefs.is_symlink():
        raise ValueError("偏好文件已改为链接，已停止")
    saved = layout.root / "preferences.before.json"
    prior = json.loads(saved.read_bytes()) if meta["had_preferences"] else {}
    current = json.loads(layout.prefs.read_bytes()) if layout.prefs.exists() else {}
    url = endpoint(state)
    # A later switch to a different custom service is a user change, not ours to undo.
    new = restored(prior, current, url) if current.get("customBaseUrl") == url else current
    if activate:
        layout.login.disable()
        stop(layout, layout.labels)
    if current != new:
        if meta["had_preferences"] and new == prior:
            atomic(layout.prefs, saved.read_bytes())
        elif new:
            atomic(layout.prefs, json_bytes(new))
        else:
            layout.prefs.unlink()
    for n in layout.labels:
        layout.agent(n).unlink()
    # Move the launch bundle out of Applications without registering a second .app.
    archive = layout.root.with_name(
        "OpenskyZh-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    )
    layout.root.rename(archive)
    layout.launcher.rename(archive / "launcher.disabled")
    print("已停用。原设置、索引和日志保留在本机备份目录", archive.name)


def usage(layout):
    path = layout.root / "usage.jsonl"
    counts = {"local": 0, "blocked": 0, "terra": 0}
    totals = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
    missing = 0
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("route") in counts:
                counts[r["route"]] += 1
            if r.get("route") != "terra":
                continue
            if "input_tokens" not in r:
                missing += 1
            for k in totals:
                totals[k] += r.get(k, 0)
    print("当前日志中的分流记录", counts)
    print("Codex 回执汇总，缓存输入已含在总输入里", totals)
    if missing:
        print("未收到回执的请求数量，无法确定是否计费", missing)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "check",
            "preview",
            "install",
            "configure",
            "doctor",
            "usage",
            "autostart-on",
            "autostart-off",
            "uninstall",
        ],
    )
    parser.add_argument("--config", type=Path, help="本地配置文件，支持部分覆盖")
    parser.add_argument("--out", type=Path, help="preview 用的全新隔离目录")
    args = parser.parse_args()
    action = args.action
    home = Layout(Path.home())
    if action == "usage":
        return usage(home)
    if sys.platform != "darwin" or os.getuid() == 0:
        parser.error("请在 Mac 上用普通登录用户运行")
    if action == "autostart-off":
        home.login.disable()
        print("已关闭登录自启和语音自动连接。当前 Opensky 保持原状。")
        return
    if action in ("doctor", "autostart-on"):
        owned(home)
        check(read_config(home.root / "runtime.json"))
        validate_launcher(home)
        state = json.loads((home.root / "local.json").read_bytes())
        prefs = json.loads(home.prefs.read_bytes())
        if (
            prefs.get("provider") != "custom"
            or prefs.get("customBaseUrl") != endpoint(state)
            or prefs.get("models", {}).get("custom") != MODEL
        ):
            raise ValueError("当前 Opensky 没有指向本机适配器")
        if not all(map(registered, home.labels)):
            raise RuntimeError("服务未注册")
        health(home)
        if action == "autostart-on":
            home.login.enable(SOURCE / "OpenskySession.swift")
            print("已启用登录自启和语音自动连接。手动退出后不会自动拉起。")
        status = home.login.status()
        print("登录与语音自动连接", status)
        if status == "stopped":
            raise RuntimeError("登录服务没有运行，请检查系统设置中的登录项，或重新运行 autostart-on")
        if status in ("missing", "different", "unknown", "multiple", "inactive"):
            raise RuntimeError("未确认当前进程使用此安装的语音端口。请核对服务设置并退出后重新打开。")
        if using_bundled_speech():
            raise RuntimeError(
                "两个本机服务可用，但正在运行的 Opensky 使用了自带语音。"
                "请先从菜单退出 Opensky，再从「Opensky 中文启动器」打开。"
            )
        print("两个本机服务可用，未发起模型请求")
        return
    if action in ("install", "configure", "uninstall"):
        if subprocess.run(["/usr/bin/pgrep", "-x", "Opensky"], capture_output=True).returncode == 0:
            parser.error("请先从菜单退出 Opensky，避免偏好写入冲突")
    if action == "uninstall":
        return uninstall(home, True)
    if action == "configure" and not args.config:
        parser.error("configure 需要 --config")
    cfg = read_config(args.config) if args.config else Settings()
    check(cfg)
    if action == "check":
        return
    if action == "preview":
        if not args.out:
            parser.error("preview 需要 --out 加一个新目录")
        dest = args.out.expanduser().resolve()
        dest.mkdir(mode=0o700, parents=True)
        provision(Layout(dest), cfg, False)
        print("试装完成。未注册服务，未改动当前 Opensky 设置。")
        return
    if action == "configure":
        configure(home, cfg, True)
        print("配置已更新，保留原启动器和权限。")
    else:
        provision(home, cfg, True)
    print("请从这里启动", home.launcher)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        plistlib.InvalidFileException,
    ) as exc:
        sys.exit(f"未完成。{exc}")
