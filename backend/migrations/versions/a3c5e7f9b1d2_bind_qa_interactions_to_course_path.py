"""bind QA interactions to course and learning path

Revision ID: a3c5e7f9b1d2
Revises: f1a3c5d7e9b2
Create Date: 2026-08-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c5e7f9b1d2"
down_revision: str | None = "f1a3c5d7e9b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_interactions",
        sa.Column("course_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "ai_interactions",
        sa.Column("path_type", sa.String(length=32), nullable=True),
    )
    op.create_foreign_key(
        "fk_ai_interactions_course_id_courses",
        "ai_interactions",
        "courses",
        ["course_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_ai_interactions_path_type",
        "ai_interactions",
        "path_type IS NULL OR path_type IN "
        "('beginner', 'final_review', 'exam_408')",
    )
    op.create_index(
        "ix_ai_interactions_course_id",
        "ai_interactions",
        ["course_id"],
    )
    op.create_index(
        "ix_ai_interactions_path_type",
        "ai_interactions",
        ["path_type"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_interactions_path_type", table_name="ai_interactions")
    op.drop_index("ix_ai_interactions_course_id", table_name="ai_interactions")
    op.drop_constraint(
        "ck_ai_interactions_path_type",
        "ai_interactions",
        type_="check",
    )
    op.drop_constraint(
        "fk_ai_interactions_course_id_courses",
        "ai_interactions",
        type_="foreignkey",
    )
    op.drop_column("ai_interactions", "path_type")
    op.drop_column("ai_interactions", "course_id")
