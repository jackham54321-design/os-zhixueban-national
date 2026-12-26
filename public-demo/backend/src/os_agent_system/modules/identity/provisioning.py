from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from os_agent_system.core.security import digest_access_token
from os_agent_system.core.types import new_id
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    Course,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken


@dataclass(frozen=True)
class ParticipantCredential:
    user_id: str
    access_token_id: str
    course_code: str
    role_code: str
    expires_at: datetime
    access_token: str = field(repr=False)


@dataclass(frozen=True)
class ReleaseActor:
    user_id: str
    external_subject: str
    role_code: str = "admin"
    scope_type: str = "system"


def _validated_reason_code(reason_code: str) -> str:
    normalized = reason_code.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,39}", normalized):
        raise ValueError("reason_code must be a safe 3 to 40 character identifier")
    return normalized


def _require_future_aware_datetime(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("expires_at must include a timezone")
    if value.astimezone(UTC) <= datetime.now(UTC):
        raise ValueError("expires_at must be in the future")


def _get_or_create_course(
    session: Session,
    course_code: str,
    course_title: str,
) -> Course:
    course = session.scalar(select(Course).where(Course.code == course_code))
    if course is None:
        course = Course(code=course_code, title=course_title)
        session.add(course)
        session.flush()
    elif course.title != course_title:
        raise ValueError("existing course title does not match")
    elif course.status != "active":
        raise ValueError("existing course is not active")
    return course


def _get_or_create_role(session: Session, code: str, name: str) -> Role:
    role = session.scalar(select(Role).where(Role.code == code))
    if role is None:
        role = Role(code=code, name=name)
        session.add(role)
        session.flush()
    return role


def _pending_access_token(
    session: Session,
    *,
    user_id: str,
    token_label: str,
    expires_at: datetime,
    token_pepper: str,
) -> tuple[AccessToken, str]:
    plaintext_token = f"osa_{secrets.token_urlsafe(32)}"
    access_token = AccessToken(
        user_id=user_id,
        label=token_label,
        token_digest=digest_access_token(plaintext_token, token_pepper),
        status="pending",
        expires_at=expires_at.astimezone(UTC),
    )
    session.add(access_token)
    session.flush()
    return access_token, plaintext_token


def prepare_student_participant(
    session: Session,
    *,
    course_code: str,
    course_title: str,
    cohort_code: str | None,
    token_label: str,
    expires_at: datetime,
    token_pepper: str,
) -> ParticipantCredential:
    course_code = course_code.strip()
    course_title = course_title.strip()
    token_label = token_label.strip()
    if not course_code or not course_title:
        raise ValueError("course_code and course_title are required")
    if not token_label or len(token_label) > 120:
        raise ValueError("token_label must contain 1 to 120 characters")
    if len(token_pepper) < 32:
        raise ValueError("token_pepper must contain at least 32 characters")
    _require_future_aware_datetime(expires_at)

    course = _get_or_create_course(session, course_code, course_title)
    student_role = _get_or_create_role(session, "student", "学生")

    user = User(
        external_subject=f"pilot:{uuid4()}",
        display_name=None,
        status="active",
    )
    session.add(user)
    session.flush()
    session.add(
        UserRole(
            user_id=user.id,
            role_id=student_role.id,
            scope_type="course",
            scope_id=course.id,
        )
    )
    session.add(
        Enrollment(
            user_id=user.id,
            course_id=course.id,
            cohort_code=cohort_code,
            status="active",
        )
    )

    access_token, plaintext_token = _pending_access_token(
        session,
        user_id=user.id,
        token_label=token_label,
        expires_at=expires_at,
        token_pepper=token_pepper,
    )
    return ParticipantCredential(
        user_id=user.id,
        access_token_id=access_token.id,
        course_code=course.code,
        role_code=student_role.code,
        expires_at=access_token.expires_at,
        access_token=plaintext_token,
    )


def prepare_preview_participant(
    session: Session,
    *,
    course_code: str,
    course_title: str,
    cohort_code: str | None,
    content_version_id: str,
    token_label: str,
    expires_at: datetime,
    token_pepper: str,
) -> ParticipantCredential:
    normalized_version_id = content_version_id.strip()
    try:
        parsed_version_id = UUID(normalized_version_id)
    except ValueError as error:
        raise ValueError("content_version_id must be a canonical UUID") from error
    if str(parsed_version_id) != normalized_version_id:
        raise ValueError("content_version_id must be a canonical UUID")

    credential = prepare_student_participant(
        session,
        course_code=course_code,
        course_title=course_title,
        cohort_code=cohort_code,
        token_label=token_label,
        expires_at=expires_at,
        token_pepper=token_pepper,
    )
    preview_role = _get_or_create_role(
        session,
        "content_previewer",
        "内容预览者",
    )
    session.add(
        UserRole(
            user_id=credential.user_id,
            role_id=preview_role.id,
            scope_type="content_version",
            scope_id=normalized_version_id,
        )
    )
    session.flush()
    return credential


def prepare_teacher_operator(
    session: Session,
    *,
    course_code: str,
    course_title: str,
    token_label: str,
    expires_at: datetime,
    token_pepper: str,
) -> ParticipantCredential:
    course_code = course_code.strip()
    course_title = course_title.strip()
    token_label = token_label.strip()
    if not course_code or not course_title:
        raise ValueError("course_code and course_title are required")
    if not token_label or len(token_label) > 120:
        raise ValueError("token_label must contain 1 to 120 characters")
    if len(token_pepper) < 32:
        raise ValueError("token_pepper must contain at least 32 characters")
    _require_future_aware_datetime(expires_at)

    course = _get_or_create_course(session, course_code, course_title)
    teacher_role = _get_or_create_role(session, "teacher", "教师")
    user = User(
        external_subject=f"operator:{uuid4()}",
        display_name=None,
        status="active",
    )
    session.add(user)
    session.flush()
    session.add(
        UserRole(
            user_id=user.id,
            role_id=teacher_role.id,
            scope_type="course",
            scope_id=course.id,
        )
    )
    access_token, plaintext_token = _pending_access_token(
        session,
        user_id=user.id,
        token_label=token_label,
        expires_at=expires_at,
        token_pepper=token_pepper,
    )
    return ParticipantCredential(
        user_id=user.id,
        access_token_id=access_token.id,
        course_code=course.code,
        role_code=teacher_role.code,
        expires_at=access_token.expires_at,
        access_token=plaintext_token,
    )


def prepare_release_actor(session: Session, *, label: str) -> ReleaseActor:
    normalized_label = label.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", normalized_label):
        raise ValueError(
            "release actor label must contain 3 to 64 lowercase safe characters"
        )
    external_subject = f"release:{normalized_label}"
    user = session.scalar(
        select(User).where(User.external_subject == external_subject)
    )
    if user is None:
        user = User(
            external_subject=external_subject,
            display_name=None,
            status="active",
        )
        session.add(user)
        session.flush()
    elif user.status != "active":
        raise ValueError("existing release actor is not active")

    admin_role = _get_or_create_role(session, "admin", "系统发布管理员")
    binding = session.scalar(
        select(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.role_id == admin_role.id,
        )
    )
    if binding is None:
        session.add(
            UserRole(
                user_id=user.id,
                role_id=admin_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
    elif binding.scope_type != "system" or binding.scope_id is not None:
        raise ValueError("existing release actor has an incompatible role scope")
    session.flush()
    return ReleaseActor(user_id=user.id, external_subject=external_subject)


def _write_exclusive_text(output_path: Path, payload: str) -> None:
    output_path = output_path.expanduser()
    if not output_path.parent.is_dir():
        raise FileNotFoundError(
            f"output directory does not exist: {output_path.parent}"
        )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(output_path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(f"{payload}\n")
        handle.flush()
        os.fsync(handle.fileno())


def write_release_actor_receipt(
    output_path: Path,
    actor: ReleaseActor,
) -> None:
    _write_exclusive_text(
        output_path,
        json.dumps(
            {
                "user_id": actor.user_id,
                "external_subject": actor.external_subject,
                "role_code": actor.role_code,
                "scope_type": actor.scope_type,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
    )


def write_participant_credentials(
    output_path: Path,
    credential: ParticipantCredential,
) -> None:
    output_path = output_path.expanduser()
    if not output_path.parent.is_dir():
        raise FileNotFoundError(f"credential output directory does not exist: {output_path.parent}")
    payload = json.dumps(
        {
            "participant_id": credential.user_id,
            "access_token_id": credential.access_token_id,
            "course_code": credential.course_code,
            "role_code": credential.role_code,
            "expires_at": credential.expires_at.astimezone(UTC).isoformat(),
            "access_token": credential.access_token,
        },
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    _write_exclusive_text(output_path, payload)


def activate_access_token(session: Session, access_token_id: str) -> None:
    access_token = session.get(AccessToken, access_token_id)
    if access_token is None:
        raise ValueError("access token does not exist")
    if access_token.status != "pending":
        raise ValueError("access token is not pending")
    expires_at = access_token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise ValueError("access token has expired")
    access_token.status = "active"


def revoke_access_token(
    session: Session,
    access_token_id: str,
    *,
    reason_code: str,
    now: datetime | None = None,
) -> bool:
    reason_code = _validated_reason_code(reason_code)
    revoked_at = now or datetime.now(UTC)
    access_token = session.scalar(
        select(AccessToken)
        .where(AccessToken.id == access_token_id)
        .with_for_update()
    )
    if access_token is None:
        raise LookupError("access token does not exist")
    changed = access_token.status != "revoked" or access_token.revoked_at is None
    access_token.status = "revoked"
    access_token.revoked_at = access_token.revoked_at or revoked_at
    session.add(
        AuditEvent(
            actor_user_id=None,
            action="operator_access_token_revoked",
            outcome="success" if changed else "no_change",
            resource_type="access_token",
            resource_id=access_token.id,
            request_id=new_id(),
            details={"reason_code": reason_code},
        )
    )
    return changed


def disable_participant_access(
    session: Session,
    participant_id: str,
    *,
    reason_code: str,
    now: datetime | None = None,
) -> int:
    reason_code = _validated_reason_code(reason_code)
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_catalog.pg_advisory_xact_lock("
                 "pg_catalog.hashtextextended('identity:user:' || :user_id, 0))"),
            {"user_id": participant_id},
        )
    disabled_at = now or datetime.now(UTC)
    participant = session.scalar(
        select(User).where(User.id == participant_id).with_for_update()
    )
    if participant is None:
        raise LookupError("participant does not exist")
    student_role = session.scalar(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == participant.id,
            Role.code == "student",
        )
        .limit(1)
    )
    if student_role is None:
        raise ValueError("target user is not a student participant")
    participant.status = "disabled"
    result = session.execute(
        update(AccessToken)
        .where(
            AccessToken.user_id == participant.id,
            AccessToken.status != "revoked",
        )
        .values(status="revoked", revoked_at=disabled_at)
    )
    if not isinstance(result, CursorResult):
        raise RuntimeError("participant token revocation did not return a row count")
    revoked_count = int(result.rowcount or 0)
    session.add(
        AuditEvent(
            actor_user_id=None,
            action="operator_participant_disabled",
            outcome="success",
            resource_type="user",
            resource_id=participant.id,
            request_id=new_id(),
            details={
                "reason_code": reason_code,
                "revoked_token_count": revoked_count,
            },
        )
    )
    return revoked_count
