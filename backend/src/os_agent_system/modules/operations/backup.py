from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, cast
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from qcloud_cos import CosConfig, CosS3Client  # type: ignore[import-untyped]
from sqlalchemy import create_engine, text

from os_agent_system.core.config import EXPECTED_PRODUCTION_DATABASE_CLUSTER

METADATA_CREDENTIAL_BASE = (
    "http://metadata.tencentyun.com/latest/meta-data/cam/security-credentials"
)
ROLE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9+=,.@_-]{1,64}$")
BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,58}-[0-9]{5,}$")
REGION_PATTERN = re.compile(r"^ap-[a-z0-9-]+$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
BACKUP_DATABASE_USER = "os_agent_backup"
BACKUP_DATABASE_NAME = "os_agent"
LOCAL_DATABASE_HOSTS = {"127.0.0.1", "::1"}
# 每日备份追加一行回执; 超过该上限后原子重写仅保留最新行(约 500 天)。
_RECEIPT_LOG_LINE_LIMIT = 500


class CosObjectClient(Protocol):
    def put_object(self, **kwargs: Any) -> dict[str, str]: ...

    def head_object(self, **kwargs: Any) -> dict[str, str]: ...

    def get_object(self, **kwargs: Any) -> dict[str, Any]: ...


@dataclass(frozen=True)
class InstanceRoleCredential:
    secret_id: str = field(repr=False)
    secret_key: str = field(repr=False)
    token: str = field(repr=False)
    expiration: str


@dataclass(frozen=True)
class BackupConfig:
    database_url: str
    bucket: str
    region: str
    role_name: str
    object_prefix: str
    runtime_directory: Path
    pg_dump_path: Path
    rpo_hours: int = 24
    rto_hours: int = 4
    storage_backend: str = "cos_instance_role"
    target_directory: Path | None = None
    require_distinct_device: bool = True
    cos_secret_id_file: Path | None = None
    cos_secret_key_file: Path | None = None

    def validate(self) -> None:
        parsed = urlsplit(self.database_url)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise ValueError("backup database URL must use postgres or postgresql")
        if parsed.password is not None:
            raise ValueError("backup database URL must not contain a password")
        if parsed.username != BACKUP_DATABASE_USER:
            raise ValueError(
                f"backup database URL must use {BACKUP_DATABASE_USER}"
            )
        if (
            parsed.hostname not in LOCAL_DATABASE_HOSTS
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "backup database URL must target 127.0.0.1 or ::1 "
                "without query or fragment"
            )
        if parsed.path.strip("/") != BACKUP_DATABASE_NAME:
            raise ValueError(
                f"backup database URL must target {BACKUP_DATABASE_NAME}"
            )
        prefix = PurePosixPath(self.object_prefix)
        if prefix.is_absolute() or ".." in prefix.parts or not prefix.parts:
            raise ValueError("invalid COS object prefix")
        if not self.runtime_directory.is_dir():
            raise ValueError("backup runtime directory does not exist")
        if not self.pg_dump_path.is_file():
            raise ValueError("pg_dump executable does not exist")
        if not os.access(self.pg_dump_path, os.X_OK):
            raise ValueError("pg_dump path is not executable")
        if self.rpo_hours < 1 or self.rto_hours < 1:
            raise ValueError("RPO and RTO hours must be positive")
        if self.storage_backend == "mounted_filesystem":
            if self.target_directory is None or not self.target_directory.is_dir():
                raise ValueError("mounted backup target directory does not exist")
            if not os.access(self.target_directory, os.W_OK):
                raise ValueError("mounted backup target directory is not writable")
            if (
                self.require_distinct_device
                and self.target_directory.stat().st_dev
                == self.runtime_directory.stat().st_dev
            ):
                raise ValueError("mounted backup target is not on a distinct device")
        elif self.storage_backend in {"cos_instance_role", "cos_credential_file"}:
            if not BUCKET_PATTERN.fullmatch(self.bucket):
                raise ValueError("invalid COS bucket name")
            if not REGION_PATTERN.fullmatch(self.region):
                raise ValueError("invalid COS region")
            if (
                self.storage_backend == "cos_instance_role"
                and not ROLE_NAME_PATTERN.fullmatch(self.role_name)
            ):
                raise ValueError("invalid instance role name")
            if self.storage_backend == "cos_credential_file" and (
                self.cos_secret_id_file is None
                or self.cos_secret_key_file is None
            ):
                raise ValueError("COS credential files do not exist")
            if self.storage_backend == "cos_credential_file":
                assert self.cos_secret_id_file is not None
                assert self.cos_secret_key_file is not None
                _validate_credential_file(self.cos_secret_id_file)
                _validate_credential_file(self.cos_secret_key_file)
        else:
            raise ValueError("unsupported backup storage backend")


def parse_instance_role_credential(payload: bytes) -> InstanceRoleCredential:
    try:
        raw = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid metadata credential response") from error
    if not isinstance(raw, dict) or raw.get("Code") != "Success":
        raise ValueError("metadata credential request failed")
    secret_id = raw.get("TmpSecretId")
    secret_key = raw.get("TmpSecretKey")
    token = raw.get("Token")
    expiration = raw.get("Expiration")
    if not all(
        isinstance(value, str) and value
        for value in (secret_id, secret_key, token, expiration)
    ):
        raise ValueError("metadata credential response is incomplete")
    assert isinstance(secret_id, str)
    assert isinstance(secret_key, str)
    assert isinstance(token, str)
    assert isinstance(expiration, str)
    return InstanceRoleCredential(
        secret_id=secret_id,
        secret_key=secret_key,
        token=token,
        expiration=expiration,
    )


def fetch_instance_role_credential(
    role_name: str,
    *,
    timeout_seconds: float = 3,
) -> InstanceRoleCredential:
    if not ROLE_NAME_PATTERN.fullmatch(role_name):
        raise ValueError("invalid instance role name")
    url = f"{METADATA_CREDENTIAL_BASE}/{quote(role_name, safe='')}"
    request = Request(url, headers={"Accept": "application/json"})
    opener = build_opener(ProxyHandler({}))
    with opener.open(request, timeout=timeout_seconds) as response:
        payload = response.read(8193)
    if len(payload) > 8192:
        raise ValueError("metadata credential response is too large")
    return parse_instance_role_credential(payload)


def build_backup_manifest(
    *,
    backup_id: str,
    created_at: datetime,
    dump_key: str,
    dump_sha256: str,
    dump_size_bytes: int,
    database_name: str,
    alembic_revision: str,
    database_identity: dict[str, Any],
    rpo_hours: int = 24,
    rto_hours: int = 4,
    server_side_encryption: str = "AES256",
) -> dict[str, Any]:
    if not SHA256_PATTERN.fullmatch(dump_sha256):
        raise ValueError("invalid dump SHA-256")
    return {
        "schema_version": 1,
        "backup_id": backup_id,
        "created_at": created_at.astimezone(UTC).isoformat(),
        "format": "postgresql-custom",
        "database_name": database_name,
        "alembic_revision": alembic_revision,
        "source_database_identity": database_identity,
        "dump": {
            "object_key": dump_key,
            "sha256": dump_sha256,
            "size_bytes": dump_size_bytes,
            "server_side_encryption": server_side_encryption,
        },
        "restore_target": {
            "rpo_hours": rpo_hours,
            "rto_hours": rto_hours,
            "verification": [
                "sha256",
                "pg_restore_exit_zero",
                "alembic_revision",
                "application_readiness",
            ],
        },
    }


def _headers_lower(headers: dict[str, str]) -> dict[str, str]:
    return {key.lower(): str(value) for key, value in headers.items()}


def upload_encrypted_object(
    client: CosObjectClient,
    *,
    bucket: str,
    key: str,
    local_path: Path,
    sha256: str,
) -> dict[str, Any]:
    if not SHA256_PATTERN.fullmatch(sha256):
        raise ValueError("invalid object SHA-256")
    size_bytes = local_path.stat().st_size
    with local_path.open("rb") as body:
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            EnableMD5=True,
            ServerSideEncryption="AES256",
            Metadata={"x-cos-meta-sha256": sha256},
        )
    head = _headers_lower(client.head_object(Bucket=bucket, Key=key))
    if int(head.get("content-length", "-1")) != size_bytes:
        raise RuntimeError("COS object size verification failed")
    if head.get("x-cos-server-side-encryption") != "AES256":
        raise RuntimeError("COS object encryption verification failed")
    if head.get("x-cos-meta-sha256") != sha256:
        raise RuntimeError("COS object SHA-256 metadata verification failed")
    return {
        "bucket": bucket,
        "key": key,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "server_side_encryption": "AES256",
        "verified": True,
    }


