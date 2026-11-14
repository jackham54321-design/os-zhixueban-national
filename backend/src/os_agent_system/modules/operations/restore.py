from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from os_agent_system.core.config import EXPECTED_PRODUCTION_DATABASE_CLUSTER
from os_agent_system.core.database import Base
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.models import User
from os_agent_system.modules.identity.deletion import (
    BLOCKING_USER_COLUMNS,
    CASCADE_USER_COLUMNS,
    CONTENT_ERASURE_USER_COLUMNS,
    SET_NULL_USER_COLUMNS,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.operations.backup import SHA256_PATTERN
from os_agent_system.modules.pilot.models import subject_tombstone_sha256

RESTORE_DATABASE_PREFIX = "os_agent_restore_"
RESTORE_DATABASE_USER = "os_agent_restore"
LOCAL_RESTORE_HOSTS = {"127.0.0.1", "::1"}
RESTORE_DATABASE_NAME_PATTERN = re.compile(r"^os_agent_restore_[a-z0-9_]+$")
IDENTIFIER_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
PRODUCTION_INSTANCE_ID = "lhins-fkzfrlxk"


@dataclass(frozen=True)
class RestoreConfig:
    target_database_url: str
    manifest_path: Path
    dump_path: Path
    pg_restore_path: Path

    @property
    def target_database_name(self) -> str:
        return urlsplit(self.target_database_url).path.strip("/")

    def validate_url(self) -> None:
        parsed = urlsplit(self.target_database_url)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise ValueError("restore database URL must use postgres or postgresql")
        if parsed.password is not None:
            raise ValueError("restore database URL must not contain a password")
        if parsed.username != RESTORE_DATABASE_USER:
            raise ValueError(
                f"restore database URL must use {RESTORE_DATABASE_USER}"
            )
        if parsed.fragment:
            raise ValueError("restore database URL must not contain a fragment")
        query = parse_qs(parsed.query, keep_blank_values=True)
        if parsed.hostname is None:
            if set(query) != {"host"} or len(query["host"]) != 1:
                raise ValueError(
                    "Unix-socket restore URL requires one explicit host path"
                )
            socket_host = query["host"][0]
            if not Path(socket_host).is_absolute() or "\x00" in socket_host:
                raise ValueError("restore Unix socket host must be an absolute path")
        elif parsed.hostname not in LOCAL_RESTORE_HOSTS or query:
            raise ValueError(
                "restore database URL must target a local Unix socket, "
                "127.0.0.1, or ::1"
            )
        if not RESTORE_DATABASE_NAME_PATTERN.fullmatch(
            self.target_database_name
        ):
            raise ValueError(
                f"restore requires an isolated target named {RESTORE_DATABASE_PREFIX}*"
            )

    def validate(self) -> None:
        self.validate_url()
        if not self.manifest_path.is_file():
            raise ValueError("restore manifest does not exist")
        if not self.dump_path.is_file():
            raise ValueError("restore dump does not exist")
        if not self.pg_restore_path.is_file():
            raise ValueError("pg_restore executable does not exist")
        if not os.access(self.pg_restore_path, os.X_OK):
            raise ValueError("pg_restore path is not executable")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_and_verify_restore_inputs(
    manifest_path: Path,
    dump_path: Path,
) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("restore manifest is not valid JSON") from error
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ValueError("unsupported restore manifest schema")
    if manifest.get("format") != "postgresql-custom":
        raise ValueError("unsupported restore dump format")
    dump = manifest.get("dump")
    if not isinstance(dump, dict):
        raise ValueError("restore manifest has no dump evidence")
    expected_size = dump.get("size_bytes")
    expected_sha256 = dump.get("sha256")
    if not isinstance(expected_size, int) or expected_size < 1:
        raise ValueError("restore manifest dump size is invalid")
    if (
        not isinstance(expected_sha256, str)
        or not SHA256_PATTERN.fullmatch(expected_sha256)
    ):
        raise ValueError("restore manifest dump SHA-256 is invalid")
    if dump_path.stat().st_size != expected_size:
        raise ValueError("restore dump size does not match manifest")
    if _sha256_file(dump_path) != expected_sha256:
        raise ValueError("restore dump SHA-256 does not match manifest")
    return manifest


def recovery_point_evidence(
    manifest: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    checked_at = (now or datetime.now(UTC)).astimezone(UTC)
    raw_created_at = manifest.get("created_at")
    if not isinstance(raw_created_at, str):
        raise ValueError("backup creation time is missing")
    try:
        created_at = datetime.fromisoformat(
            raw_created_at.replace("Z", "+00:00")
        )
    except ValueError as error:
        raise ValueError("backup creation time is invalid") from error
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("backup creation time must include a timezone")
    created_at = created_at.astimezone(UTC)
    if created_at > checked_at + timedelta(minutes=5):
        raise ValueError("backup creation time is in the future")
    restore_target = manifest.get("restore_target")
    if not isinstance(restore_target, dict):
        raise ValueError("restore target evidence is missing")
    rpo_hours = restore_target.get("rpo_hours")
    if not isinstance(rpo_hours, int) or rpo_hours < 1:
        raise ValueError("restore RPO target is invalid")
    age_seconds = max(0.0, (checked_at - created_at).total_seconds())
    if age_seconds > rpo_hours * 3600:
        raise ValueError("backup recovery point exceeds the declared RPO")
    return {
        "backup_created_at": created_at.isoformat(),
        "checked_at": checked_at.isoformat(),
        "recovery_point_age_seconds": round(age_seconds, 3),
        "rpo_hours": rpo_hours,
        "within_rpo": True,
    }


def load_privacy_ledger(
    ledger_path: Path,
    expected_sha256: str,
) -> dict[str, Any]:
    if not SHA256_PATTERN.fullmatch(expected_sha256):
        raise ValueError("privacy ledger SHA-256 is invalid")
    try:
        metadata = ledger_path.lstat()
    except OSError as error:
        raise ValueError("privacy ledger is unreadable") from error
    if (
        not stat.S_ISREG(metadata.st_mode)
        or stat.S_ISLNK(metadata.st_mode)
        or metadata.st_size < 1
        or metadata.st_size > 5 * 1024 * 1024
    ):
        raise ValueError("privacy ledger is not a bounded regular file")
    raw = ledger_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("privacy ledger SHA-256 does not match")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("privacy ledger is not valid JSON") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != 2:
        raise ValueError("privacy ledger schema is unsupported")
    if payload.get("source") != "independent_privacy_tombstone_export":
        raise ValueError("privacy ledger source is untrusted")
    export_id = payload.get("export_id")
    if not isinstance(export_id, str) or not IDENTIFIER_PATTERN.fullmatch(
        export_id
    ):
        raise ValueError("privacy ledger export identifier is invalid")
    generated_at = payload.get("generated_at")
    if not isinstance(generated_at, str):
        raise ValueError("privacy ledger generation time is invalid")
    try:
        parsed_generated_at = datetime.fromisoformat(
            generated_at.replace("Z", "+00:00")
        )
    except ValueError as error:
        raise ValueError("privacy ledger generation time is invalid") from error
    if (
        parsed_generated_at.tzinfo is None
        or parsed_generated_at.utcoffset() is None
    ):
        raise ValueError("privacy ledger generation time requires a timezone")
    database_identity = payload.get("source_database_identity")
    if (
        not isinstance(database_identity, dict)
        or database_identity.get("current_database") != "os_agent"
        or database_identity.get("current_user") != "os_agent_privacy"
        or database_identity.get("session_user") != "os_agent_privacy"
        or database_identity.get("inet_server_port") != 5432
        or database_identity.get("cluster_name")
        != EXPECTED_PRODUCTION_DATABASE_CLUSTER
    ):
        raise ValueError("privacy ledger database identity is invalid")
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise ValueError("privacy ledger entries are invalid")
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not IDENTIFIER_PATTERN.fullmatch(
                str(entry.get("request_id", ""))
            )
            or not SHA256_PATTERN.fullmatch(
                str(entry.get("subject_sha256", ""))
            )
        ):
            raise ValueError("privacy ledger entry is invalid")
    return payload


def privacy_ledger_freshness_evidence(
    ledger: dict[str, Any],
    *,
    failure_observed_at: datetime,
    max_lag_minutes: int = 10,
) -> dict[str, Any]:
    if (
        failure_observed_at.tzinfo is None
        or failure_observed_at.utcoffset() is None
    ):
        raise ValueError("failure observation time requires a timezone")
    if not 1 <= max_lag_minutes <= 60:
        raise ValueError("privacy ledger lag limit is invalid")
    generated_at = datetime.fromisoformat(
        str(ledger["generated_at"]).replace("Z", "+00:00")
    ).astimezone(UTC)
    observed_at = failure_observed_at.astimezone(UTC)
    if generated_at > observed_at:
        raise ValueError("privacy ledger was generated after the failure boundary")
    lag_seconds = (observed_at - generated_at).total_seconds()
    if lag_seconds > max_lag_minutes * 60:
        raise ValueError("privacy ledger is stale for disaster recovery")
    return {
        "status": "verified",
        "export_id": ledger["export_id"],
        "generated_at": generated_at.isoformat(),
        "failure_observed_at": observed_at.isoformat(),
        "lag_seconds": round(lag_seconds, 3),
        "max_lag_minutes": max_lag_minutes,
    }


def verify_incident_boundary_receipt(
    receipt_path: Path,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    try:
        metadata = receipt_path.lstat()
    except OSError as error:
        raise ValueError("incident boundary receipt is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & 0o077
        or not 1 <= metadata.st_size <= 1024 * 1024
    ):
        raise ValueError(
            "incident boundary receipt must be an owner-only regular file"
        )
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(receipt_path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (
                opened.st_dev != metadata.st_dev
                or opened.st_ino != metadata.st_ino
            ):
                raise ValueError("incident boundary receipt changed during open")
            raw = handle.read(1024 * 1024 + 1)
    except OSError as error:
        raise ValueError("incident boundary receipt is unreadable") from error
    if len(raw) > 1024 * 1024:
        raise ValueError("incident boundary receipt is too large")
    try:
        receipt = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("incident boundary receipt is invalid") from error
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema_version") != 1
        or receipt.get("source") != "os-agent-incident-boundary"
        or receipt.get("status") != "confirmed"
    ):
        raise ValueError("incident boundary receipt schema is unsupported")
    if receipt.get("instance_id") != PRODUCTION_INSTANCE_ID:
        raise ValueError("incident boundary receipt target is invalid")
    if not IDENTIFIER_PATTERN.fullmatch(str(receipt.get("incident_id", ""))):
        raise ValueError("incident boundary receipt identifier is invalid")
    confirmed_by = receipt.get("confirmed_by")
    if not isinstance(confirmed_by, str) or not confirmed_by.strip():
        raise ValueError("incident boundary receipt confirmer is missing")
    try:
        observed_at = datetime.fromisoformat(
            str(receipt.get("failure_observed_at", "")).replace("Z", "+00:00")
        )
        confirmed_at = datetime.fromisoformat(
            str(receipt.get("confirmed_at", "")).replace("Z", "+00:00")
        )
    except ValueError as error:
        raise ValueError("incident boundary receipt time is invalid") from error
    if (
        observed_at.tzinfo is None
        or observed_at.utcoffset() is None
        or confirmed_at.tzinfo is None
        or confirmed_at.utcoffset() is None
    ):
        raise ValueError("incident boundary receipt time requires a timezone")
    observed_at = observed_at.astimezone(UTC)
    confirmed_at = confirmed_at.astimezone(UTC)
    checked_at = (now or datetime.now(UTC)).astimezone(UTC)
    if confirmed_at < observed_at:
        raise ValueError("incident confirmation precedes the failure boundary")
    if confirmed_at > observed_at + timedelta(hours=24):
        raise ValueError("incident boundary receipt was confirmed too late")
    if confirmed_at > checked_at + timedelta(minutes=5):
        raise ValueError("incident boundary receipt is dated in the future")
    return {
        "status": "verified",
        "incident_id": receipt["incident_id"],
        "instance_id": receipt["instance_id"],
        "failure_observed_at": observed_at.isoformat(),
        "confirmed_at": confirmed_at.isoformat(),
        "confirmed_by": confirmed_by.strip(),
        "receipt_sha256": hashlib.sha256(raw).hexdigest(),
    }


def verify_privacy_fetch_receipt(
    receipt_path: Path,
    *,
    ledger: dict[str, Any],
    ledger_sha256: str,
) -> dict[str, Any]:
    try:
        metadata = receipt_path.lstat()
    except OSError as error:
        raise ValueError("privacy fetch receipt is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & 0o077
        or not 1 <= metadata.st_size <= 1024 * 1024
    ):
        raise ValueError("privacy fetch receipt is not an owner-only file")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("privacy fetch receipt is invalid") from error
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema_version") != 2
        or receipt.get("status") != "verified"
        or receipt.get("source") != "independent_privacy_tombstone_fetch"
        or receipt.get("storage_backend") != "standard_cos"
        or receipt.get("export_id") != ledger.get("export_id")
    ):
        raise ValueError("privacy fetch receipt source binding is invalid")
    object_evidence = receipt.get("object")
    if (
        not isinstance(object_evidence, dict)
        or object_evidence.get("sha256") != ledger_sha256
        or object_evidence.get("verified") is not True
        or not str(object_evidence.get("key", "")).startswith(
            "os-agent/privacy-ledgers/"
        )
    ):
        raise ValueError("privacy fetch receipt object binding is invalid")
    return {
        "status": "verified",
        "receipt_sha256": _sha256_file(receipt_path),
        "object_key": object_evidence["key"],
        "export_id": receipt["export_id"],
    }


def _restored_row_count(
    session: Session,
    table_name: str,
    column_name: str,
    user_id: str,
) -> int:
    table = Base.metadata.tables[table_name]
    return int(
        session.execute(
            select(func.count())
            .select_from(table)
            .where(table.c[column_name] == user_id)
        ).scalar_one()
    )


def _restored_subject_candidates(
    session: Session,
    bindings: tuple[tuple[str, str], ...],
) -> set[str]:
    candidates = {
        str(value)
        for value in session.scalars(select(User.id))
        if value is not None
    }
    for table_name, column_name in bindings:
        table = Base.metadata.tables[table_name]
        candidates.update(
            str(value)
            for value in session.scalars(
                select(table.c[column_name])
                .where(table.c[column_name].is_not(None))
                .distinct()
            )
            if value is not None
        )
    return candidates


def reconcile_restored_privacy(
    session: Session,
    ledger: dict[str, Any],
) -> dict[str, Any]:
    revoked_result = session.execute(
        update(AccessToken)
        .where(AccessToken.status != "revoked")
        .values(status="revoked", revoked_at=datetime.now(UTC))
    )
    if not isinstance(revoked_result, CursorResult):
        raise RuntimeError("token revocation did not return a row count")
    revoked = revoked_result.rowcount
    active_tokens = int(
        session.execute(
            select(func.count())
            .select_from(AccessToken)
            .where(AccessToken.status != "revoked")
        ).scalar_one()
    )
    bindings = (
        *CASCADE_USER_COLUMNS,
        *SET_NULL_USER_COLUMNS,
        *CONTENT_ERASURE_USER_COLUMNS,
        ("data_deletion_requests", "user_id"),
        ("rate_limit_windows", "subject_id"),
        *BLOCKING_USER_COLUMNS,
    )
    unresolved: list[dict[str, Any]] = []
    entries = ledger.get("entries")
    if not isinstance(entries, list):
        raise ValueError("privacy ledger entries are invalid")
    candidates = _restored_subject_candidates(session, bindings)
    candidates_by_digest: dict[str, list[str]] = {}
    for candidate in candidates:
        if IDENTIFIER_PATTERN.fullmatch(candidate):
            digest = subject_tombstone_sha256(candidate)
            candidates_by_digest.setdefault(digest, []).append(candidate)
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("privacy ledger entry is invalid")
        subject_digest = str(entry.get("subject_sha256", ""))
        if not SHA256_PATTERN.fullmatch(subject_digest):
            raise ValueError("privacy ledger subject digest is invalid")
        remaining: dict[str, int] = {"users": 0}
        for user_id in candidates_by_digest.get(subject_digest, []):
            remaining["users"] += int(session.get(User, user_id) is not None)
            for table_name, column_name in bindings:
                count = _restored_row_count(
                    session,
                    table_name,
                    column_name,
                    user_id,
                )
                key = (
                    table_name
                    if table_name not in remaining
                    else f"{table_name}.{column_name}"
                )
                remaining[key] = remaining.get(key, 0) + count
        nonzero = {key: value for key, value in remaining.items() if value}
        if nonzero:
            unresolved.append(
                {
                    "request_id": str(entry.get("request_id", "")),
                    "subject_sha256": subject_digest,
                    "remaining_rows": nonzero,
                }
            )
    session.flush()
    return {
        "all_restored_tokens_revoked": active_tokens == 0,
        "revoked_token_count": int(revoked or 0),
        "tombstone_count": len(entries),
        "privacy_reconciliation": "blocked" if unresolved else "passed",
        "unresolved_tombstones": unresolved,
        "destructive_action_performed": False,
    }


def verify_replacement_pepper_file(path: Path) -> dict[str, Any]:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError("replacement auth pepper is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & 0o077
        or not 32 <= metadata.st_size <= 4096
    ):
        raise ValueError(
            "replacement auth pepper must be an owner-only regular file"
        )
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if opened.st_dev != metadata.st_dev or opened.st_ino != metadata.st_ino:
            raise ValueError("replacement auth pepper changed during open")
        value = handle.read(4097)
    try:
        decoded = value.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise ValueError("replacement auth pepper is not UTF-8") from error
    if len(value) > 4096 or len(decoded) < 32:
        raise ValueError("replacement auth pepper is invalid")
    return {
        "status": "verified",
        "sha256": hashlib.sha256(decoded.encode("utf-8")).hexdigest(),
        "secret_disclosed": False,
    }


def _database_identity_evidence(connection: Any) -> dict[str, Any]:
    row = connection.execute(
        text(
            """
            SELECT
                current_database(),
                current_user,
                session_user,
                inet_server_addr()::text,
                inet_server_port(),
                current_setting('cluster_name')
            """
        )
    ).one()
    return {
        "current_database": str(row[0]),
        "current_user": str(row[1]),
        "session_user": str(row[2]),
        "inet_server_addr": None if row[3] is None else str(row[3]),
        "inet_server_port": None if row[4] is None else int(row[4]),
        "cluster_name": str(row[5]),
    }


def _verify_database_identity(
    evidence: dict[str, Any],
    *,
    expected_database: str,
) -> None:
    if evidence["current_database"] != expected_database:
        raise ValueError("restore connection reached an unexpected database")
    if (
        evidence["current_user"] != RESTORE_DATABASE_USER
        or evidence["session_user"] != RESTORE_DATABASE_USER
    ):
        raise ValueError("restore connection did not use the isolated restore role")
    if evidence["cluster_name"] != EXPECTED_PRODUCTION_DATABASE_CLUSTER:
        raise ValueError("restore connection reached an unexpected database cluster")


def _sqlalchemy_database_url(database_url: str) -> str:
    return re.sub(
        r"^postgres(?:ql)?://",
        "postgresql+psycopg://",
        database_url,
        count=1,
    )


def _assert_empty_target_database(config: RestoreConfig) -> dict[str, Any]:
    engine = create_engine(
        _sqlalchemy_database_url(config.target_database_url),
        pool_pre_ping=True,
    )
    try:
        with engine.connect() as connection:
            identity = _database_identity_evidence(connection)
            _verify_database_identity(
                identity,
                expected_database=config.target_database_name,
            )
            has_user_objects = connection.execute(
                text(
                    """
                    SELECT
                        EXISTS (
                            SELECT 1 FROM pg_namespace
                            WHERE nspname !~ '^pg_'
                              AND nspname NOT IN ('public', 'information_schema')
                        ) OR EXISTS (
                            SELECT 1 FROM pg_depend d
                            JOIN pg_namespace n ON n.oid = d.refobjid
                            WHERE d.refclassid = 'pg_namespace'::regclass
                              AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
                        ) OR EXISTS (SELECT 1 FROM pg_extension WHERE extname <> 'plpgsql')
                          OR EXISTS (SELECT 1 FROM pg_largeobject_metadata)
                          OR EXISTS (SELECT 1 FROM pg_foreign_server)
                          OR EXISTS (SELECT 1 FROM pg_foreign_data_wrapper)
                          OR EXISTS (SELECT 1 FROM pg_event_trigger)
                          OR EXISTS (SELECT 1 FROM pg_publication)
                          OR EXISTS (
                            SELECT oid FROM pg_subscription
                            WHERE subdbid = (
                                SELECT oid FROM pg_database WHERE datname = current_database()
                            )
                          )
                          OR EXISTS (SELECT 1 FROM pg_default_acl)
                          OR EXISTS (
                            SELECT 1 FROM pg_language
                            WHERE lanname NOT IN ('internal', 'c', 'sql', 'plpgsql')
                          )
                    """
                )
            ).scalar_one()
    finally:
        engine.dispose()
    if has_user_objects:
        raise ValueError("isolated restore target is not empty")
    return identity


def _collect_database_evidence(config: RestoreConfig) -> dict[str, Any]:
    engine = create_engine(
        _sqlalchemy_database_url(config.target_database_url),
        pool_pre_ping=True,
    )
    try:
        with engine.connect() as connection:
            identity = _database_identity_evidence(connection)
            _verify_database_identity(
                identity,
                expected_database=config.target_database_name,
            )
            revision = str(
                connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
            )
            table_count = int(
                connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                          AND table_type = 'BASE TABLE'
                        """
                    )
                ).scalar_one()
            )
            row_counts: dict[str, int] = {}
            for table_name in (
                "content_versions",
                "knowledge_points",
                "questions",
                "users",
                "learning_sessions",
                "pilot_consent_events",
                "audit_events",
            ):
                exists = connection.execute(
                    text("SELECT to_regclass(:table_name) IS NOT NULL"),
                    {"table_name": f"public.{table_name}"},
                ).scalar_one()
                if exists:
                    row_counts[table_name] = int(
                        connection.execute(
                            text(f'SELECT count(*) FROM "{table_name}"')
                        ).scalar_one()
                    )
    finally:
        engine.dispose()
    return {
        "database_connection": "verified",
        **identity,
        "alembic_revision": revision,
        "table_count": table_count,
        "row_counts": row_counts,
    }


def run_restore_check(config: RestoreConfig) -> dict[str, Any]:
    config.validate()
    manifest = load_and_verify_restore_inputs(
        config.manifest_path,
        config.dump_path,
    )
    rpo_evidence = recovery_point_evidence(manifest)
    pre_restore_identity = _assert_empty_target_database(config)
    started_at = datetime.now(UTC)
    started = monotonic()
    subprocess.run(
        [
            str(config.pg_restore_path),
            "--exit-on-error",
            "--no-owner",
            "--no-acl",
            "--dbname",
            config.target_database_url,
            str(config.dump_path),
        ],
        check=True,
    )
    database_evidence = _collect_database_evidence(config)
    elapsed_seconds = monotonic() - started
    expected_revision = str(manifest.get("alembic_revision", ""))
    if database_evidence["alembic_revision"] != expected_revision:
        raise RuntimeError("restored Alembic revision does not match manifest")
    restore_target = manifest.get("restore_target")
    if not isinstance(restore_target, dict):
        raise ValueError("restore target evidence is missing")
    rto_hours = int(restore_target.get("rto_hours", 0))
    if rto_hours < 1:
        raise ValueError("restore RTO target is invalid")
    if elapsed_seconds > rto_hours * 3600:
        raise RuntimeError("database restore component exceeded the RTO ceiling")
    return {
        "status": "isolated_database_restored",
        "backup_id": manifest["backup_id"],
        "target_database": config.target_database_name,
        "started_at": started_at.isoformat(),
        "database_component_elapsed_seconds": round(elapsed_seconds, 3),
        "rto_hours": rto_hours,
        "database_restore_within_component_ceiling": True,
        "end_to_end_rto_verified": False,
        "recovery_point": rpo_evidence,
        "pre_restore_database_identity": pre_restore_identity,
        "database": database_evidence,
        "application_readiness": "pending_separate_isolated_api_check",
        "restored_token_revocation": "pending_privacy_finalize",
        "privacy_tombstone_reconciliation": "pending_privacy_finalize",
        "replacement_auth_pepper": "pending_privacy_finalize",
        "release_gate_eligible": False,
        "cleanup": "manual_review_required",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-restore-check",
        description=(
            "Restore a verified dump into an existing empty os_agent_restore_* "
            "database. The command never creates or drops databases."
        ),
    )
    parser.add_argument("--target-database-url", required=True)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--dump", required=True, type=Path)
    parser.add_argument("--pg-restore", type=Path, default=Path("/usr/bin/pg_restore"))
    parser.add_argument("--receipt-output", required=True, type=Path)
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    try:
        receipt = run_restore_check(
            RestoreConfig(
                target_database_url=arguments.target_database_url,
                manifest_path=arguments.manifest,
                dump_path=arguments.dump,
                pg_restore_path=arguments.pg_restore,
            )
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(arguments.receipt_output, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(
                f"{json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True)}\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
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
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "backup_id": receipt["backup_id"],
                "target_database": receipt["target_database"],
                "receipt_output": str(arguments.receipt_output.resolve()),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
