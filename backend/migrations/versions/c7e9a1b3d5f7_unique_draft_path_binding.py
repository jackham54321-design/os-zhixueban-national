"""allow only one online-review draft per course path

Revision ID: c7e9a1b3d5f7
Revises: b6d8f0a2c4e6
Create Date: 2026-08-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c7e9a1b3d5f7"
down_revision: str | None = "b6d8f0a2c4e6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            "SELECT course_id, path_type, COUNT(*) AS draft_count "
            "FROM course_path_content_bindings "
            "WHERE status = 'draft' "
            "GROUP BY course_id, path_type HAVING COUNT(*) > 1 "
            "LIMIT 1"
        )
    ).mappings().first()
    if duplicate is not None:
        raise RuntimeError(
            "multiple draft course-path bindings must be retired before upgrade"
        )
    op.create_index(
        "uq_course_path_content_bindings_draft",
        "course_path_content_bindings",
        ["course_id", "path_type"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
        sqlite_where=sa.text("status = 'draft'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_course_path_content_bindings_draft",
        table_name="course_path_content_bindings",
    )