def download_verified_object(
    client: CosObjectClient,
    *,
    bucket: str,
    key: str,
    output_path: Path,
    expected_sha256: str,
    expected_size_bytes: int | None = None,
) -> dict[str, Any]:
    if not SHA256_PATTERN.fullmatch(expected_sha256):
        raise ValueError("invalid expected object SHA-256")
    head = _headers_lower(client.head_object(Bucket=bucket, Key=key))
    remote_size = int(head.get("content-length", "-1"))
    if remote_size < 1:
        raise RuntimeError("COS object size evidence is invalid")
    if expected_size_bytes is not None and remote_size != expected_size_bytes:
        raise RuntimeError("COS object size does not match manifest")
    if head.get("x-cos-server-side-encryption") != "AES256":
        raise RuntimeError("COS object encryption verification failed")
    if head.get("x-cos-meta-sha256") != expected_sha256:
        raise RuntimeError("COS object SHA-256 metadata verification failed")

    response = client.get_object(Bucket=bucket, Key=key)
    body = response.get("Body")
    if body is None or not hasattr(body, "get_stream"):
        raise RuntimeError("COS object response has no readable body")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(output_path, flags, 0o600)
    digest = hashlib.sha256()
    downloaded = 0
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            for chunk in body.get_stream(chunk_size=1024 * 1024):
                handle.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        if downloaded != remote_size:
            raise RuntimeError("COS object download size verification failed")
        if digest.hexdigest() != expected_sha256:
            raise RuntimeError("COS object download SHA-256 verification failed")
    except Exception:
        failed_path = output_path.with_name(
            f"{output_path.name}.failed-{secrets.token_hex(8)}"
        )
        try:
            output_path.rename(failed_path)
        except OSError as quarantine_error:
            raise RuntimeError(
                "failed COS download could not be quarantined"
            ) from quarantine_error
        raise
    return {
        "bucket": bucket,
        "key": key,
        "output": str(output_path.resolve()),
        "size_bytes": downloaded,
        "sha256": expected_sha256,
        "server_side_encryption": "AES256",
        "verified": True,
    }


