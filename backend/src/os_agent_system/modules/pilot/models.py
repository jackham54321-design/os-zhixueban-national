from __future__ import annotations

import hashlib
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


def subject_tombstone_sha256(user_id: str) -> str:
    """Return a stable, non-reversible lookup key for a participant UUID."""
    try:
        canonical = str(UUID(user_id))
    except (ValueError, AttributeError) as error:
        raise ValueError("tombstone subject must be a UUID") from error
    if canonical != user_id.lower():
        raise ValueError("tombstone subject must use canonical UUID form")
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


class PilotConsentEvent(Base):
    __tablename__ = "pilot_consent_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    consent_version: Mapped[str] = mapped_column(String(80), index=True)
    policy_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(32))
    adult_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_digest: Mapped[str | None] = mapped_column(String(64))
    recorded_via: Mapped[str] = mapped_column(String(40), default="self_service")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class TeacherDisclosureConsent(Base):
    __tablename__ = "teacher_disclosure_consents"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
    )
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True,
    )
    policy_sha256: Mapped[str] = mapped_column(String(64))
    granted: Mapped[bool] = mapped_column(Boolean)
    revision: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DataDeletionRequest(Base):
    __tablename__ = "data_deletion_requests"
    __table_args__ = (
        Index(
            "uq_data_deletion_requests_open_user",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'in_progress')"),
            sqlite_where=text("status IN ('pending', 'in_progress')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    subject_tombstone_sha256: Mapped[str] = mapped_column(
        String(64),
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="pending")
    requested_via: Mapped[str] = mapped_column(String(40), default="self_service")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_evidence_ref: Mapped[str | None] = mapped_column(String(500))
    completion_evidence_sha256: Mapped[str | None] = mapped_column(String(64))
