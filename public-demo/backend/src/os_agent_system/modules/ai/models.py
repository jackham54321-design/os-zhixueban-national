from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


class AiInteraction(Base):
    __tablename__ = "ai_interactions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "client_request_id",
            name="uq_ai_interactions_user_client_request",
        ),
        CheckConstraint(
            "path_type IS NULL OR path_type IN ('beginner', 'final_review', 'exam_408')",
            name="ck_ai_interactions_path_type",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="SET NULL"), index=True
    )
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_id: Mapped[str | None] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL"), index=True
    )
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"),
        index=True,
    )
    path_type: Mapped[str | None] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(80))
    provider: Mapped[str] = mapped_column(String(80))
    model_name: Mapped[str] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(80))
    input_hash: Mapped[str] = mapped_column(String(64))
    output_text: Mapped[str | None] = mapped_column(Text)
    structured_output: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON)
    client_request_id: Mapped[str | None] = mapped_column(String(120))
    request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    exam_submission_id: Mapped[str | None] = mapped_column(String(36), index=True)
    exam_submission_fingerprint: Mapped[str | None] = mapped_column(String(64))
    knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    processing_status: Mapped[str | None] = mapped_column(String(32))
    result_type: Mapped[str | None] = mapped_column(String(32))
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_request_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    no_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(40), default="pending")
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=utc_now,
        onupdate=utc_now,
    )


class AiCitation(Base):
    __tablename__ = "ai_citations"
    __table_args__ = (
        UniqueConstraint(
            "interaction_id",
            "evidence_id",
            name="uq_ai_citations_interaction_evidence",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interaction_id: Mapped[str] = mapped_column(
        ForeignKey("ai_interactions.id", ondelete="CASCADE"), index=True
    )
    source_type: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[str] = mapped_column(String(80))
    evidence_id: Mapped[str | None] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(160))
    source_position: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    excerpt: Mapped[str | None] = mapped_column(Text)
