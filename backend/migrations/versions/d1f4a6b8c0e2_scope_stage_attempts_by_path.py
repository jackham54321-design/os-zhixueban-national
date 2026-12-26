"""scope stage attempt budgets by learning path

Revision ID: d1f4a6b8c0e2
Revises: c8d3e5f7a2b4
Create Date: 2026-08-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1f4a6b8c0e2"
down_revision: str | None = "c8d3e5f7a2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _require_complete_path_backfill(bind: sa.Connection) -> None:
    missing = bind.execute(
        sa.text("SELECT COUNT(*) FROM stage_attempts WHERE path_type IS NULL")
    ).scalar_one()
    if missing:
        raise RuntimeError("stage_attempt_path_backfill_incomplete")


def _require_downgrade_without_path_collisions(bind: sa.Connection) -> None:
    collision = bind.execute(
        sa.text(
            "SELECT 1 FROM stage_attempts "
            "GROUP BY user_id, course_id, content_version_id, "
            "stage_source_id, attempt_number "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if collision is not None:
        raise RuntimeError("stage_attempt_path_budget_downgrade_conflict")


def upgrade() -> None:
    op.add_column(
        "stage_attempts",
        sa.Column("path_type", sa.String(length=64), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE stage_attempts AS attempt "
            "SET path_type = learning_path.path_type "
            "FROM learning_sessions AS session "
            "JOIN learning_paths AS learning_path "
            "ON learning_path.id = session.learning_path_id "
            "WHERE attempt.session_id = session.id"
        )
    else:
        op.execute(
            "UPDATE stage_attempts "
            "SET path_type = ("
            "SELECT learning_paths.path_type "
            "FROM learning_sessions "
            "JOIN learning_paths ON learning_paths.id = "
            "learning_sessions.learning_path_id "
            "WHERE learning_sessions.id = stage_attempts.session_id"
            ")"
        )
    op.execute(
        "UPDATE stage_attempts SET path_type = 'beginner' "
        "WHERE path_type IS NULL"
    )
    _require_complete_path_backfill(bind)
    op.drop_constraint(
        "uq_stage_attempts_course_budget",
        "stage_attempts",
        type_="unique",
    )
    op.alter_column("stage_attempts", "path_type", nullable=False)
    op.create_check_constraint(
        "ck_stage_attempts_path_type",
        "stage_attempts",
        "path_type IN ('beginner', 'final_review', 'exam_408')",
    )
    op.create_unique_constraint(
        "uq_stage_attempts_path_budget",
        "stage_attempts",
        [
            "user_id",
            "course_id",
            "content_version_id",
            "path_type",
            "stage_source_id",
            "attempt_number",
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    _require_downgrade_without_path_collisions(bind)
    op.drop_constraint(
        "uq_stage_attempts_path_budget",
        "stage_attempts",
        type_="unique",
    )
    op.drop_constraint(
        "ck_stage_attempts_path_type",
        "stage_attempts",
        type_="check",
    )
    op.drop_column("stage_attempts", "path_type")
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
