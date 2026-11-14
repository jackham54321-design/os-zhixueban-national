"""Signed, transaction-scoped write limits for content-review QA accounts."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import ContentReviewQaAuthorization
from os_agent_system.modules.release.signing import (
    verify_release_authorization_signature,
)


class ReviewQaDeltaDenied(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ReviewQaDeltaLedger:
    run_id: str
    user_id: str
    course_id: str
    course_path_binding_id: str
    content_version_id: str
    expires_at: datetime
    allowed_tables: dict[str, int]
    allowed_event_types: frozenset[str]
    sha256: str


_SESSION_GUARD_KEY = "os_agent.review_qa_delta_guard"


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _required_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    return value.strip()


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    return parsed.astimezone(UTC)


def _read_owner_only_ledger(path: Path) -> bytes:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ReviewQaDeltaDenied("review_qa_ledger_unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or not 1 <= metadata.st_size <= 256 * 1024
    ):
        raise ReviewQaDeltaDenied("review_qa_ledger_permissions_invalid")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if opened.st_dev != metadata.st_dev or opened.st_ino != metadata.st_ino:
                raise ReviewQaDeltaDenied("review_qa_ledger_changed")
            raw = handle.read(256 * 1024 + 1)
    except OSError as error:
        raise ReviewQaDeltaDenied("review_qa_ledger_unreadable") from error
    if len(raw) > 256 * 1024:
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    return raw


def load_review_qa_delta_ledger() -> ReviewQaDeltaLedger:
    configured_ledger = os.environ.get("OS_AGENT_CONTENT_REVIEW_QA_LEDGER_FILE")
    configured_trust = os.environ.get("OS_AGENT_RELEASE_APPROVAL_TRUST_FILE")
    if not configured_ledger or not configured_trust:
        raise ReviewQaDeltaDenied("review_qa_ledger_missing")
    raw = _read_owner_only_ledger(Path(configured_ledger))
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != 1
        or payload.get("source") != "os-agent-content-review-qa-ledger"
    ):
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    try:
        verify_release_authorization_signature(
            payload,
            trust_path=Path(configured_trust),
        )
    except ValueError as error:
        raise ReviewQaDeltaDenied("review_qa_ledger_signature_invalid") from error
    allowed_tables_payload = payload.get("allowed_tables")
    allowed_events_payload = payload.get("allowed_event_types")
    if (
        not isinstance(allowed_tables_payload, dict)
        or not isinstance(allowed_events_payload, list)
    ):
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    allowed_tables = {
        table: maximum
        for table, maximum in allowed_tables_payload.items()
        if isinstance(table, str)
        and table
        and isinstance(maximum, int)
        and not isinstance(maximum, bool)
        and maximum >= 0
    }
    allowed_events = frozenset(
        event for event in allowed_events_payload if isinstance(event, str) and event
    )
    if len(allowed_tables) != len(allowed_tables_payload) or len(allowed_events) != len(
        allowed_events_payload
    ):
        raise ReviewQaDeltaDenied("review_qa_ledger_invalid")
    issued_at = _parse_timestamp(payload.get("issued_at"))
    expires_at = _parse_timestamp(payload.get("expires_at"))
    now = datetime.now(UTC)
    if issued_at > now or expires_at <= now:
        raise ReviewQaDeltaDenied("review_qa_ledger_expired")
    return ReviewQaDeltaLedger(
        run_id=_required_string(payload, "run_id"),
        user_id=_required_string(payload, "user_id"),
        course_id=_required_string(payload, "course_id"),
        course_path_binding_id=_required_string(payload, "course_path_binding_id"),
        content_version_id=_required_string(payload, "content_version_id"),
        expires_at=expires_at,
        allowed_tables=allowed_tables,
        allowed_event_types=allowed_events,
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def assert_review_qa_delta_allowed(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    course_path_binding_id: str,
    content_version_id: str,
    table_name: str,
    event_type: str,
) -> None:
    """Lock, validate and consume one signed QA write allowance.

    This must run in the same database transaction as the protected write.
    """

    _consume_review_qa_delta_allowances(
        db,
        user_id=user_id,
        course_id=course_id,
        course_path_binding_id=course_path_binding_id,
        content_version_id=content_version_id,
        table_counts={table_name: 1},
        event_type=event_type,
    )


def configure_review_qa_delta_guard(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    course_path_binding_id: str,
    content_version_id: str,
    event_type: str | None,
) -> None:
    db.info[_SESSION_GUARD_KEY] = {
        "user_id": user_id,
        "course_id": course_id,
        "course_path_binding_id": course_path_binding_id,
        "content_version_id": content_version_id,
        "event_type": event_type,
        "charged_rows": set(),
    }


def _consume_review_qa_delta_allowances(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    course_path_binding_id: str,
    content_version_id: str,
    table_counts: dict[str, int],
    event_type: str | None,
    flush: bool = True,
) -> None:
    authorization = db.scalar(
        select(ContentReviewQaAuthorization)
        .where(
            ContentReviewQaAuthorization.user_id == user_id,
            ContentReviewQaAuthorization.course_id == course_id,
            ContentReviewQaAuthorization.course_path_binding_id
            == course_path_binding_id,
            ContentReviewQaAuthorization.content_version_id == content_version_id,
            ContentReviewQaAuthorization.status == "active",
        )
        .with_for_update()
        .limit(1)
    )
    if authorization is None or _as_utc(authorization.expires_at) <= datetime.now(UTC):
        raise ReviewQaDeltaDenied("review_qa_authorization_inactive")
    ledger = load_review_qa_delta_ledger()
    if (
        authorization.intended_delta_sha256 != ledger.sha256
        or ledger.user_id != user_id
        or ledger.course_id != course_id
        or ledger.course_path_binding_id != course_path_binding_id
        or ledger.content_version_id != content_version_id
        or ledger.expires_at > _as_utc(authorization.expires_at)
    ):
        raise ReviewQaDeltaDenied("review_qa_ledger_scope_mismatch")
    if event_type is None or event_type not in ledger.allowed_event_types:
        raise ReviewQaDeltaDenied("review_qa_delta_not_allowed")
    counters = dict(authorization.usage_counters or {})
    for table_name, row_count in table_counts.items():
        maximum = ledger.allowed_tables.get(table_name)
        used = counters.get(table_name, 0)
        if (
            maximum is None
            or not isinstance(used, int)
            or isinstance(used, bool)
            or used < 0
            or row_count < 1
        ):
            raise ReviewQaDeltaDenied("review_qa_delta_not_allowed")
        if used + row_count > maximum:
            raise ReviewQaDeltaDenied("review_qa_delta_limit_reached")
        counters[table_name] = used + row_count
    authorization.usage_counters = counters
    if flush:
        db.flush()


@event.listens_for(Session, "before_flush")
def _enforce_review_qa_delta_before_flush(
    db: Session,
    _flush_context: object,
    _instances: object,
) -> None:
    guard = db.info.get(_SESSION_GUARD_KEY)
    if not isinstance(guard, dict):
        return
    table_counts: dict[str, int] = {}
    new_row_keys: set[tuple[str, str]] = set()
    charged_rows = guard.get("charged_rows")
    if not isinstance(charged_rows, set):
        raise ReviewQaDeltaDenied("review_qa_guard_invalid")
    for instance in [*db.new, *db.dirty]:
        if instance is db.info.get("_review_qa_counter_instance"):
            continue
        state = inspect(instance)
        if state.deleted or (
            instance in db.dirty
            and not db.is_modified(instance, include_collections=False)
        ):
            continue
        table = state.mapper.local_table.name
        if table == ContentReviewQaAuthorization.__tablename__:
            continue
        # Python object identity stays stable across the insert flush that assigns
        # a database primary key, so a new row cannot be charged again when it is
        # changed later in the same transaction.
        row_key = (table, str(id(instance)))
        if row_key in charged_rows:
            continue
        table_counts[table] = table_counts.get(table, 0) + 1
        new_row_keys.add(row_key)
    if not table_counts:
        return
    try:
        _consume_review_qa_delta_allowances(
            db,
            user_id=str(guard["user_id"]),
            course_id=str(guard["course_id"]),
            course_path_binding_id=str(guard["course_path_binding_id"]),
            content_version_id=str(guard["content_version_id"]),
            table_counts=table_counts,
            event_type=(
                str(guard["event_type"])
                if isinstance(guard.get("event_type"), str)
                else None
            ),
            flush=False,
        )
    except ReviewQaDeltaDenied as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": error.code},
        ) from error
    charged_rows.update(new_row_keys)
