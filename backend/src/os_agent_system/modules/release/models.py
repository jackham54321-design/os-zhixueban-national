from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


class ReleaseConsumption(Base):
    """Immutable consumption receipt for a single-use release authorization."""

    __tablename__ = "release_consumptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    release_id: Mapped[str] = mapped_column(String(120), unique=True)
    authorization_file_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    prepared_authorization_id: Mapped[str | None] = mapped_column(
        ForeignKey("release_prepared_authorizations.id", ondelete="RESTRICT"),
        index=True,
    )
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"),
        index=True,
    )
    approved_by: Mapped[str] = mapped_column(String(120))
    publisher_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
    )
    consumed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReleasePreparedAuthorization(Base):
    """Database-owned, single-use authorization for a course-current transition."""

    __tablename__ = "release_prepared_authorizations"
    __table_args__ = (
        CheckConstraint(
            "operation IN ('enter_course_current_review', 'publish_course_current', "
            "'disable_course_current', 'restore_course_current', 'rollback_course_current', "
            "'publish_exam_408', 'disable_exam_408')",
            name="ck_release_prepared_authorizations_operation",
        ),
        CheckConstraint(
            "state IN ('prepared', 'armed', 'consumed', 'cancelled')",
            name="ck_release_prepared_authorizations_state",
        ),
        Index(
            "uq_release_prepared_authorizations_request_id",
            "request_id",
            unique=True,
        ),
        Index(
            "uq_release_prepared_authorizations_pair",
            "paired_prepared_id",
            unique=True,
            postgresql_where=text("paired_prepared_id IS NOT NULL"),
            sqlite_where=text("paired_prepared_id IS NOT NULL"),
        ),
        Index(
            "uq_release_prepared_authorizations_authorization_sha256",
            "authorization_sha256",
            unique=True,
            postgresql_where=text("authorization_sha256 IS NOT NULL"),
            sqlite_where=text("authorization_sha256 IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    operation: Mapped[str] = mapped_column(String(48))
    release_id: Mapped[str] = mapped_column(String(120), unique=True)
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), index=True
    )
    expected_pointer_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT")
    )
    expected_active_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    expected_draft_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    source_content_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT")
    )
    target_content_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT")
    )
    workbook_sha256: Mapped[str] = mapped_column(String(64))
    assets_sha256: Mapped[str] = mapped_column(String(64))
    materialization_sha256: Mapped[str] = mapped_column(String(64))
    approval_sha256: Mapped[str | None] = mapped_column(String(64))
    authorization_sha256: Mapped[str | None] = mapped_column(String(64))
    target_receipt_sha256: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paired_prepared_id: Mapped[str | None] = mapped_column(
        ForeignKey("release_prepared_authorizations.id", ondelete="RESTRICT")
    )
    request_id: Mapped[str] = mapped_column(String(36))
    execute_request_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    cancel_request_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    state: Mapped[str] = mapped_column(String(16), default="prepared")
    publisher_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_by: Mapped[str | None] = mapped_column(String(120))
    armed_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    receipt_json: Mapped[str] = mapped_column(Text)
    receipt_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    armed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
