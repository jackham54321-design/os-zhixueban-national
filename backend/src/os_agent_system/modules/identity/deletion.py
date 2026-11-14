from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import User
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    subject_tombstone_sha256,
)

CASCADE_USER_COLUMNS = (
    ("access_tokens", "user_id"),
    ("email_verification_codes", "user_id"),
    ("enrollments", "user_id"),
    ("student_roster_entries", "bound_user_id"),
    ("teacher_disclosure_consents", "user_id"),
    ("teacher_progress_cohort_grants", "teacher_id"),
    ("learning_events", "user_id"),
    ("learning_paths", "user_id"),
    ("learning_sessions", "user_id"),
    ("mastery_states", "user_id"),
    ("pilot_consent_events", "user_id"),
    ("question_attempts", "user_id"),
    ("recommendations", "user_id"),
    ("review_schedules", "user_id"),
    ("stage_attempts", "user_id"),
    ("user_roles", "user_id"),
    ("wrong_book_entries", "user_id"),
    ("exam_practice_attempts", "user_id"),
    ("exam_practice_draft_revisions", "user_id"),
    ("exam_practice_submissions", "user_id"),
    ("exam_practice_review_items", "user_id"),
)

SET_NULL_USER_COLUMNS = (
    ("audit_events", "actor_user_id"),
    ("audit_events", "resource_id"),
    ("release_consumptions", "publisher_id"),
)

CONTENT_ERASURE_USER_COLUMNS = (("ai_interactions", "user_id"),)

MANUAL_USER_COLUMNS = (
    ("data_deletion_requests", "user_id"),
    ("rate_limit_windows", "subject_id"),
)

BLOCKING_USER_COLUMNS = (
    ("content_review_qa_authorizations", "user_id"),
    ("content_versions", "created_by"),
    ("content_versions", "published_by"),
    ("question_grading_review_decisions", "teacher_user_id"),
)


def _count_rows(session: Session, table_name: str, column_name: str, value: str) -> int:
    table = Base.metadata.tables[table_name]
    result = session.execute(
        select(func.count(table.c[column_name]))
        .select_from(table)
        .where(table.c[column_name] == value)
    ).scalar_one()
    return int(result)


