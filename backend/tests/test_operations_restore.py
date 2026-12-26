from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import User
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.operations import restore as restore_module
from os_agent_system.modules.operations.restore import (
    RestoreConfig,
    _sqlalchemy_database_url,
    load_and_verify_restore_inputs,
    privacy_ledger_freshness_evidence,
    reconcile_restored_privacy,
    recovery_point_evidence,
    verify_incident_boundary_receipt,
    verify_privacy_fetch_receipt,
)
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    subject_tombstone_sha256,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTAINER_RESTORE_HELPER = (
    PROJECT_ROOT / "infra/scripts/os-agent-container-pg-restore.sh"
)


def _write_restore_fixture(tmp_path: Path) -> tuple[Path, Path]:
    dump = tmp_path / "database.pgcustom"
    dump.write_bytes(b"fixture-custom-dump")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "backup_id": "20260730T120000Z-a1b2c3d4",
                "created_at": datetime.now(UTC).isoformat(),
                "format": "postgresql-custom",
                "database_name": "os_agent",
                "alembic_revision": "6c7d2a91e4f0",
                "dump": {
                    "object_key": "os-agent/postgresql/fixture/database.pgcustom",
                    "sha256": (
                        "24d0d0b8739f5d170e512ed9f04ec6a0"
                        "731cea13f4747b606ba0c22824986648"
                    ),
                    "size_bytes": 19,
                    "server_side_encryption": "AES256",
                },
                "restore_target": {
                    "rpo_hours": 24,
                    "rto_hours": 4,
                },
            }
        ),
        encoding="utf-8",
    )
    return manifest, dump


def test_restore_config_requires_explicit_isolated_empty_database_name(
    tmp_path: Path,
) -> None:
    config = RestoreConfig(
        target_database_url=(
            "postgresql://os_agent_restore@127.0.0.1/"
            "os_agent_restore_drill_20260730"
        ),
        manifest_path=tmp_path / "manifest.json",
        dump_path=tmp_path / "database.pgcustom",
        pg_restore_path=Path("/usr/bin/pg_restore"),
    )
    assert config.target_database_name == "os_agent_restore_drill_20260730"

    with pytest.raises(ValueError, match="isolated target"):
        RestoreConfig(
            target_database_url="postgresql://os_agent_restore@127.0.0.1/os_agent",
            manifest_path=tmp_path / "manifest.json",
            dump_path=tmp_path / "database.pgcustom",
            pg_restore_path=Path("/usr/bin/pg_restore"),
        ).validate_url()

    with pytest.raises(ValueError, match="must not contain a password"):
        RestoreConfig(
            target_database_url=(
                "postgresql://os_agent_restore:secret@127.0.0.1/"
                "os_agent_restore_drill_20260730"
            ),
            manifest_path=tmp_path / "manifest.json",
            dump_path=tmp_path / "database.pgcustom",
            pg_restore_path=Path("/usr/bin/pg_restore"),
        ).validate_url()

    with pytest.raises(ValueError, match="must use os_agent_restore"):
        RestoreConfig(
            target_database_url=(
                "postgresql://restore@127.0.0.1/"
                "os_agent_restore_drill_20260730"
            ),
            manifest_path=tmp_path / "manifest.json",
            dump_path=tmp_path / "database.pgcustom",
            pg_restore_path=Path("/usr/bin/pg_restore"),
        ).validate_url()

    with pytest.raises(ValueError, match="must target a local"):
        RestoreConfig(
            target_database_url=(
                "postgresql://os_agent_restore@db.example.test/"
                "os_agent_restore_drill_20260730"
            ),
            manifest_path=tmp_path / "manifest.json",
            dump_path=tmp_path / "database.pgcustom",
            pg_restore_path=Path("/usr/bin/pg_restore"),
        ).validate_url()

    RestoreConfig(
        target_database_url=(
            "postgresql://os_agent_restore@/"
            "os_agent_restore_drill_20260730?host=/var/run/postgresql"
        ),
        manifest_path=tmp_path / "manifest.json",
        dump_path=tmp_path / "database.pgcustom",
        pg_restore_path=Path("/usr/bin/pg_restore"),
    ).validate_url()


