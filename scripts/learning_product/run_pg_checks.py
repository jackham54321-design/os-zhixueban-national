"""Run lesson contracts on a new local cluster, preserve it, and stop it."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run():
    directory = Path(tempfile.mkdtemp(prefix="os-agent-lesson-pg-", dir="/private/tmp"))
    socket = directory / "socket"
    socket.mkdir(mode=0o700)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("OS_AGENT_", "PG", "LEARNING_PRODUCT_"))}
    env["LEARNING_PRODUCT_PG_SOCKET"] = str(socket)
    env["PYTHONPATH"] = f"{ROOT / 'backend/src'}:{ROOT}"
    env["PGPASSFILE"] = str(directory / "empty-pgpass")
    Path(env["PGPASSFILE"]).touch(mode=0o600)
    subprocess.run(["initdb", "-D", str(directory / "data"),
        "--username=os_agent_fixture_admin", "--auth-local=trust", "--auth-host=reject",
        "--no-locale", "-E", "UTF8"], env=env, capture_output=True, check=True, timeout=30)
    started = False
    try:
        subprocess.run(["pg_ctl", "-D", str(directory / "data"), "-l", str(directory / "server.log"),
            "-o", f"-c listen_addresses='' -c unix_socket_permissions=0700 -k {socket} -p 55437",
            "-w", "start"], env=env, capture_output=True, check=True, timeout=30)
        started = True
        result = subprocess.run([str(ROOT / "backend/.venv/bin/python"), "-m", "pytest",
            "-o", "addopts=", "-q", "tests/test_learning_product_postgres.py",
            f"--junitxml={directory / 'tests.xml'}"], env=env, cwd=ROOT / "backend",
            capture_output=True, text=True, timeout=120)
        (directory / "test-output.txt").write_text(result.stdout + result.stderr)
        return {"directory": str(directory), "exit_code": result.returncode,
                "output": result.stdout[-6000:] + result.stderr[-1000:]}
    finally:
        if started:
            subprocess.run(["pg_ctl", "-D", str(directory / "data"), "-m", "fast", "-w", "stop"],
                env=env, capture_output=True, check=True, timeout=30)


if __name__ == "__main__":
    outcome = run()
    print(json.dumps(outcome, ensure_ascii=False))
    raise SystemExit(outcome["exit_code"])
