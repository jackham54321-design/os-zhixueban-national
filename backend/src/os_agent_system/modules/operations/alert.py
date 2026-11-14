from __future__ import annotations

import argparse
import os
import smtplib
import ssl
import stat
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

ALERT_DAYS = (30, 14, 7)
BACKUP_STALE_HOURS = 26
BACKUP_FUTURE_TOLERANCE = timedelta(minutes=5)
DELETION_SLA_UNITS = (
    "os-agent-deletion-queue.service",
    "os-agent-deletion-queue-probe.service",
)


@dataclass(frozen=True)
class ProbeResult:
    healthy: bool
    message: str


_MAX_SMTP_AUTH_BYTES = 4096


def _read_credential_file(path: str) -> str:
    """Read a SMTP auth credential from a strict 0600 regular file without
    echoing it. Mirrors the O_NOFOLLOW + dev/ino + owner + size checks used by
    the backup/release credential readers, so a symlink swap or a file owned
    by another user is rejected."""
    credential_path = Path(path)
    try:
        file_lstat = credential_path.lstat()
    except OSError as error:
        raise SystemExit(f"cannot stat auth file {path}: {error}") from error
    if (
        not stat.S_ISREG(file_lstat.st_mode)
        or stat.S_ISLNK(file_lstat.st_mode)
        or file_lstat.st_mode & 0o077
        or file_lstat.st_size < 1
        or file_lstat.st_size > _MAX_SMTP_AUTH_BYTES
    ):
        raise SystemExit(f"auth file must be a 0600 regular file: {path}")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise SystemExit(f"cannot open auth file {path}: {error}") from error
    with os.fdopen(descriptor, "rb") as handle:
        opened_stat = os.fstat(handle.fileno())
        if (
            opened_stat.st_dev != file_lstat.st_dev
            or opened_stat.st_ino != file_lstat.st_ino
            or opened_stat.st_mode & 0o077
        ):
            raise SystemExit(f"auth file changed during open: {path}")
        return handle.read(_MAX_SMTP_AUTH_BYTES + 1).decode("utf-8").strip()