def test_restore_database_checks_select_installed_psycopg_driver(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class FakeResult:
        def __init__(self, statement: str) -> None:
            self.statement = statement

        def one(self) -> tuple[str, str, str, str, int, str]:
            return (
                "os_agent_restore_drill_20260730",
                "os_agent_restore",
                "os_agent_restore",
                "127.0.0.1",
                5432,
                "os-agent-production-lhins-fkzfrlxk",
            )

        def scalar_one(self) -> str | int | bool:
            if "version_num" in self.statement:
                return "7e4a1c9b2d60"
            if "to_regclass" in self.statement:
                return False
            return 0

    class FakeConnection:
        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(
            self,
            statement: object,
            _parameters: object | None = None,
        ) -> FakeResult:
            return FakeResult(str(statement))

    class FakeEngine:
        def connect(self) -> FakeConnection:
            return FakeConnection()

        def dispose(self) -> None:
            return None

    database_urls: list[str] = []

    def fake_create_engine(
        database_url: str,
        *,
        pool_pre_ping: bool,
    ) -> FakeEngine:
        assert pool_pre_ping is True
        database_urls.append(database_url)
        return FakeEngine()

    monkeypatch.setattr(restore_module, "create_engine", fake_create_engine)
    config = RestoreConfig(
        target_database_url=(
            "postgresql://os_agent_restore@127.0.0.1:5432/"
            "os_agent_restore_drill_20260730"
        ),
        manifest_path=tmp_path / "manifest.json",
        dump_path=tmp_path / "database.pgcustom",
        pg_restore_path=tmp_path / "pg_restore",
    )

    restore_module._assert_empty_target_database(config)
    evidence = restore_module._collect_database_evidence(config)

    expected = (
        "postgresql+psycopg://os_agent_restore@127.0.0.1:5432/"
        "os_agent_restore_drill_20260730"
    )
    assert database_urls == [expected, expected]
    assert evidence["alembic_revision"] == "7e4a1c9b2d60"


def test_container_restore_helper_uses_read_only_bound_inputs(
    tmp_path: Path,
) -> None:
    input_directory = tmp_path / "input"
    input_directory.mkdir(mode=0o700)
    dump = input_directory / "database.pgcustom"
    dump.write_bytes(b"PGDMP restore fixture")
    dump.chmod(0o600)
    pgpass = tmp_path / "restore.pgpass"
    pgpass.write_text(
        "127.0.0.1:5432:os_agent_restore_drill_20260730:"
        "os_agent_restore:test-secret\n",
        encoding="utf-8",
    )
    pgpass.chmod(0o600)
    docker_args = tmp_path / "docker-args"
    fake_docker = tmp_path / "fake-docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "printf '%s\\n' \"$@\" > \"$OS_AGENT_FAKE_DOCKER_ARGS\"\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o700)
    target_url = (
        "postgresql://os_agent_restore@127.0.0.1:5432/"
        "os_agent_restore_drill_20260730"
    )
    environment = {
        **os.environ,
        "OS_AGENT_CONTAINER_RESTORE_TEST_MODE": "1",
        "OS_AGENT_DOCKER_BIN": str(fake_docker),
        "OS_AGENT_FAKE_DOCKER_ARGS": str(docker_args),
        "OS_AGENT_RESTORE_INPUT_DIRECTORY": str(input_directory),
        "PGPASSFILE": str(pgpass),
    }

    result = subprocess.run(
        [
            "/bin/bash",
            str(CONTAINER_RESTORE_HELPER),
            "--exit-on-error",
            "--no-owner",
            "--no-acl",
            "--dbname",
            target_url,
            str(dump),
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    arguments = docker_args.read_text(encoding="utf-8").splitlines()
    assert arguments[arguments.index("--network") + 1] == (
        "container:os-agent-postgres"
    )
    assert arguments[arguments.index("--cap-drop") + 1] == "ALL"
    assert f"{input_directory}:/restore:ro" in arguments
    assert f"{pgpass}:/run/secrets/pgpass:ro" in arguments
    assert "--no-comments" in arguments
    assert "test-secret" not in result.stdout + result.stderr


def test_restore_inputs_require_exact_dump_size_and_sha256(tmp_path: Path) -> None:
    manifest_path, dump_path = _write_restore_fixture(tmp_path)

    manifest = load_and_verify_restore_inputs(manifest_path, dump_path)

    assert manifest["backup_id"] == "20260730T120000Z-a1b2c3d4"

    dump_path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="size"):
        load_and_verify_restore_inputs(manifest_path, dump_path)


def test_recovery_point_must_be_current_and_within_rpo(tmp_path: Path) -> None:
    manifest_path, dump_path = _write_restore_fixture(tmp_path)
    manifest = load_and_verify_restore_inputs(manifest_path, dump_path)
    now = datetime.now(UTC)

    evidence = recovery_point_evidence(manifest, now=now)

    assert evidence["rpo_hours"] == 24
    assert evidence["within_rpo"] is True
    manifest["created_at"] = (now - timedelta(hours=25)).isoformat()
    with pytest.raises(ValueError, match="exceeds the declared RPO"):
        recovery_point_evidence(manifest, now=now)
    manifest["created_at"] = (now + timedelta(minutes=6)).isoformat()
    with pytest.raises(ValueError, match="future"):
        recovery_point_evidence(manifest, now=now)


def test_privacy_ledger_digest_is_bound_for_restore(tmp_path: Path) -> None:
    ledger = tmp_path / "privacy-ledger.json"
    ledger.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "source": "independent_privacy_tombstone_export",
                "export_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                "generated_at": datetime.now(UTC).isoformat(),
                "source_database_identity": {
                    "current_database": "os_agent",
                    "current_user": "os_agent_privacy",
                    "session_user": "os_agent_privacy",
                    "inet_server_addr": "127.0.0.1",
                    "inet_server_port": 5432,
                    "cluster_name": "os-agent-production-lhins-fkzfrlxk",
                },
                "entries": [
                    {
                        "request_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                        "subject_sha256": subject_tombstone_sha256(
                            "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
                        ),
                        "requested_at": datetime.now(UTC).isoformat(),
                        "status": "completed",
                        "completed_at": datetime.now(UTC).isoformat(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    expected = hashlib.sha256(ledger.read_bytes()).hexdigest()

    from os_agent_system.modules.operations.restore import load_privacy_ledger

    payload = load_privacy_ledger(ledger, expected)
    assert len(payload["entries"][0]["subject_sha256"]) == 64

    with pytest.raises(ValueError, match="SHA-256"):
        load_privacy_ledger(ledger, "0" * 64)

    payload["generated_at"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    freshness = privacy_ledger_freshness_evidence(
        payload,
        failure_observed_at=datetime.now(UTC),
    )
    assert freshness["status"] == "verified"

    payload["generated_at"] = (datetime.now(UTC) - timedelta(minutes=11)).isoformat()
    with pytest.raises(ValueError, match="stale"):
        privacy_ledger_freshness_evidence(
            payload,
            failure_observed_at=datetime.now(UTC),
        )
    failure_boundary = datetime.now(UTC)
    payload["generated_at"] = (
        failure_boundary + timedelta(seconds=1)
    ).isoformat()
    with pytest.raises(ValueError, match="after the failure boundary"):
        privacy_ledger_freshness_evidence(
            payload,
            failure_observed_at=failure_boundary,
        )


def test_privacy_restore_requires_owner_only_incident_boundary_receipt(
    tmp_path: Path,
) -> None:
    observed_at = datetime.now(UTC) - timedelta(minutes=3)
    confirmed_at = observed_at + timedelta(minutes=1)
    receipt = tmp_path / "incident-boundary.json"
    receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "os-agent-incident-boundary",
                "status": "confirmed",
                "incident_id": "dddddddd-dddd-dddd-dddd-dddddddddddd",
                "instance_id": "lhins-fkzfrlxk",
                "failure_observed_at": observed_at.isoformat(),
                "confirmed_at": confirmed_at.isoformat(),
                "confirmed_by": "production-incident-commander",
            }
        ),
        encoding="utf-8",
    )
    receipt.chmod(0o600)

    evidence = verify_incident_boundary_receipt(
        receipt,
        now=confirmed_at + timedelta(minutes=1),
    )

    assert evidence["status"] == "verified"
    assert evidence["failure_observed_at"] == observed_at.isoformat()
    assert len(evidence["receipt_sha256"]) == 64

    receipt.chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        verify_incident_boundary_receipt(receipt)


def test_incident_boundary_receipt_rejects_wrong_target_and_time(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC)
    receipt = tmp_path / "incident-boundary.json"
    payload = {
        "schema_version": 1,
        "source": "os-agent-incident-boundary",
        "status": "confirmed",
        "incident_id": "dddddddd-dddd-dddd-dddd-dddddddddddd",
        "instance_id": "wrong-instance",
        "failure_observed_at": now.isoformat(),
        "confirmed_at": now.isoformat(),
        "confirmed_by": "production-incident-commander",
    }
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    receipt.chmod(0o600)
    with pytest.raises(ValueError, match="target"):
        verify_incident_boundary_receipt(receipt, now=now)

    payload["instance_id"] = "lhins-fkzfrlxk"
    payload["confirmed_at"] = (now - timedelta(minutes=1)).isoformat()
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="precedes"):
        verify_incident_boundary_receipt(receipt, now=now)


def test_privacy_fetch_receipt_requires_v2_ledger_binding(
    tmp_path: Path,
) -> None:
    ledger = {
        "export_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
    }
    receipt = tmp_path / "privacy-fetch.json"
    payload = {
        "schema_version": 2,
        "source": "independent_privacy_tombstone_fetch",
        "status": "verified",
        "storage_backend": "standard_cos",
        "export_id": ledger["export_id"],
        "object": {
            "key": "os-agent/privacy-ledgers/fixture.json",
            "sha256": "a" * 64,
            "verified": True,
        },
    }
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    receipt.chmod(0o600)

    evidence = verify_privacy_fetch_receipt(
        receipt,
        ledger=ledger,
        ledger_sha256="a" * 64,
    )

    assert evidence["status"] == "verified"
    payload["schema_version"] = 1
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="source binding"):
        verify_privacy_fetch_receipt(
            receipt,
            ledger=ledger,
            ledger_sha256="a" * 64,
        )


