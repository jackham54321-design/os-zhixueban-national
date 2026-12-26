"""Prepare and launch OS Tutor's isolated local student preview."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
BACKEND = ROOT / "backend"
PYTHON = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
OUTPUT = "dist-national-candidate"


def run(command, cwd, env):
    print(">", " ".join(command), flush=True)
    result = subprocess.run(command, cwd=cwd, env=env)
    if result.returncode:
        raise SystemExit("准备失败。请核对上面的报错、工具版本和软件包源后重试。")


def prepare(env):
    uv, node, pnpm = (shutil.which(name) for name in ("uv", "node", "pnpm"))
    if not (uv and node and pnpm):
        raise SystemExit("请安装 uv、Node.js 24 和 pnpm 11，重新打开终端后再运行。")
    run([uv, "sync", "--locked", "--inexact", "--no-install-project",
         "--no-python-downloads", "--python", ">=3.12,<3.15"], BACKEND, env)
    run([pnpm, "install", "--frozen-lockfile"], WEB, env)
    run([pnpm, "run", "typecheck"], WEB, env)
    run([pnpm, "exec", "vite", "build", "--outDir", OUTPUT], WEB, {
        **env, "VITE_API_PREFIX": "", "VITE_OS_MOTION_STUDIO": "true",
        "VITE_GLOBAL_COURSE_AGENT": "true", "VITE_LOCAL_COURSE": "true",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="运行学生路径自检后退出")
    parser.add_argument("--skip-setup", action="store_true", help="复用依赖和已构建的网页")
    parser.add_argument("--port", type=int, default=4401, help="本机端口（默认 4401）")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("OS_AGENT_", "CONTEST_", "VITE_", "UV_PROJECT_ENVIRONMENT"))}
    if not args.skip_setup:
        prepare(env)
    if not PYTHON.is_file() or not (WEB / OUTPUT / "index.html").is_file():
        raise SystemExit("缺少本地环境或网页。请去掉 --skip-setup 重新运行。")
    command = [str(PYTHON), "-I", "-X", "utf8", "scripts/dev/local_demo.py",
               "--port", str(args.port)]
    if args.check:
        command.append("--check")
    return subprocess.call(command, cwd=ROOT, env=env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
