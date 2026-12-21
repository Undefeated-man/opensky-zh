"""Fetch only the explicitly requested, revision-pinned weights. No downloads during inference."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT = Path.home() / "Library/Application Support/OpenskyZhModels"


def matches(path, record):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != record["bytes"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == record["sha256"]


def prepare(engine, directory, download=False):
    if engine == "whisper":
        return 0
    records = json.loads((HERE / "models.lock.json").read_text())
    groups = ("sense", "qwen") if engine == "dual" else (engine,)
    count = 0
    for group in groups:
        info = records[group]
        folder = directory / group
        if download:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, spec in info["files"].items():
            if not name or name != Path(name).name or name in (".", ".."):
                raise ValueError("非法文件名")
            dest = folder / name
            if matches(dest, spec):
                count += 1
                continue
            if not download or os.path.lexists(dest):
                raise ValueError(f"模型缺失或校验不符，未覆盖文件 {group}/{name}")
            url = f"https://huggingface.co/{info['repository']}/resolve/{info['revision']}/{name}"
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                part = Path(tmp) / "model.part"
                subprocess.run(
                    [
                        "/usr/bin/curl",
                        "-q",
                        "--fail",
                        "--location",
                        "--show-error",
                        "--silent",
                        "--proto",
                        "=https",
                        "--proto-redir",
                        "=https",
                        "--retry",
                        "2",
                        "--connect-timeout",
                        "20",
                        "--max-time",
                        "1800",
                        "--max-filesize",
                        str(spec["bytes"]),
                        "-o",
                        str(part),
                        url,
                    ],
                    check=True,
                )
                if not matches(part, spec):
                    raise ValueError("模型下载校验失败 " + name)
                os.link(part, dest)
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=["sense", "qwen", "dual"])
    parser.add_argument("--directory", type=Path, default=DEFAULT)
    parser.add_argument(
        "--download", action="store_true", help="显式从 Hugging Face 下载。默认只校验本地文件"
    )
    args = parser.parse_args()
    os.umask(0o077)
    try:
        n = prepare(args.engine, args.directory.expanduser(), args.download)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + "\n")
    print(f"本地模型文件校验完成，共 {n} 个")


if __name__ == "__main__":
    main()