def test_restored_privacy_revokes_every_token_and_blocks_unscrubbed_user(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(
            external_subject="pilot:restore-fixture",
            status="active",
        )
        session.add(user)
        session.flush()
        session.add(
            AccessToken(
                user_id=user.id,
                label="restored",
                token_digest=digest_access_token("fixture", "p" * 32),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        user_id = user.id
    ledger = {
        "entries": [
            {
                "request_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "subject_sha256": subject_tombstone_sha256(user_id),
            }
        ]
    }

    with database.session_factory.begin() as session:
        evidence = reconcile_restored_privacy(session, ledger)

    assert evidence["all_restored_tokens_revoked"] is True
    assert evidence["privacy_reconciliation"] == "blocked"
    assert evidence["unresolved_tombstones"][0][
        "subject_sha256"
    ] == subject_tombstone_sha256(user_id)
    with database.session_factory() as session:
        token = session.scalar(
            select(AccessToken).where(AccessToken.user_id == user_id)
        )
    assert token is not None
    assert token.status == "revoked"


def test_restored_privacy_blocks_original_id_retained_only_in_request_row(
    database: Database,
) -> None:
    user_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    with database.session_factory.begin() as session:
        session.add(
            DataDeletionRequest(
                user_id=user_id,
                subject_tombstone_sha256=subject_tombstone_sha256(user_id),
                status="pending",
            )
        )
    ledger = {
        "entries": [
            {
                "request_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "subject_sha256": subject_tombstone_sha256(user_id),
            }
        ]
    }

    with database.session_factory.begin() as session:
        evidence = reconcile_restored_privacy(session, ledger)

    assert evidence["privacy_reconciliation"] == "blocked"
    assert evidence["unresolved_tombstones"][0]["remaining_rows"][
        "data_deletion_requests"
    ] == 1


def test_restored_privacy_blocks_original_id_retained_only_as_audit_resource(
    database: Database,
) -> None:
    user_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    with database.session_factory.begin() as session:
        session.add(
            AuditEvent(
                actor_user_id=None,
                action="operator_participant_disabled",
                outcome="success",
                resource_type="user",
                resource_id=user_id,
                request_id="44444444-4444-4444-4444-444444444444",
            )
        )
    ledger = {
        "entries": [
            {
                "request_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "subject_sha256": subject_tombstone_sha256(user_id),
            }
        ]
    }

    with database.session_factory.begin() as session:
        evidence = reconcile_restored_privacy(session, ledger)

    assert evidence["privacy_reconciliation"] == "blocked"
    assert evidence["unresolved_tombstones"][0]["remaining_rows"][
        "audit_events.resource_id"
    ] == 1


def test_sqlalchemy_database_url_upgrades_to_psycopg_driver() -> None:
    assert (
        _sqlalchemy_database_url(
            "postgresql://os_agent_restore@127.0.0.1:5432/"
            "os_agent_restore_drill_20260730"
        )
        == "postgresql+psycopg://os_agent_restore@127.0.0.1:5432/"
        "os_agent_restore_drill_20260730"
    )
    assert (
        _sqlalchemy_database_url(
            "postgres://os_agent_restore@127.0.0.1/os_agent_restore_drill"
        )
        == "postgresql+psycopg://os_agent_restore@127.0.0.1/"
        "os_agent_restore_drill"
    )