def copy_verified_file(
    *,
    source_path: Path,
    output_path: Path,
    expected_sha256: str,
    expected_size_bytes: int | None = None,
) -> dict[str, Any]:
    if not SHA256_PATTERN.fullmatch(expected_sha256):
        raise ValueError("invalid expected file SHA-256")
    source_size = source_path.stat().st_size
    if expected_size_bytes is not None and source_size != expected_size_bytes:
        raise RuntimeError("backup file size does not match manifest")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(output_path, flags, 0o600)
    digest = hashlib.sha256()
    copied = 0
    with source_path.open("rb") as source, os.fdopen(descriptor, "wb") as output:
        os.fchmod(output.fileno(), 0o600)
        while chunk := source.read(1024 * 1024):
            output.write(chunk)
            digest.update(chunk)
            copied += len(chunk)
        output.flush()
        os.fsync(output.fileno())
    if copied != source_size:
        raise RuntimeError("backup file copy size verification failed")
    if digest.hexdigest() != expected_sha256:
        raise RuntimeError("backup file copy SHA-256 verification failed")
    return {
        "path": str(output_path.resolve()),
        "size_bytes": copied,
        "sha256": expected_sha256,
        "verified": True,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_exclusive_json(path: Path, payload: dict[str, Any]) -> None:
    rendered = json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(f"{rendered}\n")
        handle.flush()
        os.fsync(handle.fileno())


def _append_receipt(path: Path, payload: dict[str, Any]) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(f"{rendered}\n")
        handle.flush()
        os.fsync(handle.fileno())

    read_flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        read_flags |= os.O_NOFOLLOW
    try:
        with os.fdopen(os.open(path, read_flags), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return
    if len(lines) <= _RECEIPT_LOG_LINE_LIMIT:
        return
    tail = lines[-_RECEIPT_LOG_LINE_LIMIT:]
    temporary = path.with_name(f"{path.name}.tmp-{secrets.token_hex(8)}")
    write_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        write_flags |= os.O_NOFOLLOW
    try:
        tmp_descriptor = os.open(temporary, write_flags, 0o600)
        with os.fdopen(tmp_descriptor, "w", encoding="utf-8") as tmp_handle:
            os.fchmod(tmp_handle.fileno(), 0o600)
            tmp_handle.write("".join(f"{line}\n" for line in tail))
            tmp_handle.flush()
            os.fsync(tmp_handle.fileno())
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _database_name(database_url: str) -> str:
    return urlsplit(database_url).path.strip("/")


def _current_database_evidence(database_url: str) -> dict[str, Any]:
    sqlalchemy_database_url = re.sub(
        r"^postgres(?:ql)?://",
        "postgresql+psycopg://",
        database_url,
        count=1,
    )
    engine = create_engine(sqlalchemy_database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT
                        current_database(),
                        current_user,
                        session_user,
                        inet_server_addr()::text,
                        current_setting('cluster_name'),
                        version_num
                    FROM alembic_version
                    """
                )
            ).one()
    finally:
        engine.dispose()
    evidence = {
        "current_database": str(row[0]),
        "current_user": str(row[1]),
        "session_user": str(row[2]),
        "inet_server_addr": None if row[3] is None else str(row[3]),
        "cluster_name": str(row[4]),
        "alembic_revision": str(row[5]),
    }
    if evidence["current_database"] != BACKUP_DATABASE_NAME:
        raise ValueError("backup connection reached an unexpected database")
    if (
        evidence["current_user"] != BACKUP_DATABASE_USER
        or evidence["session_user"] != BACKUP_DATABASE_USER
    ):
        raise ValueError("backup connection did not use the backup-only role")
    if evidence["cluster_name"] != EXPECTED_PRODUCTION_DATABASE_CLUSTER:
        raise ValueError("backup connection reached an unexpected database cluster")
    return evidence


def _run_pg_dump(config: BackupConfig, output_path: Path) -> None:
    subprocess.run(
        [
            str(config.pg_dump_path),
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(output_path),
            config.database_url,
        ],
        check=True,
        umask=0o077,
    )
    # Also tighten an adapter-created file; the child umask protects partial dumps.
    output_path.chmod(0o600)


def _cos_client(
    config: BackupConfig,
    credential: InstanceRoleCredential,
) -> CosObjectClient:
    client_config = CosConfig(
        Region=config.region,
        SecretId=credential.secret_id,
        SecretKey=credential.secret_key,
        Token=credential.token,
        Scheme="https",
    )
    return cast(CosObjectClient, CosS3Client(client_config))


def _validate_credential_file(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError("COS credential file is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or metadata.st_mode & 0o077
        or not 1 <= metadata.st_size <= 4096
    ):
        raise ValueError(
            "COS credential file must be an owner-only bounded regular file"
        )
    return metadata


def _read_credential_file(path: Path) -> str:
    metadata = _validate_credential_file(path)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
        opened = os.fstat(handle.fileno())
        if opened.st_dev != metadata.st_dev or opened.st_ino != metadata.st_ino:
            raise ValueError("COS credential file changed during open")
        value = handle.read(4097)
    if len(value) > 4096:
        raise ValueError("COS credential file is too large")
    value = value.strip()
    if not value:
        raise ValueError("COS credential file is empty")
    return value


def _cos_credential(config: BackupConfig) -> InstanceRoleCredential:
    if config.storage_backend == "cos_instance_role":
        return fetch_instance_role_credential(config.role_name)
    if config.storage_backend == "cos_credential_file":
        assert config.cos_secret_id_file is not None
        assert config.cos_secret_key_file is not None
        return InstanceRoleCredential(
            secret_id=_read_credential_file(config.cos_secret_id_file),
            secret_key=_read_credential_file(config.cos_secret_key_file),
            token="",
            expiration="persistent-credential-rotation-required",
        )
    raise ValueError("COS credentials requested for non-COS backend")


def _validate_retained_directory(directory: Path) -> None:
    metadata = directory.lstat()
    if (
        not directory.is_absolute()
        or not stat.S_ISDIR(metadata.st_mode)
        or stat.S_ISLNK(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or metadata.st_mode & 0o077
    ):
        raise ValueError("retained backup requires an owner-only absolute directory")
    if any(directory.iterdir()):
        raise ValueError("retained backup directory must be empty; inspect existing evidence")
    if any(directory.resolve().is_relative_to(root) for root in (
        Path("/run"), Path("/var/run"), Path("/private/var/run"),
    )):
        raise ValueError("retained backup directory must not be a service runtime directory")


def run_backup(
    config: BackupConfig, *, retain_local: bool = False,
    readback_config: BackupConfig | None = None,
) -> dict[str, Any]:
    config.validate()
    readback_client: CosObjectClient | None = None
    if retain_local:
        _validate_retained_directory(config.runtime_directory)
        if config.storage_backend != "mounted_filesystem":
            if readback_config is None:
                raise ValueError("retained COS backup requires a reader configuration")
            readback_config.validate()
            if (
                readback_config.storage_backend not in {"cos_instance_role", "cos_credential_file"}
                or readback_config.bucket != config.bucket
                or readback_config.region != config.region
                or readback_config.object_prefix.rstrip("/") != config.object_prefix.rstrip("/")
            ):
                raise ValueError("retained COS reader must match the backup destination")
            # Resolve the reader before creating backup inputs or uploading. The
            # existing writer policy deliberately cannot GET object contents.
            readback_client = _cos_client(readback_config, _cos_credential(readback_config))
    database_identity = _current_database_evidence(config.database_url)
    created_at = datetime.now(UTC)
    backup_id = f"{created_at:%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"
    object_root = (
        f"{config.object_prefix.rstrip('/')}/{created_at:%Y/%m/%d}/{backup_id}"
    )
    dump_path = config.runtime_directory / f"{backup_id}.pgcustom"
    manifest_path = config.runtime_directory / f"{backup_id}.manifest.json"
    dump_key = f"{object_root}/database.pgcustom"
    manifest_key = f"{object_root}/manifest.json"

    if retain_local:
        # One exclusive intent per manual directory. An interrupted run is kept
        # for inspection, never silently repeated or overwritten.
        _write_exclusive_json(config.runtime_directory / "retained-backup.intent.json", {
            "backup_id": backup_id, "created_at": created_at.isoformat(),
            "status": "started", "dump_key": dump_key, "manifest_key": manifest_key,
        })

    _run_pg_dump(config, dump_path)
    dump_sha256 = _sha256_file(dump_path)
    manifest = build_backup_manifest(
        backup_id=backup_id,
        created_at=created_at,
        dump_key=dump_key,
        dump_sha256=dump_sha256,
        dump_size_bytes=dump_path.stat().st_size,
        database_name=_database_name(config.database_url),
        alembic_revision=str(database_identity["alembic_revision"]),
        database_identity=database_identity,
        rpo_hours=config.rpo_hours,
        rto_hours=config.rto_hours,
        server_side_encryption=(
            "not_verified_by_mount"
            if config.storage_backend == "mounted_filesystem"
            else "AES256"
        ),
    )
    _write_exclusive_json(manifest_path, manifest)
    manifest_sha256 = _sha256_file(manifest_path)

    if config.storage_backend == "mounted_filesystem":
        assert config.target_directory is not None
        mounted_root = config.target_directory.resolve()
        target_root = mounted_root.joinpath(*PurePosixPath(object_root).parts)
        target_root.mkdir(mode=0o700, parents=True, exist_ok=False)
        dump_receipt = copy_verified_file(
            source_path=dump_path,
            output_path=target_root / "database.pgcustom",
            expected_sha256=dump_sha256,
        )
        manifest_receipt = copy_verified_file(
            source_path=manifest_path,
            output_path=target_root / "manifest.json",
            expected_sha256=manifest_sha256,
        )
    else:
        credential = _cos_credential(config)
        client = _cos_client(config, credential)
        dump_receipt = upload_encrypted_object(
            client,
            bucket=config.bucket,
            key=dump_key,
            local_path=dump_path,
            sha256=dump_sha256,
        )
        manifest_receipt = upload_encrypted_object(
            client,
            bucket=config.bucket,
            key=manifest_key,
            local_path=manifest_path,
            sha256=manifest_sha256,
        )
    receipt: dict[str, Any] = {
        "status": "verified",
        "storage_backend": config.storage_backend,
        "backup_id": backup_id,
        "created_at": created_at.isoformat(),
        "database": database_identity,
        "dump": dump_receipt,
        "manifest": manifest_receipt,
    }
    if retain_local:
        readback = {}
        local = {}
        for name, path, key, digest in (
            ("dump", dump_path, dump_key, dump_sha256),
            ("manifest", manifest_path, manifest_key, manifest_sha256),
        ):
            output = config.runtime_directory / f"{backup_id}.readback.{path.suffix[1:]}"
            if config.storage_backend == "mounted_filesystem":
                assert config.target_directory is not None
                readback[name] = copy_verified_file(
                    source_path=config.target_directory.resolve().joinpath(*PurePosixPath(key).parts),
                    output_path=output, expected_sha256=digest,
                    expected_size_bytes=path.stat().st_size,
                )
            else:
                assert readback_client is not None
                readback[name] = download_verified_object(
                    readback_client, bucket=config.bucket, key=key, output_path=output,
                    expected_sha256=digest, expected_size_bytes=path.stat().st_size,
                )
            local[name] = {"path": str(path.resolve()), "sha256": digest,
                           "size_bytes": path.stat().st_size}
        receipt["readback"] = readback
        receipt["local_retention"] = {"retained": True, **local}
        _write_exclusive_json(config.runtime_directory / "retained-backup.receipt.json", receipt)
    else:
        # Preserve the scheduled command's existing cleanup behavior. The manual
        # run-retained entry above never enters this cleanup or receipt rotation.
        for local_file in (dump_path, manifest_path):
            with contextlib.suppress(OSError):
                local_file.unlink()
    return receipt


def fetch_backup_for_restore(
    config: BackupConfig,
    *,
    manifest_key: str,
    manifest_sha256: str,
    output_directory: Path,
) -> dict[str, Any]:
    config.validate()
    if not output_directory.is_dir():
        raise ValueError("restore output directory does not exist")
    if not manifest_key.startswith(f"{config.object_prefix.rstrip('/')}/"):
        raise ValueError("manifest key is outside the configured backup prefix")
    manifest_path = output_directory / "manifest.json"
    client: CosObjectClient | None = None
    if config.storage_backend == "mounted_filesystem":
        assert config.target_directory is not None
        mounted_root = config.target_directory.resolve()
        source_manifest = mounted_root.joinpath(*PurePosixPath(manifest_key).parts).resolve()
        if not source_manifest.is_relative_to(mounted_root):
            raise ValueError("manifest key resolves outside the mounted backup target")
        manifest_receipt = copy_verified_file(
            source_path=source_manifest,
            output_path=manifest_path,
            expected_sha256=manifest_sha256,
        )
    else:
        credential = _cos_credential(config)
        client = _cos_client(config, credential)
        manifest_receipt = download_verified_object(
            client,
            bucket=config.bucket,
            key=manifest_key,
            output_path=manifest_path,
            expected_sha256=manifest_sha256,
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("downloaded manifest is not valid JSON") from error
    dump = manifest.get("dump") if isinstance(manifest, dict) else None
    if not isinstance(dump, dict):
        raise ValueError("downloaded manifest has no dump evidence")
    dump_key = dump.get("object_key")
    dump_sha256 = dump.get("sha256")
    dump_size = dump.get("size_bytes")
    if (
        not isinstance(dump_key, str)
        or not dump_key.startswith(f"{config.object_prefix.rstrip('/')}/")
        or not isinstance(dump_sha256, str)
        or not SHA256_PATTERN.fullmatch(dump_sha256)
        or not isinstance(dump_size, int)
        or dump_size < 1
    ):
        raise ValueError("downloaded manifest dump evidence is invalid")
    dump_path = output_directory / "database.pgcustom"
    if config.storage_backend == "mounted_filesystem":
        assert config.target_directory is not None
        mounted_root = config.target_directory.resolve()
        source_dump = mounted_root.joinpath(*PurePosixPath(dump_key).parts).resolve()
        if not source_dump.is_relative_to(mounted_root):
            raise ValueError("dump key resolves outside the mounted backup target")
        dump_receipt = copy_verified_file(
            source_path=source_dump,
            output_path=dump_path,
            expected_sha256=dump_sha256,
            expected_size_bytes=dump_size,
        )
    else:
        assert client is not None
        dump_receipt = download_verified_object(
            client,
            bucket=config.bucket,
            key=dump_key,
            output_path=dump_path,
            expected_sha256=dump_sha256,
            expected_size_bytes=dump_size,
        )
    return {
        "status": "downloaded_and_verified",
        "backup_id": manifest.get("backup_id"),
        "manifest": manifest_receipt,
        "dump": dump_receipt,
    }


def _required_environment(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"missing required environment variable: {name}")
    return value


def _config_from_environment(command: str) -> BackupConfig:
    if command == "run":
        credential_prefix = "OS_AGENT_BACKUP_COS_WRITER"
    elif command == "fetch":
        credential_prefix = "OS_AGENT_BACKUP_COS_READER"
    else:
        raise ValueError("unsupported backup command")
    storage_backend = os.environ.get(
        "OS_AGENT_BACKUP_STORAGE_BACKEND",
        "cos_credential_file",
    ).strip()
    target_directory_value = os.environ.get(
        "OS_AGENT_BACKUP_TARGET_DIRECTORY",
        "",
    ).strip()
    cos_secret_id_file_value = os.environ.get(
        f"{credential_prefix}_SECRET_ID_FILE",
        "",
    ).strip()
    cos_secret_key_file_value = os.environ.get(
        f"{credential_prefix}_SECRET_KEY_FILE",
        "",
    ).strip()
    return BackupConfig(
        database_url=_required_environment("OS_AGENT_BACKUP_DATABASE_URL"),
        bucket=os.environ.get("OS_AGENT_BACKUP_COS_BUCKET", "").strip(),
        region=os.environ.get("OS_AGENT_BACKUP_COS_REGION", "").strip(),
        role_name=os.environ.get(
            f"{credential_prefix}_ROLE_NAME",
            os.environ.get("OS_AGENT_BACKUP_COS_ROLE_NAME", ""),
        ).strip(),
        object_prefix=os.environ.get(
            "OS_AGENT_BACKUP_COS_PREFIX",
            "os-agent/postgresql",
        ),
        runtime_directory=Path(
            _required_environment("OS_AGENT_BACKUP_RUNTIME_DIRECTORY")
        ),
        pg_dump_path=Path(
            os.environ.get("OS_AGENT_BACKUP_PG_DUMP", "/usr/bin/pg_dump")
        ),
        rpo_hours=int(os.environ.get("OS_AGENT_BACKUP_RPO_HOURS", "24")),
        rto_hours=int(os.environ.get("OS_AGENT_BACKUP_RTO_HOURS", "4")),
        storage_backend=storage_backend,
        target_directory=(
            Path(target_directory_value) if target_directory_value else None
        ),
        require_distinct_device=(
            os.environ.get(
                "OS_AGENT_BACKUP_REQUIRE_DISTINCT_DEVICE",
                "true",
            ).lower()
            == "true"
        ),
        cos_secret_id_file=(
            Path(cos_secret_id_file_value) if cos_secret_id_file_value else None
        ),
        cos_secret_key_file=(
            Path(cos_secret_key_file_value) if cos_secret_key_file_value else None
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-backup",
        description="Create, encrypt, upload, and verify a PostgreSQL custom backup.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "run",
        help="Run one backup; scheduling is owned by systemd.",
    )
    retained = subparsers.add_parser(
        "run-retained",
        help="Manual backup with verified readback; preserve local files and per-run receipts",
    )
    retained.add_argument("--output-directory", required=True, type=Path)
    fetch = subparsers.add_parser(
        "fetch",
        help="Download one exact receipt-bound backup for an isolated restore drill",
    )
    fetch.add_argument("--manifest-key", required=True)
    fetch.add_argument("--manifest-sha256", required=True)
    fetch.add_argument("--output-directory", required=True, type=Path)
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    try:
        config = _config_from_environment(
            "run" if arguments.command == "run-retained" else arguments.command
        )
        if arguments.command == "run":
            receipt = run_backup(config)
        elif arguments.command == "run-retained":
            reader_config = (
                replace(_config_from_environment("fetch"),
                        runtime_directory=arguments.output_directory)
                if config.storage_backend != "mounted_filesystem" else None
            )
            receipt = run_backup(
                replace(config, runtime_directory=arguments.output_directory), retain_local=True,
                readback_config=reader_config,
            )
        elif arguments.command == "fetch":
            receipt = fetch_backup_for_restore(
                config,
                manifest_key=arguments.manifest_key,
                manifest_sha256=arguments.manifest_sha256,
                output_directory=arguments.output_directory,
            )
        else:
            raise AssertionError(f"Unexpected command: {arguments.command}")
    except Exception as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(error).__name__,
                }
            )
        )
        sys.exit(2)
    receipt_log = os.environ.get("OS_AGENT_BACKUP_RECEIPT_LOG", "").strip()
    if receipt_log and arguments.command != "run-retained":
        _append_receipt(Path(receipt_log), receipt)
    print(json.dumps(receipt, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
