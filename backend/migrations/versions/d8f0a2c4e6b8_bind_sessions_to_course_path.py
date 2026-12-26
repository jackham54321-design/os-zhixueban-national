"""bind exam-408 sessions to one course-path generation

Revision ID: d8f0a2c4e6b8
Revises: c7e9a1b3d5f7
Create Date: 2026-08-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d8f0a2c4e6b8"
down_revision: str | None = "c7e9a1b3d5f7"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "learning_sessions",
        sa.Column("course_path_binding_id", sa.String(length=36), nullable=True),
    )
    op.create_foreign_key(
        "fk_learning_sessions_path_binding",
        "learning_sessions",
        "course_path_content_bindings",
        ["course_path_binding_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_learning_sessions_course_path_binding_id",
        "learning_sessions",
        ["course_path_binding_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    bound_count = int(
        bind.scalar(
            sa.text(
                "SELECT count(*) FROM learning_sessions "
                "WHERE course_path_binding_id IS NOT NULL"
            )
        )
        or 0
    )
    if bound_count:
        raise RuntimeError("session_binding_generation_downgrade_unsafe")
    op.drop_index(
        "ix_learning_sessions_course_path_binding_id",
        table_name="learning_sessions",
    )
    op.drop_constraint(
        "fk_learning_sessions_path_binding",
        "learning_sessions",
        type_="foreignkey",
    )
    op.drop_column("learning_sessions", "course_path_binding_id")
