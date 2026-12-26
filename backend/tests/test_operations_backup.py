from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from os_agent_system.modules.operations import backup as backup_module
from os_agent_system.modules.operations.backup import (
    BackupConfig,
    InstanceRoleCredential,
    _config_from_environment,
    build_backup_manifest,
    download_verified_object,
    parse_instance_role_credential,
    upload_encrypted_object,
)
from os_agent_system.modules.operations.privacy_ledger import (
    _validate_privacy_database_url,
    _verify_privacy_database_identity,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRECREATED_DUMP_ADAPTER = (
    PROJECT_ROOT / "infra/scripts/os-agent-use-precreated-pg-dump.sh"
)
CONTAINER_DUMP_HELPER = (
    PROJECT_ROOT / "infra/scripts/os-agent-container-pg-dump.sh"
)


class FakeStreamBody:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def get_stream(self, chunk_size: int) -> list[bytes]:
        return [
            self.payload[index : index + chunk_size]
            for index in range(0, len(self.payload), chunk_size)
        ]


class FakeCosClient:
    def __init__(self) -> None:
        self.put_calls: list[dict[str, Any]] = []
        self.head_calls: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, str]:
        self.put_calls.append(kwargs)
        return {"x-cos-server-side-encryption": "AES256"}

    def head_object(self, **kwargs: Any) -> dict[str, str]:
        self.head_calls.append(kwargs)
        metadata = self.put_calls[-1]["Metadata"]
        body = self.put_calls[-1]["Body"]
        return {
            "Content-Length": str(Path(body.name).stat().st_size),
            "x-cos-server-side-encryption": "AES256",
            "x-cos-meta-sha256": metadata["x-cos-meta-sha256"],
        }

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.head_calls.append(kwargs)
        body = self.put_calls[-1]["Body"]
        return {"Body": FakeStreamBody(Path(body.name).read_bytes())}


