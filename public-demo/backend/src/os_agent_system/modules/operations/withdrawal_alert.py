"""Report withdrawal persistence incidents without reading the ledger or student records."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from os_agent_system.modules.operations.alert import _read_credential_file, send_email

UNKNOWN_COMMIT = "os_agent_pilot_withdrawal_outcome_unknown phase=primary_commit"
UNKNOWN_APPEND = "os_agent_pilot_withdrawal_outcome_unknown phase=journal_append"
UNIT_PATTERN = r"[a-zA-Z0-9_-]+\.service"
CURSOR_PATTERN = r"[a-zA-Z0-9;=]{1,512}"
BATCH = 256


@dataclass(frozen=True)
class Checkpoint:
    cursor: str | None = None
    ledger_unready: bool = False
    journal_unverified: bool = False
    sequence: int = 0
    pending: dict | None = None


@dataclass(frozen=True)
class Notice:
    code: str
    commit_unknown: int
    append_unknown: int
    ledger_unready: bool
    journal_unverified: bool

    @property
    def subject(self) -> str:
        return f"[os-agent] 撤回告警 {self.code}"

    @property
    def body(self) -> str:
        reasons = []
        if self.commit_unknown:
            reasons.append(f"主库提交结果不明：{self.commit_unknown} 次")  # noqa: RUF001
        if self.append_unknown:
            reasons.append(f"账本追加结果不明：{self.append_unknown} 次")  # noqa: RUF001
        if self.ledger_unready:
            reasons.append("撤回账本就绪检查未通过")
        if self.journal_unverified:
            reasons.append("无法验证事件日志的连续性")
        return (
            "\n".join(reasons)
            + f"\n事件编号 {self.code}。请按值守单确认维护入口，"
            "先固定独立账本末端并与当前主库对账，再决定是否重试或恢复。"
        )


def check_ledger(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/health/withdrawal-ready")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read(1024)) == {"status": "ready"}
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _journal(unit: str, *options: str) -> list[dict]:
    result = subprocess.run(
        ["journalctl", "--system", "--no-pager", "--output=json", "--output-fields=MESSAGE",
         *options, f"_SYSTEMD_UNIT={unit}"],
        check=True, capture_output=True, text=True, timeout=8,
    )
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def read_events(unit: str, cursor: str | None, since: int) -> list[dict]:
    if not re.fullmatch(UNIT_PATTERN, unit):
        raise ValueError("expected one exact systemd service")
    if cursor is not None:
        if not re.fullmatch(CURSOR_PATTERN, cursor):
            raise ValueError("invalid stored journal cursor")
        anchor = _journal(unit, f"--cursor={cursor}", "--lines=+1")
        if len(anchor) != 1 or anchor[0].get("__CURSOR") != cursor:
            raise ValueError("the last processed journal entry is no longer verifiable")
        return _journal(unit, f"--after-cursor={cursor}", f"--lines=+{BATCH}")
    return _journal(unit, f"--since=@{since}", f"--lines=+{BATCH}")


def _save(path: Path, value: Checkpoint) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".checkpoint-",
                                     encoding="utf-8", delete=False) as handle:
        json.dump(asdict(value), handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def poll(state: Path, unit: str, port: int, since: int, deliver) -> Notice | None:
    """Persist notices before delivery. A lost acknowledgement may repeat the same ID."""
    with (state.parent / "poll.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = Checkpoint(**json.loads(state.read_text())) if state.exists() else Checkpoint()
        if previous.pending is not None:
            notice = Notice(**previous.pending)
            deliver(notice)
            _save(state, replace(previous, pending=None))
            return notice
        ready = check_ledger(port)
        journal_ok = True
        cursor = previous.cursor
        commit = append = 0
        try:
            entries = read_events(unit, cursor, since)
            for item in entries:
                next_cursor = item.get("__CURSOR")
                if (
                    not isinstance(next_cursor, str)
                    or not re.fullmatch(CURSOR_PATTERN, next_cursor)
                ):
                    raise ValueError("missing journal cursor")
                cursor = next_cursor
                message = item.get("MESSAGE")
                commit += message == UNKNOWN_COMMIT
                append += message == UNKNOWN_APPEND
        except (ValueError, OSError, subprocess.SubprocessError):
            journal_ok = False
            cursor = previous.cursor
            commit = append = 0
        next_state = Checkpoint(cursor, not ready, not journal_ok, previous.sequence)
        new_unready = not ready and not previous.ledger_unready
        new_unverified = not journal_ok and not previous.journal_unverified
        notice = None
        if commit or append or new_unready or new_unverified:
            # Correlate retries without including journal cursors or other raw logs in mail.
            sequence = previous.sequence + 1
            value = (unit, since, sequence, previous.cursor, cursor)
            code = "W-" + hashlib.sha256(repr(value).encode()).hexdigest()[:12].upper()
            notice = Notice(code, commit, append, new_unready, new_unverified)
            next_state = replace(next_state, sequence=sequence)
            _save(state, replace(next_state, pending=asdict(notice)))
            deliver(notice)
        if next_state != previous or not state.exists():
            _save(state, next_state)
        return notice


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--initial-since", type=int, required=True, help="UTC Unix time")
    parser.add_argument("--unit", default="os-agent-api.service")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--smtp-auth-file", required=True)
    args = parser.parse_args()
    if not re.fullmatch(UNIT_PATTERN, args.unit) or not 0 < args.port < 65536:
        parser.error("expected one exact unit and a valid loopback port")
    if not 0 < args.initial_since <= datetime.now(UTC).timestamp():
        parser.error("expected an initial UTC epoch at or before now")
    state = args.state_dir
    if state.resolve() != state or not state.is_dir() or state.stat().st_uid != os.geteuid():
        parser.error("state directory is missing or not owned by the service identity")
    if state.stat().st_mode & 0o077:
        parser.error("state directory must be private")
    os.umask(0o077)

    def deliver(notice):
        send_email(
            recipient=os.environ["OS_AGENT_ALERT_RECIPIENT"],
            smtp_user=os.environ["OS_AGENT_ALERT_SMTP_USER"],
            smtp_auth=_read_credential_file(args.smtp_auth_file),
            smtp_host="smtp.qq.com", smtp_port=465,
            subject=notice.subject, body=notice.body,
        )

    try:
        notice = poll(state / "checkpoint.json", args.unit, args.port, args.initial_since, deliver)
    except Exception as error:
        print(f"withdrawal monitor failed: {type(error).__name__}", flush=True)
        return 1
    if notice is not None:
        print(f"withdrawal alert accepted: {notice.code}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
