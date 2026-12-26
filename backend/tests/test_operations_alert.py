from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from os_agent_system.modules.operations.alert import (
    ALERT_DAYS,
    _read_credential_file,
    main,
    probe_application_ready,
    probe_certificate_days,
    probe_deletion_sla_unit,
    probe_recent_backup,
)


def test_application_ready_runs_real_probe_against_local_http() -> None:
    """Real subprocess integration: the inline probe script must be valid
    Python and reach the local server three times (no subprocess mock)."""
    import http.server
    import threading

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, fmt: str, *args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        result = probe_application_ready(f"http://127.0.0.1:{port}/health")
        assert result.healthy is True, result.message
    finally:
        server.shutdown()
        server.server_close()


class _FakeCompletedProcess:
    def __init__(self, returncode: int, stdout: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout


def test_application_ready_requires_three_200(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return _FakeCompletedProcess(0, "")

    monkeypatch.setattr("os_agent_system.modules.operations.alert.subprocess.run", fake_run)
    result = probe_application_ready("http://127.0.0.1:8010/health/ready")
    assert result.healthy is True
    # base_url must be passed as an argv element, never interpolated into source
    assert calls[-1][-1] == "http://127.0.0.1:8010/health/ready"
    assert calls[-1][-3] == "-c"
    assert "sys.argv[1]" in calls[-1][-2]
    assert "http://127.0.0.1:8010/health/ready" not in calls[-1][-2]


def test_application_ready_failure_returns_problem(monkeypatch) -> None:
    def fake_run(cmd, **kwargs):
        return _FakeCompletedProcess(1, "")

    monkeypatch.setattr("os_agent_system.modules.operations.alert.subprocess.run", fake_run)
    result = probe_application_ready("http://127.0.0.1:8010/health/ready")
    assert result.healthy is False


def _cert_stamp(days: int) -> str:
    # openssl x509 -enddate prints e.g. "notAfter=Nov  5 13:16:28 2026 GMT"
    target = datetime.now(UTC) + timedelta(days=days)
    return target.strftime("notAfter=%b %d %H:%M:%S %Y GMT\n")


def test_certificate_days_thresholds(monkeypatch) -> None:
    # account for the integer-day floor: a N-day offset can report N-1 or N
    for days, healthy in (
        (35, True),
        (29, False),
        (13, False),
        (6, False),
        (0, False),
        (-1, False),
    ):
        def fake_run(cmd, days=days, **kwargs):
            return _FakeCompletedProcess(0, _cert_stamp(days))

        monkeypatch.setattr("os_agent_system.modules.operations.alert.subprocess.run", fake_run)
        result = probe_certificate_days("/x/fullchain.pem")
        assert (
            result.healthy is healthy
        ), f"days={days} expected healthy={healthy}, got {result.message}"


def test_credential_file_must_be_0600(tmp_path: Path) -> None:
    path = tmp_path / "smtp-auth"
    path.write_text("secret", encoding="utf-8")
    path.chmod(0o600)
    assert _read_credential_file(str(path)) == "secret"

    path.chmod(0o644)
    with pytest.raises(SystemExit) as exc:
        _read_credential_file(str(path))
    assert "must be a 0600" in str(exc.value)


def test_credential_file_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real-auth"
    target.write_text("secret", encoding="utf-8")
    target.chmod(0o600)
    link = tmp_path / "auth-link"
    link.symlink_to(target)
    with pytest.raises(SystemExit) as exc:
        _read_credential_file(str(link))
    assert "must be a 0600" in str(exc.value)


def test_backup_receipt_within_window_is_healthy(tmp_path: Path) -> None:
    receipt = tmp_path / "receipts.jsonl"
    fresh = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    receipt.write_text(
        f'{{"backup_id": "b1", "created_at": "{fresh}", "status": "verified"}}\n',
        encoding="utf-8",
    )
    result = probe_recent_backup(str(receipt))
    assert result.healthy is True


def test_backup_receipt_stale_is_problem(tmp_path: Path) -> None:
    receipt = tmp_path / "receipts.jsonl"
    old = (datetime.now(UTC) - timedelta(hours=30)).isoformat()
    receipt.write_text(
        f'{{"backup_id": "b1", "created_at": "{old}", "status": "verified"}}\n',
        encoding="utf-8",
    )
    result = probe_recent_backup(str(receipt))
    assert result.healthy is False
    assert "over 26h" in result.message


def test_backup_receipt_too_far_in_the_future_is_problem(tmp_path: Path) -> None:
    receipt = tmp_path / "receipts.jsonl"
    future = (datetime.now(UTC) + timedelta(minutes=6)).isoformat()
    receipt.write_text(
        f'{{"backup_id": "b1", "created_at": "{future}", "status": "verified"}}\n',
        encoding="utf-8",
    )
    result = probe_recent_backup(str(receipt))
    assert result.healthy is False
    assert "future" in result.message


def test_missing_receipt_log_is_problem(tmp_path: Path) -> None:
    result = probe_recent_backup(str(tmp_path / "does-not-exist.jsonl"))
    assert result.healthy is False
    assert "no backup receipt log" in result.message


def test_alert_days_are_ordered() -> None:
    assert ALERT_DAYS == (30, 14, 7)


def _smtp_auth_file(tmp_path: Path) -> Path:
    path = tmp_path / "smtp-auth"
    path.write_text("fixture-auth", encoding="utf-8")
    path.chmod(0o600)
    return path


def _deletion_alert_args(auth_file: Path) -> list[str]:
    return [
        "--deletion-unit",
        "os-agent-deletion-queue.service",
        "--recipient",
        "ops@example.test",
        "--smtp-user",
        "ops@example.test",
        "--smtp-auth-file",
        str(auth_file),
    ]


def test_deletion_sla_success_is_silent(monkeypatch, tmp_path: Path, capsys) -> None:
    def fake_run(cmd, **kwargs):
        assert cmd[-1] == "os-agent-deletion-queue.service"
        return _FakeCompletedProcess(
            0, "Result=success\nExecMainStatus=0\nActiveState=inactive\n"
        )

    monkeypatch.setattr("os_agent_system.modules.operations.alert.subprocess.run", fake_run)
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.send_email",
        lambda **kwargs: sent.append(kwargs),
    )
    assert main(_deletion_alert_args(_smtp_auth_file(tmp_path))) == 0
    assert sent == []
    assert capsys.readouterr().out == "deletion SLA check healthy; no alert sent\n"


def test_deletion_sla_overdue_sends_generic_email(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.subprocess.run",
        lambda *args, **kwargs: _FakeCompletedProcess(
            0,
            "Result=exit-code\nExecMainStatus=3\nActiveState=failed\n"
            "StatusText=request=secret-participant-id\n",
        ),
    )
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.send_email",
        lambda **kwargs: sent.append(kwargs),
    )
    assert main(_deletion_alert_args(_smtp_auth_file(tmp_path))) == 0
    assert sent[0]["subject"] == "[os-agent] 告警: 删除请求 SLA 超期"
    assert "overdue" in str(sent[0]["body"])
    assert "secret-participant-id" not in str(sent[0]["body"])
    assert "secret-participant-id" not in capsys.readouterr().out


