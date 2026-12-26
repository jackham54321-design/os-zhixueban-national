"""scope stage attempt budgets by course

Revision ID: b7c2d9e4f6a1
Revises: a9e3f5c7b2d4
Create Date: 2026-08-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c2d9e4f6a1"
down_revision: str | None = "a9e3f5c7b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _require_complete_course_backfill(bind: sa.Connection) -> None:
    missing = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM stage_attempts "
            "WHERE course_id IS NULL"
        )
    ).scalar_one()
    if missing:
        raise RuntimeError("stage_attempt_course_backfill_incomplete")


def _require_downgrade_without_course_collisions(bind: sa.Connection) -> None:
    collision = bind.execute(
        sa.text(
            "SELECT 1 FROM stage_attempts "
            "GROUP BY user_id, content_version_id, stage_source_id, attempt_number "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if collision is not None:
        raise RuntimeError("stage_attempt_course_budget_downgrade_conflict")


def upgrade() -> None:
    op.add_column(
        "stage_attempts",
        sa.Column("course_id", sa.String(length=36), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE stage_attempts AS attempt "
            "SET course_id = session.course_id "
            "FROM learning_sessions AS session "
            "WHERE attempt.session_id = session.id"
        )
    else:
        op.execute(
            "UPDATE stage_attempts "
            "SET course_id = ("
            "SELECT course_id FROM learning_sessions "
            "WHERE learning_sessions.id = stage_attempts.session_id"
            ")"
        )
    _require_complete_course_backfill(bind)
    op.drop_constraint(
        "uq_stage_attempts_global_budget",
        "stage_attempts",
        type_="unique",
    )
    op.alter_column("stage_attempts", "course_id", nullable=False)
    op.create_foreign_key(
        "fk_stage_attempts_course_id",
        "stage_attempts",
        "courses",
        ["course_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_stage_attempts_course_budget",
        "stage_attempts",
        [
            "user_id",
            "course_id",
            "content_version_id",
            "stage_source_id",
            "attempt_number",
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    _require_downgrade_without_course_collisions(bind)
    op.drop_constraint(
        "uq_stage_attempts_course_budget",
        "stage_attempts",
        type_="unique",
    )
    op.drop_constraint(
        "fk_stage_attempts_course_id",
        "stage_attempts",
        type_="foreignkey",
    )
    op.drop_column("stage_attempts", "course_id")
    op.create_unique_constraint(
        "uq_stage_attempts_global_budget",
        "stage_attempts",
        [
            "user_id",
            "content_version_id",
            "stage_source_id",
            "attempt_number",
        ],
    )