def test_precreated_dump_adapter_copies_bound_dump(tmp_path: Path) -> None:
    source = tmp_path / "precreated.pgcustom"
    source.write_bytes(b"PGDMP bounded fixture")
    source.chmod(0o600)
    output = tmp_path / "20260730T120000Z-a1b2c3d4.pgcustom"
    environment = {
        **os.environ,
        "OS_AGENT_PRECREATED_DUMP_SOURCE": str(source),
        "OS_AGENT_PRECREATED_DUMP_DIRECTORY": str(tmp_path),
    }

    result = subprocess.run(
        [
            str(PRECREATED_DUMP_ADAPTER),
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(output),
            "postgresql://os_agent_backup@127.0.0.1:5432/os_agent",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert output.read_bytes() == source.read_bytes()
    assert output.stat().st_mode & 0o777 == 0o600


def test_precreated_dump_adapter_rejects_unbound_database_url(
    tmp_path: Path,
) -> None:
    source = tmp_path / "precreated.pgcustom"
    source.write_bytes(b"PGDMP bounded fixture")
    source.chmod(0o600)
    environment = {
        **os.environ,
        "OS_AGENT_PRECREATED_DUMP_SOURCE": str(source),
        "OS_AGENT_PRECREATED_DUMP_DIRECTORY": str(tmp_path),
    }

    result = subprocess.run(
        [
            str(PRECREATED_DUMP_ADAPTER),
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(tmp_path / "20260730T120000Z-a1b2c3d4.pgcustom"),
            "postgresql://postgres@127.0.0.1:5432/os_agent",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0


def test_container_dump_helper_stages_owner_only_dump(tmp_path: Path) -> None:
    runtime_directory = tmp_path / "runtime"
    runtime_directory.mkdir(mode=0o700)
    pgpass = runtime_directory / "pgpass"
    pgpass.write_text(
        "127.0.0.1:5432:os_agent:os_agent_backup:test-secret\n",
        encoding="utf-8",
    )
    pgpass.chmod(0o600)
    fake_docker = tmp_path / "fake-docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "printf 'PGDMP container fixture' >"
        ' \"$OS_AGENT_FAKE_DUMP_OUTPUT\"\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o700)
    output = runtime_directory / "precreated.pgcustom"
    environment = {
        **os.environ,
        "OS_AGENT_CONTAINER_DUMP_TEST_MODE": "1",
        "OS_AGENT_DOCKER_BIN": str(fake_docker),
        "OS_AGENT_FAKE_DUMP_OUTPUT": str(output),
    }

    result = subprocess.run(
        [
            str(CONTAINER_DUMP_HELPER),
            str(runtime_directory),
            str(pgpass),
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert output.read_bytes() == b"PGDMP container fixture"
    assert output.stat().st_mode & 0o777 == 0o600
    assert "test-secret" not in result.stdout + result.stderr


def test_container_dump_helper_runs_as_runtime_directory_owner(
    tmp_path: Path,
) -> None:
    runtime_directory = tmp_path / "runtime"
    runtime_directory.mkdir(mode=0o700)
    pgpass = runtime_directory / "pgpass"
    pgpass.write_text(
        "127.0.0.1:5432:os_agent:os_agent_backup:test-secret\n",
        encoding="utf-8",
    )
    pgpass.chmod(0o600)
    docker_args = tmp_path / "docker-args"
    output = runtime_directory / "precreated.pgcustom"
    fake_docker = tmp_path / "fake-docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "printf '%s\\n' \"$@\" > \"$OS_AGENT_FAKE_DOCKER_ARGS\"\n"
        "printf 'PGDMP container fixture' >"
        ' \"$OS_AGENT_FAKE_DUMP_OUTPUT\"\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o700)
    environment = {
        **os.environ,
        "OS_AGENT_CONTAINER_DUMP_TEST_MODE": "1",
        "OS_AGENT_DOCKER_BIN": str(fake_docker),
        "OS_AGENT_FAKE_DOCKER_ARGS": str(docker_args),
        "OS_AGENT_FAKE_DUMP_OUTPUT": str(output),
    }

    result = subprocess.run(
        [
            str(CONTAINER_DUMP_HELPER),
            str(runtime_directory),
            str(pgpass),
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    arguments = docker_args.read_text(encoding="utf-8").splitlines()
    user_index = arguments.index("--user")
    assert arguments[user_index + 1] == (
        f"{runtime_directory.stat().st_uid}:"
        f"{runtime_directory.stat().st_gid}"
    )
    assert arguments[arguments.index("--cap-drop") + 1] == "ALL"


def test_parse_instance_role_credential_requires_success_and_all_fields() -> None:
    credential = parse_instance_role_credential(
        json.dumps(
            {
                "Code": "Success",
                "TmpSecretId": "temporary-id",
                "TmpSecretKey": "temporary-key",
                "Token": "temporary-token",
                "Expiration": "2026-07-31T00:00:00Z",
            }
        ).encode()
    )

    assert credential == InstanceRoleCredential(
        secret_id="temporary-id",
        secret_key="temporary-key",
        token="temporary-token",
        expiration="2026-07-31T00:00:00Z",
    )
    assert "temporary-key" not in repr(credential)

    with pytest.raises(ValueError, match="metadata credential request failed"):
        parse_instance_role_credential(b'{"Code":"UnauthorizedOperation"}')


def test_backup_config_rejects_password_in_database_url(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must not contain a password"):
        BackupConfig(
            database_url="postgresql://user:secret@127.0.0.1/os_agent",
            bucket="os-agent-backup-1250000000",
            region="ap-shanghai",
            role_name="OsAgentBackupRole",
            object_prefix="os-agent/postgresql",
            runtime_directory=tmp_path,
            pg_dump_path=Path("/usr/bin/pg_dump"),
        ).validate()

    with pytest.raises(ValueError, match="must use os_agent_backup"):
        BackupConfig(
            database_url="postgresql://owner@127.0.0.1/os_agent",
            bucket="os-agent-backup-1250000000",
            region="ap-shanghai",
            role_name="OsAgentBackupRole",
            object_prefix="os-agent/postgresql",
            runtime_directory=tmp_path,
            pg_dump_path=Path("/usr/bin/pg_dump"),
        ).validate()

    with pytest.raises(ValueError, match=r"must target 127\.0\.0\.1"):
        BackupConfig(
            database_url="postgresql://os_agent_backup@db.example.test/os_agent",
            bucket="os-agent-backup-1250000000",
            region="ap-shanghai",
            role_name="OsAgentBackupRole",
            object_prefix="os-agent/postgresql",
            runtime_directory=tmp_path,
            pg_dump_path=Path("/usr/bin/pg_dump"),
        ).validate()


def test_database_evidence_selects_installed_psycopg_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResult:
        def one(self) -> tuple[str, str, str, str, str, str]:
            return (
                "os_agent",
                "os_agent_backup",
                "os_agent_backup",
                "127.0.0.1",
                "os-agent-production-lhins-fkzfrlxk",
                "6c7d2a91e4f0",
            )

    class FakeConnection:
        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, _statement: object) -> FakeResult:
            return FakeResult()

    class FakeEngine:
        def connect(self) -> FakeConnection:
            return FakeConnection()

        def dispose(self) -> None:
            return None

    def fake_create_engine(
        database_url: str,
        *,
        pool_pre_ping: bool,
    ) -> FakeEngine:
        assert pool_pre_ping is True
        assert database_url == (
            "postgresql+psycopg://"
            "os_agent_backup@127.0.0.1:5432/os_agent"
        )
        return FakeEngine()

    monkeypatch.setattr(backup_module, "create_engine", fake_create_engine)

    evidence = backup_module._current_database_evidence(
        "postgresql://os_agent_backup@127.0.0.1:5432/os_agent"
    )

    assert evidence["current_database"] == "os_agent"
    assert evidence["current_user"] == "os_agent_backup"


def test_privacy_ledger_database_is_bound_to_local_production_identity() -> None:
    _validate_privacy_database_url(
        "postgresql+psycopg://"
        "os_agent_privacy@127.0.0.1:5432/os_agent"
    )
    _verify_privacy_database_identity(
        {
            "current_database": "os_agent",
            "current_user": "os_agent_privacy",
            "session_user": "os_agent_privacy",
            "inet_server_addr": "127.0.0.1",
            "inet_server_port": 5432,
            "cluster_name": "os-agent-production-lhins-fkzfrlxk",
        }
    )
    with pytest.raises(ValueError, match="privacy database URL"):
        _validate_privacy_database_url(
            "postgresql+psycopg://"
            "os_agent_runtime@127.0.0.1:5432/os_agent"
        )
    with pytest.raises(ValueError, match="local PostgreSQL"):
        _validate_privacy_database_url(
            "postgresql+psycopg://"
            "os_agent_privacy@db.example.test:5432/os_agent"
        )
    with pytest.raises(ValueError, match="production-bound"):
        _verify_privacy_database_identity(
            {
                "current_database": "os_agent",
                "current_user": "os_agent_runtime",
                "session_user": "os_agent_runtime",
                "inet_server_addr": "127.0.0.1",
                "inet_server_port": 5432,
                "cluster_name": "os-agent-production-lhins-fkzfrlxk",
            }
        )


def test_privacy_identity_accepts_container_nat_for_bound_cluster() -> None:
    _verify_privacy_database_identity(
        {
            "current_database": "os_agent",
            "current_user": "os_agent_privacy",
            "session_user": "os_agent_privacy",
            "inet_server_addr": "172.22.0.2",
            "inet_server_port": 5432,
            "cluster_name": "os-agent-production-lhins-fkzfrlxk",
        }
    )


def test_privacy_identity_rejects_unbound_database_cluster() -> None:
    with pytest.raises(ValueError, match="production-bound"):
        _verify_privacy_database_identity(
            {
                "current_database": "os_agent",
                "current_user": "os_agent_privacy",
                "session_user": "os_agent_privacy",
                "inet_server_addr": "127.0.0.1",
                "inet_server_port": 5432,
                "cluster_name": "unexpected-cluster",
            }
        )


def test_cam_policy_matches_backup_object_calls_and_uses_appid() -> None:
    policy = json.loads(
        (
            PROJECT_ROOT
            / "infra/cam/os-agent-backup-role-policy.template.json"
        ).read_text(encoding="utf-8")
    )
    statement = policy["statement"][0]

    assert set(statement["action"]) == {
        "name/cos:HeadObject",
        "name/cos:PutObject",
    }
    assert "uid/REPLACE_WITH_APPID:" in statement["resource"][0]
    assert "UIN" not in statement["resource"][0]
    assert statement["resource"] == [
        (
            "qcs::cos:ap-shanghai:uid/REPLACE_WITH_APPID:"
            "REPLACE_WITH_BUCKET_APPID/os-agent/postgresql/*"
        )
    ]

    reader_policy = json.loads(
        (
            PROJECT_ROOT
            / "infra/cam/os-agent-restore-reader-policy.template.json"
        ).read_text(encoding="utf-8")
    )
    assert set(reader_policy["statement"][0]["action"]) == {
        "name/cos:GetObject",
        "name/cos:HeadObject",
    }
    assert all(
        "/os-agent/postgresql/" in resource
        for resource in reader_policy["statement"][0]["resource"]
    )

    privacy_writer = json.loads(
        (
            PROJECT_ROOT
            / "infra/cam/os-agent-privacy-ledger-writer-policy.template.json"
        ).read_text(encoding="utf-8")
    )
    privacy_reader = json.loads(
        (
            PROJECT_ROOT
            / "infra/cam/os-agent-privacy-ledger-reader-policy.template.json"
        ).read_text(encoding="utf-8")
    )
    assert all(
        "/os-agent/privacy-ledgers/" in resource
        for policy in (privacy_writer, privacy_reader)
        for resource in policy["statement"][0]["resource"]
    )
    assert "cos_backup_writer" not in (
        PROJECT_ROOT
        / "infra/systemd/os-agent-privacy-ledger.service"
    ).read_text(encoding="utf-8")


def test_deletion_queue_timer_uses_only_privacy_database_identity() -> None:
    service = (
        PROJECT_ROOT / "infra/systemd/os-agent-deletion-queue.service"
    ).read_text(encoding="utf-8")
    timer = (
        PROJECT_ROOT / "infra/systemd/os-agent-deletion-queue.timer"
    ).read_text(encoding="utf-8")
    environment = (
        PROJECT_ROOT / "infra/env/os-agent-deletion-queue.env.example"
    ).read_text(encoding="utf-8")

    assert "os-agent-admin deletion-queue" in service
    assert "privacy_pgpass" in service
    assert "OnUnitActiveSec=1h" in timer
    assert "os_agent_privacy@127.0.0.1" in environment
    assert "OS_AGENT_ADMIN_DATABASE_URL" not in environment
    assert "OS_AGENT_RELEASE_DATABASE_URL" not in environment


def test_environment_uses_distinct_writer_and_restore_reader_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    writer_id = tmp_path / "writer-id"
    writer_key = tmp_path / "writer-key"
    reader_id = tmp_path / "reader-id"
    reader_key = tmp_path / "reader-key"
    for credential in (writer_id, writer_key, reader_id, reader_key):
        credential.write_text("fixture", encoding="utf-8")
        credential.chmod(0o600)
    monkeypatch.setenv(
        "OS_AGENT_BACKUP_DATABASE_URL",
        "postgresql://os_agent_backup@127.0.0.1/os_agent",
    )
    monkeypatch.setenv("OS_AGENT_BACKUP_RUNTIME_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("OS_AGENT_BACKUP_COS_WRITER_ROLE_NAME", "fixture-writer")
    monkeypatch.setenv("OS_AGENT_BACKUP_COS_READER_ROLE_NAME", "fixture-reader")
    monkeypatch.setenv(
        "OS_AGENT_BACKUP_COS_WRITER_SECRET_ID_FILE",
        str(writer_id),
    )
    monkeypatch.setenv(
        "OS_AGENT_BACKUP_COS_WRITER_SECRET_KEY_FILE",
        str(writer_key),
    )
    monkeypatch.setenv(
        "OS_AGENT_BACKUP_COS_READER_SECRET_ID_FILE",
        str(reader_id),
    )
    monkeypatch.setenv(
        "OS_AGENT_BACKUP_COS_READER_SECRET_KEY_FILE",
        str(reader_key),
    )

    writer = _config_from_environment("run")
    reader = _config_from_environment("fetch")

    assert writer.cos_secret_id_file == writer_id
    assert writer.cos_secret_key_file == writer_key
    assert reader.cos_secret_id_file == reader_id
    assert reader.cos_secret_key_file == reader_key
    assert writer.role_name == "fixture-writer"
    assert reader.role_name == "fixture-reader"


def test_backup_credential_files_must_be_owner_only_regular_files(
    tmp_path: Path,
) -> None:
    secret_id = tmp_path / "secret-id"
    secret_key = tmp_path / "secret-key"
    secret_id.write_text("id", encoding="utf-8")
    secret_key.write_text("key", encoding="utf-8")
    secret_id.chmod(0o644)
    secret_key.chmod(0o600)
    config = BackupConfig(
        database_url="postgresql://os_agent_backup@127.0.0.1/os_agent",
        bucket="os-agent-backup-1250000000",
        region="ap-shanghai",
        role_name="",
        object_prefix="os-agent/postgresql",
        runtime_directory=tmp_path,
        pg_dump_path=Path(sys.executable),
        storage_backend="cos_credential_file",
        cos_secret_id_file=secret_id,
        cos_secret_key_file=secret_key,
    )

    with pytest.raises(ValueError, match="owner-only"):
        config.validate()

    secret_id.chmod(0o600)
    config.validate()


def test_build_backup_manifest_contains_integrity_and_restore_targets() -> None:
    created_at = datetime(2026, 7, 30, 12, 0, tzinfo=UTC)

    manifest = build_backup_manifest(
        backup_id="20260730T120000Z-a1b2c3d4",
        created_at=created_at,
        dump_key="os-agent/postgresql/2026/07/30/dump.pgcustom",
        dump_sha256="a" * 64,
        dump_size_bytes=1234,
        database_name="os_agent",
        alembic_revision="6c7d2a91e4f0",
        database_identity={
            "current_database": "os_agent",
            "current_user": "os_agent_backup",
            "session_user": "os_agent_backup",
            "inet_server_addr": "127.0.0.1",
            "cluster_name": "os-agent-production-lhins-fkzfrlxk",
            "alembic_revision": "6c7d2a91e4f0",
        },
    )

    assert manifest["format"] == "postgresql-custom"
    assert manifest["dump"]["sha256"] == "a" * 64
    assert manifest["dump"]["size_bytes"] == 1234
    assert manifest["restore_target"]["rpo_hours"] == 24
    assert manifest["restore_target"]["rto_hours"] == 4
    assert manifest["source_database_identity"]["current_user"] == "os_agent_backup"

    mounted_manifest = build_backup_manifest(
        backup_id="20260730T120000Z-a1b2c3d4",
        created_at=created_at,
        dump_key="os-agent/postgresql/2026/07/30/dump.pgcustom",
        dump_sha256="a" * 64,
        dump_size_bytes=1234,
        database_name="os_agent",
        alembic_revision="6c7d2a91e4f0",
        database_identity={
            "current_database": "os_agent",
            "current_user": "os_agent_backup",
            "session_user": "os_agent_backup",
            "inet_server_addr": "127.0.0.1",
            "cluster_name": "os-agent-production-lhins-fkzfrlxk",
            "alembic_revision": "6c7d2a91e4f0",
        },
        server_side_encryption="not_verified_by_mount",
    )
    assert (
        mounted_manifest["dump"]["server_side_encryption"]
        == "not_verified_by_mount"
    )


def test_upload_encrypted_object_verifies_size_hash_and_encryption(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "dump.pgcustom"
    payload.write_bytes(b"safe-backup-fixture")
    client = FakeCosClient()
    digest = "b" * 64

    receipt = upload_encrypted_object(
        client,
        bucket="os-agent-backup-1250000000",
        key="os-agent/postgresql/fixture/dump.pgcustom",
        local_path=payload,
        sha256=digest,
    )

    assert receipt["verified"] is True
    assert client.put_calls[0]["ServerSideEncryption"] == "AES256"
    assert client.put_calls[0]["EnableMD5"] is True
    assert client.put_calls[0]["Metadata"] == {"x-cos-meta-sha256": digest}
    assert client.head_calls == [
        {
            "Bucket": "os-agent-backup-1250000000",
            "Key": "os-agent/postgresql/fixture/dump.pgcustom",
        }
    ]


def test_download_verified_object_refuses_overwrite_and_checks_digest(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.pgcustom"
    source.write_bytes(b"restore-fixture")
    client = FakeCosClient()
    digest = (
        "70d14fc7806646da815d460028e7c8cc"
        "145b0cd08a157129f219c4638246a439"
    )
    with source.open("rb") as body:
        client.put_object(
            Bucket="os-agent-backup-1250000000",
            Key="os-agent/postgresql/fixture/database.pgcustom",
            Body=body,
            Metadata={"x-cos-meta-sha256": digest},
        )
    output = tmp_path / "downloaded.pgcustom"

    receipt = download_verified_object(
        client,
        bucket="os-agent-backup-1250000000",
        key="os-agent/postgresql/fixture/database.pgcustom",
        output_path=output,
        expected_sha256=digest,
        expected_size_bytes=15,
    )

    assert receipt["verified"] is True
    assert output.read_bytes() == b"restore-fixture"
    with pytest.raises(FileExistsError):
        download_verified_object(
            client,
            bucket="os-agent-backup-1250000000",
            key="os-agent/postgresql/fixture/database.pgcustom",
            output_path=output,
            expected_sha256=digest,
            expected_size_bytes=15,
        )


def test_failed_cos_download_is_quarantined_and_target_can_be_retried(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.pgcustom"
    source.write_bytes(b"tampered-payload")
    client = FakeCosClient()
    claimed_digest = hashlib.sha256(b"expected-payload").hexdigest()
    with source.open("rb") as body:
        client.put_object(
            Bucket="os-agent-backup-1250000000",
            Key="os-agent/postgresql/fixture/database.pgcustom",
            Body=body,
            Metadata={"x-cos-meta-sha256": claimed_digest},
        )
    output = tmp_path / "downloaded.pgcustom"

    with pytest.raises(RuntimeError, match="SHA-256"):
        download_verified_object(
            client,
            bucket="os-agent-backup-1250000000",
            key="os-agent/postgresql/fixture/database.pgcustom",
            output_path=output,
            expected_sha256=claimed_digest,
            expected_size_bytes=len(b"tampered-payload"),
        )

    assert not output.exists()
    quarantined = list(tmp_path.glob("downloaded.pgcustom.failed-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == b"tampered-payload"


def test_append_receipt_prunes_log_to_recent_bound(tmp_path: Path) -> None:
    receipt_log = tmp_path / "receipts.jsonl"
    limit = backup_module._RECEIPT_LOG_LINE_LIMIT
    assert limit > 1
    for index in range(limit + 3):
        backup_module._append_receipt(
            receipt_log,
            {"created_at": f"receipt-{index:04d}", "status": "verified"},
        )

    lines = receipt_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == limit, "日志应被截断为最近的 limit 行"
    last = json.loads(lines[-1])
    assert last["created_at"] == f"receipt-{limit + 2:04d}", "末行必须是最后一次回执"
    assert all(
        json.loads(line)["created_at"].startswith("receipt-")
        for line in lines
    ), "保留行都应是完整回执 JSON"

    mode = receipt_log.stat().st_mode & 0o777
    assert mode == 0o600, "截断后文件权限必须仍为 0600"
    assert not list(
        tmp_path.glob("receipts.jsonl.tmp-*")
    ), "原子替换不应残留临时半文件"


@pytest.fixture
def retained_backup_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> BackupConfig:
    directory = tmp_path / "retained"
    directory.mkdir(mode=0o700)
    config = BackupConfig(
        database_url="postgresql://os_agent_backup@127.0.0.1:5432/os_agent",
        bucket="os-agent-backup-1250000000", region="ap-shanghai", role_name="fixture",
        object_prefix="fixture-backup", runtime_directory=directory,
        pg_dump_path=Path(sys.executable),
    )
    monkeypatch.setattr(backup_module, "_current_database_evidence", lambda _: {
        "current_database": "os_agent", "alembic_revision": "fixture-revision",
        "current_user": "os_agent_backup", "session_user": "os_agent_backup",
        "cluster_name": "synthetic-only", "inet_server_addr": "127.0.0.1",
    })

    def dump(_config: BackupConfig, path: Path) -> None:
        path.write_bytes(b"PGDMP synthetic retained backup")
        path.chmod(0o600)

    monkeypatch.setattr(backup_module, "_run_pg_dump", dump)
    monkeypatch.setattr(backup_module, "_cos_credential", lambda _: None)

    objects: dict[str, tuple[bytes, str]] = {}

    class MemoryCos:
        def __init__(self, *, reader: bool) -> None:
            self.reader = reader
            self.objects = objects

        def put_object(self, **kwargs: Any) -> dict[str, str]:
            if self.reader:
                raise PermissionError("reader cannot PUT")
            self.objects[kwargs["Key"]] = (
                kwargs["Body"].read(), kwargs["Metadata"]["x-cos-meta-sha256"]
            )
            return {}

        def head_object(self, **kwargs: Any) -> dict[str, str]:
            body, digest = self.objects[kwargs["Key"]]
            return {"content-length": str(len(body)), "x-cos-server-side-encryption": "AES256",
                    "x-cos-meta-sha256": digest}

        def get_object(self, **kwargs: Any) -> dict[str, Any]:
            if not self.reader:
                raise PermissionError("writer cannot GET")
            return {"Body": FakeStreamBody(self.objects[kwargs["Key"]][0])}

    writer, reader = MemoryCos(reader=False), MemoryCos(reader=True)
    monkeypatch.setattr(backup_module, "_cos_client", lambda config, _: (
        reader if config.role_name == "fixture-reader" else writer
    ))
    return config


def test_retained_backup_keeps_inputs_readback_and_exclusive_receipt(
    retained_backup_case: BackupConfig,
) -> None:
    config = retained_backup_case
    reader = replace(config, role_name="fixture-reader")
    receipt = backup_module.run_backup(config, retain_local=True, readback_config=reader)
    local = receipt["local_retention"]
    for name in ("dump", "manifest"):
        original = Path(local[name]["path"])
        readback = Path(receipt["readback"][name]["output"])
        assert original.read_bytes() == readback.read_bytes()
        assert hashlib.sha256(original.read_bytes()).hexdigest() == local[name]["sha256"]
        assert original.stat().st_mode & 0o777 == 0o600
        assert readback.stat().st_mode & 0o777 == 0o600
    stored = config.runtime_directory / "retained-backup.receipt.json"
    assert json.loads(stored.read_text()) == receipt
    assert stored.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="empty"):
        backup_module.run_backup(config, retain_local=True, readback_config=reader)


@pytest.mark.parametrize("invalid_reader", ["missing", "credentials", "bucket", "region", "prefix"])
def test_retained_backup_rejects_invalid_reader_before_creating_inputs(
    retained_backup_case: BackupConfig, monkeypatch: pytest.MonkeyPatch, invalid_reader: str,
) -> None:
    config = retained_backup_case
    reader = replace(config, role_name="fixture-reader")
    if invalid_reader == "missing":
        reader = None
    elif invalid_reader == "credentials":
        reader = replace(reader, storage_backend="cos_credential_file")
    elif invalid_reader == "bucket":
        reader = replace(reader, bucket="other-backup-1250000000")
    elif invalid_reader == "region":
        reader = replace(reader, region="ap-beijing")
    else:
        reader = replace(reader, object_prefix="other-backup")
    monkeypatch.setattr(
        backup_module, "_current_database_evidence", lambda *_: pytest.fail("must fail before DB")
    )
    monkeypatch.setattr(
        backup_module, "_cos_client", lambda *_: pytest.fail("must fail before COS")
    )
    with pytest.raises(ValueError, match=r"reader|credential"):
        backup_module.run_backup(config, retain_local=True, readback_config=reader)
    assert not list(config.runtime_directory.iterdir())


def test_retained_backup_rejects_public_or_symlink_directory_before_dump(
    retained_backup_case: BackupConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        backup_module, "_run_pg_dump", lambda *_: pytest.fail("must reject before dump")
    )
    config = retained_backup_case
    config.runtime_directory.chmod(0o755)
    with pytest.raises(ValueError, match="owner-only"):
        backup_module.run_backup(config, retain_local=True)
    config.runtime_directory.chmod(0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(config.runtime_directory, target_is_directory=True)
    with pytest.raises(ValueError, match="directory"):
        backup_module.run_backup(replace(config, runtime_directory=linked), retain_local=True)


def test_retained_backup_does_not_accept_metadata_without_actual_readback(
    retained_backup_case: BackupConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = replace(retained_backup_case, role_name="fixture-reader")
    client = backup_module._cos_client(reader, None)  # type: ignore[arg-type]
    monkeypatch.setattr(client, "get_object", lambda **_: {"Body": FakeStreamBody(b"bad")})
    with pytest.raises(RuntimeError, match="verification failed"):
        backup_module.run_backup(retained_backup_case, retain_local=True, readback_config=reader)
    directory = retained_backup_case.runtime_directory
    assert list(directory.glob("*.pgcustom")) and list(directory.glob("*.manifest.json"))
    assert (directory / "retained-backup.intent.json").exists()
    assert not (directory / "retained-backup.receipt.json").exists()
    assert list(directory.glob("*.failed-*"))


def test_retained_backup_cli_never_rotates_scheduled_receipt_log(
    retained_backup_case: BackupConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "os-agent-backup", "run-retained", "--output-directory",
        str(retained_backup_case.runtime_directory),
    ])
    commands = []

    def from_environment(command: str) -> BackupConfig:
        commands.append(command)
        return replace(retained_backup_case, role_name=(
            "fixture-reader" if command == "fetch" else "fixture"
        ))

    monkeypatch.setattr(backup_module, "_config_from_environment", from_environment)
    monkeypatch.setenv("OS_AGENT_BACKUP_RECEIPT_LOG", "must-not-be-opened")
    monkeypatch.setattr(
        backup_module, "_append_receipt", lambda *_: pytest.fail("must not rotate receipts")
    )
    backup_module.main()
    assert json.loads(capsys.readouterr().out)["local_retention"]["retained"] is True
    assert commands == ["run", "fetch"]


def test_retained_mounted_backup_also_reads_back_and_keeps_local_files(
    retained_backup_case: BackupConfig, tmp_path: Path,
) -> None:
    mounted = tmp_path / "mounted"
    mounted.mkdir(mode=0o700)
    config = replace(retained_backup_case, storage_backend="mounted_filesystem",
                     target_directory=mounted, require_distinct_device=False)
    receipt = backup_module.run_backup(config, retain_local=True)
    for name in ("dump", "manifest"):
        assert Path(receipt["local_retention"][name]["path"]).read_bytes() == Path(
            receipt["readback"][name]["path"]
        ).read_bytes()


def test_default_backup_keeps_scheduled_behavior(
    retained_backup_case: BackupConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = backup_module._cos_client(retained_backup_case, None)  # type: ignore[arg-type]
    monkeypatch.setattr(client, "get_object", lambda **_: pytest.fail("new readback is opt-in"))
    receipt = backup_module.run_backup(retained_backup_case)
    assert receipt["status"] == "verified" and "local_retention" not in receipt
    assert not list(retained_backup_case.runtime_directory.iterdir())


@pytest.mark.parametrize("stage", ["dump", "upload"])
def test_retained_backup_keeps_failure_inputs_without_success_receipt(
    retained_backup_case: BackupConfig, monkeypatch: pytest.MonkeyPatch, stage: str,
) -> None:
    def fail_dump(_config: BackupConfig, path: Path) -> None:
        path.write_bytes(b"partial synthetic dump")
        raise RuntimeError("synthetic dump interrupted")

    def fail_upload(**_kwargs: Any) -> None:
        raise RuntimeError("synthetic upload interrupted")

    if stage == "dump":
        monkeypatch.setattr(backup_module, "_run_pg_dump", fail_dump)
    else:
        client = backup_module._cos_client(retained_backup_case, None)  # type: ignore[arg-type]
        monkeypatch.setattr(client, "put_object", fail_upload)
    with pytest.raises(RuntimeError, match="interrupted"):
        backup_module.run_backup(retained_backup_case, retain_local=True, readback_config=(
            replace(retained_backup_case, role_name="fixture-reader")
        ))
    directory = retained_backup_case.runtime_directory
    assert list(directory.glob("*.pgcustom"))
    assert (directory / "retained-backup.intent.json").exists()
    assert not (directory / "retained-backup.receipt.json").exists()


def test_interrupted_dump_is_private_from_creation(tmp_path: Path) -> None:
    program = tmp_path / "interrupted-dump"
    program.write_text('#!/bin/sh\nprintf "partial synthetic dump" > "$5"\nexit 1\n')
    program.chmod(0o700)
    output = tmp_path / "partial.pgcustom"
    config = BackupConfig(
        database_url="postgresql://os_agent_backup@127.0.0.1:5432/os_agent",
        bucket="", region="", role_name="", object_prefix="fixture",
        runtime_directory=tmp_path, pg_dump_path=program,
    )
    with pytest.raises(subprocess.CalledProcessError):
        backup_module._run_pg_dump(config, output)
    assert output.read_bytes() == b"partial synthetic dump"
    assert output.stat().st_mode & 0o777 == 0o600
