"""Optional user login item for Opensky. Does not change any shared environment."""

import os
import plistlib
import subprocess
import tempfile
import time
from pathlib import Path

DOMAIN = f"gui/{os.getuid()}"


class LoginItem:
    def __init__(self, root, label):
        self.root = Path(root)
        self.label = label
        self.binary = self.root / "OpenskySession"
        self.file = self.root.parents[1] / "LaunchAgents" / (label + ".plist")
        self.name = DOMAIN + "/" + label

    def job(self):
        return {
            "Label": self.label,
            "ProgramArguments": [str(self.binary), "--watch", str(self.root)],
            "RunAtLoad": True,
            "LimitLoadToSessionType": "Aqua",
            "ProcessType": "Background",
            "Umask": 0o077,
        }

    def installed(self):
        if self.root.is_symlink() or self.file.parent.is_symlink():
            raise ValueError("登录项或安装目录指向链接，已停止")
        if not os.path.lexists(self.file):
            return False
        if self.file.is_symlink() or plistlib.loads(self.file.read_bytes()) != self.job():
            raise ValueError("已有其他同名登录项，未接管")
        return True

    def running(self):
        result = subprocess.run(["/bin/launchctl", "print", self.name], capture_output=True)
        if result.returncode != 0:
            return False
        lines = [line.strip() for line in result.stdout.splitlines()]
        if os.fsencode("program = " + str(self.binary)) not in lines:
            raise ValueError("同名服务正在使用其他程序")
        return b"state = running" in lines

    def status(self):
        if not self.installed():
            return "off"
        if not self.running():
            return "stopped"
        return self.connection(self.binary)

    def connection(self, binary):
        if binary.is_symlink() or not binary.is_file():
            raise ValueError("找不到有效的登录辅助程序")
        result = subprocess.run(
            [str(binary), "--status", str(self.root)],
            text=True,
            capture_output=True,
            timeout=6,
        )
        if result.returncode not in (0, 2):
            raise RuntimeError("无法检查 Opensky 语音连接")
        return result.stdout.strip()

    def enable(self, source):
        if self.root.is_symlink() or not self.root.is_dir():
            raise ValueError("请先安装本机语音服务")
        existing = self.installed()
        if self.running():
            if not existing:
                raise ValueError("存在未登记的同名服务")
            return
        if not existing and os.path.lexists(self.binary):
            raise ValueError("已存在同名程序，未覆盖")
        if not existing:
            with tempfile.TemporaryDirectory(dir=self.root) as temp:
                built = Path(temp) / self.binary.name
                subprocess.run(
                    [
                        "/usr/bin/swiftc",
                        "-target",
                        "arm64-apple-macosx13.0",
                        "-O",
                        str(source),
                        "-o",
                        str(built),
                    ],
                    check=True,
                )
                built.chmod(0o700)
                if self.connection(built) == "inactive":
                    raise ValueError("Opensky 尚未配置为当前本机服务")
                self.file.parent.mkdir(parents=True, exist_ok=True)
                data = Path(temp) / self.file.name
                data.write_bytes(plistlib.dumps(self.job()))
                data.chmod(0o600)
                os.link(built, self.binary)
                try:
                    os.link(data, self.file)
                except BaseException:
                    self.binary.unlink()
                    raise
        try:
            if self.connection(self.binary) == "inactive":
                raise ValueError("Opensky 的当前服务已更改")
            if existing:
                self.unload()
            result = subprocess.run(
                ["/bin/launchctl", "bootstrap", DOMAIN, str(self.file)],
                capture_output=True,
            )
            if result.returncode:
                raise RuntimeError("登录项注册失败 " + result.stderr.decode(errors="replace")[:120])
            for _ in range(25):
                time.sleep(0.12)
                if self.running():
                    return
            raise RuntimeError("登录服务没有启动，请检查系统设置中的登录项")
        except BaseException:
            if not existing:
                self.disable()
            raise

    def unload(self):
        self.running()  # Check the executable before touching a registered job.
        if subprocess.run(["/bin/launchctl", "print", self.name], capture_output=True).returncode == 0:
            subprocess.run(["/bin/launchctl", "bootout", self.name], check=True)
            for _ in range(35):
                if subprocess.run(
                    ["/bin/launchctl", "print", self.name], capture_output=True
                ).returncode:
                    return
                time.sleep(0.1)
            raise RuntimeError("登录服务仍在退出")

    def disable(self):
        if not self.installed():
            return
        if self.binary.is_symlink():
            raise ValueError("登录辅助程序指向链接，已停止")
        self.unload()
        self.file.unlink()
        self.binary.unlink(missing_ok=True)