def _count_group(
    session: Session,
    bindings: tuple[tuple[str, str], ...],
    user_id: str,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table_name, column_name in bindings:
        count = _count_rows(session, table_name, column_name, user_id)
        if table_name in counts:
            counts[f"{table_name}.{column_name}"] = count
        else:
            counts[table_name] = count
    return counts


def build_deletion_plan(session: Session, request_id: str) -> dict[str, Any]:
    request = session.get(DataDeletionRequest, request_id)
    if request is None:
        raise LookupError(f"deletion request does not exist: {request_id}")
    if request.status != "pending":
        raise ValueError(f"deletion request is not pending: {request.status}")
    user_id = session.scalar(select(User.id).where(User.id == request.user_id))
    if user_id is None:
        raise ValueError("deletion request user does not exist")

    cascade_rows = _count_group(session, CASCADE_USER_COLUMNS, request.user_id)
    set_null_rows = _count_group(session, SET_NULL_USER_COLUMNS, request.user_id)
    content_erasure_rows = _count_group(
        session,
        CONTENT_ERASURE_USER_COLUMNS,
        request.user_id,
    )
    manual_steps = _count_group(session, MANUAL_USER_COLUMNS, request.user_id)
    blocking_references = _count_group(
        session,
        BLOCKING_USER_COLUMNS,
        request.user_id,
    )
    return {
        "schema_version": 1,
        "status": "review_required",
        "generated_at": datetime.now(UTC).isoformat(),
        "irreversible_action_performed": False,
        "request": {
            "id": request.id,
            "user_id": request.user_id,
            "status": request.status,
            "requested_at": request.requested_at.isoformat(),
        },
        "cascade_rows": cascade_rows,
        "set_null_rows": set_null_rows,
        "content_erasure_rows": content_erasure_rows,
        "manual_steps": manual_steps,
        "blocking_references": blocking_references,
        "operator_requirements": [
            "verify the request and participant credential out of band",
            "take and verify a current database backup",
            "resolve every non-zero blocking reference",
            "delete participant AI interactions and their citation rows before deleting the user",
            "pseudonymize the retained deletion-request row",
            "remove rate-limit rows that retain the participant identifier",
            "execute permanent deletion only through the approved manual runbook",
            "record row counts and complete the request without retaining learning content",
        ],
    }


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def build_deletion_queue(
    session: Session,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    checked_at = _as_utc(now or datetime.now(UTC))
    pending = list(
        session.scalars(
            select(DataDeletionRequest)
            .where(DataDeletionRequest.status.in_(("pending", "in_progress")))
            .order_by(DataDeletionRequest.requested_at)
        )
    )
    requests: list[dict[str, Any]] = []
    overdue_count = 0
    for request in pending:
        requested_at = _as_utc(request.requested_at)
        due_at = requested_at + timedelta(days=7)
        overdue = checked_at > due_at
        overdue_count += int(overdue)
        requests.append(
            {
                "request_id": request.id,
                "user_id": request.user_id,
                "requested_at": requested_at.isoformat(),
                "due_at": due_at.isoformat(),
                "age_hours": round(
                    (checked_at - requested_at).total_seconds() / 3600,
                    3,
                ),
                "sla_status": "overdue" if overdue else "due",
            }
        )
    return {
        "schema_version": 1,
        "generated_at": checked_at.isoformat(),
        "sla_days": 7,
        "pending_count": len(requests),
        "overdue_count": overdue_count,
        "status": "overdue" if overdue_count else "within_sla",
        "requests": requests,
    }


def build_privacy_tombstone_ledger(
    session: Session,
    *,
    database_identity: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    generated_at = _as_utc(now or datetime.now(UTC))
    requests = list(
        session.scalars(
            select(DataDeletionRequest).order_by(
                DataDeletionRequest.requested_at,
                DataDeletionRequest.id,
            )
        )
    )
    entries: list[dict[str, Any]] = []
    for request in requests:
        digest = request.subject_tombstone_sha256
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise ValueError("deletion request tombstone digest is invalid")
        if request.status != "completed" and digest != subject_tombstone_sha256(request.user_id):
            raise ValueError("open deletion request tombstone binding is invalid")
        entries.append(
            {
                "request_id": request.id,
                "subject_sha256": digest,
                "requested_at": _as_utc(request.requested_at).isoformat(),
                "status": request.status,
                "completed_at": (
                    _as_utc(request.completed_at).isoformat()
                    if request.completed_at is not None
                    else None
                ),
            }
        )
    return {
        "schema_version": 2,
        "source": "independent_privacy_tombstone_export",
        "export_id": new_id(),
        "generated_at": generated_at.isoformat(),
        "source_database_identity": database_identity,
        "entries": entries,
    }


def _verified_evidence_file(path: Path) -> tuple[str, str]:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError("completion evidence is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & 0o077
        or not 1 <= metadata.st_size <= 1024 * 1024
    ):
        raise ValueError("completion evidence must be an owner-only regular file up to 1 MiB")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if opened.st_dev != metadata.st_dev or opened.st_ino != metadata.st_ino:
            raise ValueError("completion evidence changed during open")
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return f"file:{path.resolve()}", digest


def _remaining_deletion_rows(session: Session, user_id: str) -> dict[str, int]:
    remaining: dict[str, int] = {
        "users": int(session.scalar(select(User.id).where(User.id == user_id)) is not None)
    }
    for bindings in (
        CASCADE_USER_COLUMNS,
        SET_NULL_USER_COLUMNS,
        CONTENT_ERASURE_USER_COLUMNS,
        (("rate_limit_windows", "subject_id"),),
        BLOCKING_USER_COLUMNS,
    ):
        remaining.update(_count_group(session, bindings, user_id))
    return remaining


def mark_deletion_completed(
    session: Session,
    request_id: str,
    *,
    evidence_path: Path,
    now: datetime | None = None,
) -> DataDeletionRequest:
    request = session.get(DataDeletionRequest, request_id)
    if request is None:
        raise LookupError(f"deletion request does not exist: {request_id}")
    if request.status != "pending":
        raise ValueError(f"deletion request is not pending: {request.status}")
    remaining = _remaining_deletion_rows(session, request.user_id)
    nonzero = {name: count for name, count in remaining.items() if count}
    if nonzero:
        raise ValueError("participant data remains; manual deletion is not verified")
    evidence_ref, evidence_sha256 = _verified_evidence_file(evidence_path)
    completed_at = _as_utc(now or datetime.now(UTC))
    expected_tombstone = subject_tombstone_sha256(request.user_id)
    if request.subject_tombstone_sha256 != expected_tombstone:
        raise ValueError("deletion request tombstone binding is invalid")
    request.status = "completed"
    request.completed_at = completed_at
    request.completion_evidence_ref = evidence_ref
    request.completion_evidence_sha256 = evidence_sha256
    request.user_id = new_id()
    session.add(
        AuditEvent(
            actor_user_id=None,
            action="privacy.deletion_completed",
            outcome="succeeded",
            resource_type="data_deletion_request",
            resource_id=request.id,
            request_id=new_id(),
            details={
                "completion_evidence_sha256": evidence_sha256,
                "destructive_action_performed_by_command": False,
            },
        )
    )
    session.flush()
    return request


def write_deletion_plan(output_path: Path, plan: dict[str, Any]) -> None:
    output_path = output_path.expanduser()
    if not output_path.parent.is_dir():
        raise FileNotFoundError(f"deletion-plan directory does not exist: {output_path.parent}")
    rendered = json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(output_path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(f"{rendered}\n")
        handle.flush()
        os.fsync(handle.fileno())