def test_deletion_sla_probe_email_is_explicitly_synthetic(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.subprocess.run",
        lambda *args, **kwargs: _FakeCompletedProcess(
            0, "Result=exit-code\nExecMainStatus=3\nActiveState=failed\n"
        ),
    )
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.send_email",
        lambda **kwargs: sent.append(kwargs),
    )
    arguments = _deletion_alert_args(_smtp_auth_file(tmp_path))
    arguments[1] = "os-agent-deletion-queue-probe.service"
    assert main(arguments) == 0
    assert sent[0]["subject"] == "[os-agent] 合成测试: 删除请求 SLA 超期 - 非真实"
    assert "合成测试" in str(sent[0]["body"])
    assert "非真实删除超期" in str(sent[0]["body"])


def test_deletion_sla_status_read_failure_sends_unavailable_alert(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("unavailable")),
    )
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.send_email",
        lambda **kwargs: sent.append(kwargs),
    )
    assert main(_deletion_alert_args(_smtp_auth_file(tmp_path))) == 0
    assert sent[0]["subject"] == "[os-agent] 告警: 删除请求 SLA 状态不可用"


def test_deletion_sla_non_overdue_exit_is_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.subprocess.run",
        lambda *args, **kwargs: _FakeCompletedProcess(
            0, "Result=exit-code\nExecMainStatus=1\nActiveState=failed\n"
        ),
    )
    result = probe_deletion_sla_unit("os-agent-deletion-queue.service")
    assert result.healthy is False
    assert result.message == "deletion SLA status is unavailable"


def test_deletion_sla_rejects_unapproved_unit() -> None:
    with pytest.raises(SystemExit, match="unsupported deletion SLA unit"):
        probe_deletion_sla_unit("arbitrary.service")
    with pytest.raises(SystemExit):
        main(
            [
                "--deletion-unit",
                "arbitrary.service",
                "--recipient",
                "ops@example.test",
                "--smtp-user",
                "ops@example.test",
                "--smtp-auth-file",
                "/not-used",
            ]
        )


def test_deletion_sla_smtp_failure_propagates(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.subprocess.run",
        lambda *args, **kwargs: _FakeCompletedProcess(
            0, "Result=exit-code\nExecMainStatus=3\nActiveState=failed\n"
        ),
    )
    monkeypatch.setattr(
        "os_agent_system.modules.operations.alert.send_email",
        lambda **kwargs: (_ for _ in ()).throw(OSError("smtp unavailable")),
    )
    with pytest.raises(OSError, match="smtp unavailable"):
        main(_deletion_alert_args(_smtp_auth_file(tmp_path)))
    assert capsys.readouterr().out == ""


def test_deletion_sla_systemd_units_are_narrow() -> None:
    root = Path(__file__).resolve().parents[2]
    queue = (root / "infra/systemd/os-agent-deletion-queue.service").read_text(
        encoding="utf-8"
    )
    alert = (root / "infra/systemd/os-agent-deletion-sla-alert@.service").read_text(
        encoding="utf-8"
    )
    assert "OnFailure=os-agent-deletion-sla-alert@%n.service" in queue
    assert "--deletion-unit %i" in alert
    assert "LoadCredential=smtp_auth:" in alert
    assert "DynamicUser=yes" in alert
    assert "User=root" not in alert
    assert "Group=root" not in alert
    assert "RuntimeDirectory=os-agent-deletion-sla-alert-%i" in alert
    assert "%t/os-agent-deletion-sla-alert-%i/smtp_auth" in alert
    assert "pgpass" not in alert
    assert "os-agent-admin" not in alert
