from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


class ExamPracticeAttempt(Base):
    """Server-owned 408 workspace, separate from formal learning attempts."""

    __tablename__ = "exam_practice_attempts"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('year', 'topic', 'question')", name="ck_exam_practice_attempts_mode"
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted')", name="ck_exam_practice_attempts_status"
        ),
        UniqueConstraint("id", "user_id", name="uq_exam_practice_attempts_owner"),
        Index("ix_exam_practice_attempts_user_course", "user_id", "course_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    binding_id: Mapped[str] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"), index=True
    )
    mode: Mapped[str] = mapped_column(String(16))
    year: Mapped[int | None] = mapped_column(Integer)
    topic: Mapped[str | None] = mapped_column(String(255))
    question_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    selector_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    answer_drafts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    last_submission_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ExamPracticeDraftRevision(Base):
    __tablename__ = "exam_practice_draft_revisions"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id", "revision", name="uq_exam_practice_draft_revisions_attempt_revision"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    attempt_id: Mapped[str] = mapped_column(
        ForeignKey("exam_practice_attempts.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    answers: Mapped[dict[str, Any]] = mapped_column(JSON)
    changed_source_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ExamPracticeSubmission(Base):
    __tablename__ = "exam_practice_submissions"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id", "idempotency_key", name="uq_exam_practice_submissions_idempotency"
        ),
        UniqueConstraint(
            "attempt_id",
            "revision",
            "fingerprint",
            name="uq_exam_practice_submissions_attempt_revision",
        ),
        UniqueConstraint("id", "user_id", name="uq_exam_practice_submissions_owner"),
        Index("ix_exam_practice_submissions_attempt_revision", "attempt_id", "revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    attempt_id: Mapped[str] = mapped_column(
        ForeignKey("exam_practice_attempts.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(120))
    answers_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64))
    previous_submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("exam_practice_submissions.id", ondelete="RESTRICT")
    )
    reference_viewed: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ai_assisted: Mapped[bool] = mapped_column(Boolean, default=False)
    self_reviews: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ExamPracticeReviewItem(Base):
    __tablename__ = "exam_practice_review_items"
    __table_args__ = (
        UniqueConstraint(
            "submission_id",
            "question_source_id",
            "item_type",
            name="uq_exam_practice_review_items_question",
        ),
        CheckConstraint(
            "item_type IN ('incorrect_mc', 'marked_comp')",
            name="ck_exam_practice_review_items_type",
        ),
        CheckConstraint("status IN ('open', 'done')", name="ck_exam_practice_review_items_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("exam_practice_submissions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    question_source_id: Mapped[str] = mapped_column(String(64), index=True)
    item_type: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text)
    remediation_url: Mapped[str | None] = mapped_column(Text)
    previous_submission_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