def probe_application_ready(base_url: str) -> ProbeResult:
    """Probe the local application readiness endpoint; require three HTTP 200s."""
    probe_script = (
        "import sys\n"
        "import urllib.request\n"
        "ok = 0\n"
        "for _ in range(3):\n"
        "    try:\n"
        "        req = urllib.request.urlopen(sys.argv[1], timeout=5)\n"
        "        ok += 1 if req.status == 200 else 0\n"
        "    except Exception:\n"
        "        pass\n"
        "sys.exit(0 if ok == 3 else 1)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe_script, base_url],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode == 0:
        return ProbeResult(True, f"application ready endpoint {base_url} returned 200 three times")
    return ProbeResult(
        False,
        f"application readiness at {base_url} failed in at least one of three probes",
    )


def probe_certificate_days(cert_path: str) -> ProbeResult:
    """Return remaining certificate lifetime and fire when <= 30/14/7 days."""
    try:
        text = subprocess.run(
            [
                "openssl",
                "x509",
                "-in",
                cert_path,
                "-noout",
                "-enddate",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        return ProbeResult(False, f"cannot read certificate {cert_path}: {error}")
    # openssl prints: notAfter=Nov  5 13:16:28 2026 GMT
    raw = text.split("notAfter=", 1)[-1].strip()
    try:
        expires = datetime.strptime(raw, "%b %d %H:%M:%S %Y GMT").replace(tzinfo=UTC)
    except ValueError:
        return ProbeResult(False, f"cannot parse certificate expiry from: {raw!r}")
    days_left = (expires - datetime.now(UTC)).days
    if days_left > max(ALERT_DAYS):
        return ProbeResult(True, f"certificate expires in {days_left} days")
    next_day = next((d for d in ALERT_DAYS if days_left <= d), None)
    return ProbeResult(
        False,
        f"certificate expires in {days_left} days (at or below {next_day})",
    )


def probe_recent_backup(receipt_log: str) -> ProbeResult:
    """Read the last backup receipt timestamp and fire when older than threshold."""
    log_path = Path(receipt_log)
    if not log_path.exists():
        return ProbeResult(False, "no backup receipt log present; cannot confirm freshness")
    try:
        lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError as error:
        return ProbeResult(False, f"cannot read backup receipt log: {error}")
    if not lines:
        return ProbeResult(False, "backup receipt log is empty; no successful backup recorded")
    last = lines[-1]
    # The backup JSON has "created_at": "2026-08-17T19:21:22.266068+00:00"
    marker = '"created_at": "'
    if marker not in last:
        return ProbeResult(False, "cannot parse last backup receipt timestamp")
    raw = last.split(marker, 1)[1].split('"', 1)[0]
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return ProbeResult(False, f"cannot parse backup timestamp: {raw!r}")
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    age = datetime.now(UTC) - ts
    if age < -BACKUP_FUTURE_TOLERANCE:
        return ProbeResult(False, "latest backup timestamp is too far in the future")
    if age <= timedelta(hours=BACKUP_STALE_HOURS):
        return ProbeResult(True, f"latest backup is {age.total_seconds() / 3600:.1f}h old")
    return ProbeResult(
        False,
        f"latest backup is {age.total_seconds() / 3600:.1f}h old (over {BACKUP_STALE_HOURS}h)",
    )


def probe_deletion_sla_unit(unit: str) -> ProbeResult:
    if unit not in DELETION_SLA_UNITS:
        raise SystemExit("unsupported deletion SLA unit")
    try:
        result = subprocess.run(
            [
                "systemctl",
                "show",
                "--property=Result",
                "--property=ExecMainStatus",
                "--property=ActiveState",
                unit,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ProbeResult(False, "deletion SLA status is unavailable")
    if result.returncode != 0:
        return ProbeResult(False, "deletion SLA status is unavailable")
    values = dict(
        line.split("=", 1)
        for line in result.stdout.splitlines()
        if "=" in line
    )
    result_name = values.get("Result")
    exit_status = values.get("ExecMainStatus")
    active_state = values.get("ActiveState")
    if (
        result_name == "success"
        and exit_status == "0"
        and active_state == "inactive"
    ):
        return ProbeResult(True, "deletion SLA check completed normally")
    if result_name == "exit-code" and exit_status == "3":
        return ProbeResult(False, "deletion SLA deadline is overdue")
    return ProbeResult(False, "deletion SLA status is unavailable")


def run_probes(
    *,
    ready_url: str,
    cert_path: str,
    receipt_log: str,
) -> tuple[list[ProbeResult], list[ProbeResult]]:
    """Return (problems, all_probes). Empty problems when everything is healthy."""
    probes = [
        probe_application_ready(ready_url),
        probe_certificate_days(cert_path),
        probe_recent_backup(receipt_log),
    ]
    problems = [probe for probe in probes if not probe.healthy]
    return problems, probes


def send_email(
    *,
    recipient: str,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_auth: str,
    subject: str,
    body: str,
) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = smtp_user
    message["To"] = recipient
    message.set_content(body, subtype="plain", charset="utf-8")
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_host, smtp_port, context=context, timeout=25) as server:
        server.login(smtp_user, smtp_auth)
        server.send_message(message)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="os-agent-alert")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--deletion-unit", choices=DELETION_SLA_UNITS)
    parser.add_argument("--ready-url", default="http://127.0.0.1:8010/health/ready")
    parser.add_argument(
        "--cert-path",
        default="/etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem",
    )
    parser.add_argument("--receipt-log", default=os.environ.get("OS_AGENT_BACKUP_RECEIPT_LOG", ""))
    parser.add_argument("--recipient", required=True)
    parser.add_argument("--smtp-host", default="smtp.qq.com")
    parser.add_argument("--smtp-port", type=int, default=465)
    parser.add_argument("--smtp-user", required=True)
    parser.add_argument("--smtp-auth-file", required=True)
    args = parser.parse_args(argv)

    if args.deletion_unit:
        probe = probe_deletion_sla_unit(args.deletion_unit)
        if probe.healthy:
            print("deletion SLA check healthy; no alert sent")
            return 0
        auth = _read_credential_file(args.smtp_auth_file)
        overdue = probe.message == "deletion SLA deadline is overdue"
        synthetic_probe = args.deletion_unit == "os-agent-deletion-queue-probe.service"
        body = (
            (
                "操作系统课程智能体删除请求 SLA 合成测试告警，非真实删除超期。\n\n"
                if synthetic_probe
                else "操作系统课程智能体删除请求 SLA 告警。\n\n"
            )
            + f"状态: {probe.message}\n\n"
            f"(此邮件由 os-agent-alert 于 {datetime.now(UTC).isoformat()} 发送)"
        )
        send_email(
            recipient=args.recipient,
            smtp_host=args.smtp_host,
            smtp_port=args.smtp_port,
            smtp_user=args.smtp_user,
            smtp_auth=auth,
            subject=(
                "[os-agent] 合成测试: 删除请求 SLA 超期 - 非真实"
                if synthetic_probe and overdue
                else "[os-agent] 合成测试: 删除请求 SLA 状态不可用 - 非真实"
                if synthetic_probe
                else "[os-agent] 告警: 删除请求 SLA 超期"
                if overdue
                else "[os-agent] 告警: 删除请求 SLA 状态不可用"
            ),
            body=body,
        )
        print("deletion SLA alert sent")
        return 0

    if not args.receipt_log:
        raise SystemExit("--receipt-log is required (or set OS_AGENT_BACKUP_RECEIPT_LOG)")
    problems, all_probes = run_probes(
        ready_url=args.ready_url,
        cert_path=args.cert_path,
        receipt_log=args.receipt_log,
    )
    if not problems:
        print("all probes healthy; no alert sent")
        return 0

    auth = _read_credential_file(args.smtp_auth_file)
    summary = "\n".join(f"- {probe.healthy}: {probe.message}" for probe in all_probes)
    body = (
        "操作系统课程智能体告警: 以下探测未通过, 需要处理.\n\n"
        f"{summary}\n\n"
        f"(此邮件由 os-agent-alert 于 {datetime.now(UTC).isoformat()} 发送)"
    )
    send_email(
        recipient=args.recipient,
        smtp_host=args.smtp_host,
        smtp_port=args.smtp_port,
        smtp_user=args.smtp_user,
        smtp_auth=auth,
        subject="[os-agent] 告警: 探测未通过",
        body=body,
    )
    print("alert sent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
