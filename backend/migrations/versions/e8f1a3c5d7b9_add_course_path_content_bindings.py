"""add course path content bindings

Revision ID: e8f1a3c5d7b9
Revises: c4e6a8b2d4f6
Create Date: 2026-08-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8f1a3c5d7b9"
down_revision: str | None = "c4e6a8b2d4f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "course_path_content_bindings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("path_type", sa.String(length=40), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("bound_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bound_by_user_id", sa.String(length=36), nullable=True),
        sa.CheckConstraint(
            "path_type = 'exam_408'",
            name="ck_course_path_content_bindings_exam_408_path",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_course_path_content_bindings_status",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name="fk_cp_binding_course",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            name="fk_cp_binding_content_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bound_by_user_id"],
            ["users.id"],
            name="fk_cp_binding_actor",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_course_path_content_bindings"),
    )
    op.create_index(
        "ix_course_path_content_bindings_course_id",
        "course_path_content_bindings",
        ["course_id"],
    )
    op.create_index(
        "ix_course_path_content_bindings_content_version_id",
        "course_path_content_bindings",
        ["content_version_id"],
    )
    op.create_index(
        "ix_course_path_content_bindings_bound_by_user_id",
        "course_path_content_bindings",
        ["bound_by_user_id"],
    )
    op.create_index(
        "uq_course_path_content_bindings_active",
        "course_path_content_bindings",
        ["course_id", "path_type"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_course_path_content_bindings_active",
        table_name="course_path_content_bindings",
    )
    op.drop_index(
        "ix_course_path_content_bindings_bound_by_user_id",
        table_name="course_path_content_bindings",
    )
    op.drop_index(
        "ix_course_path_content_bindings_content_version_id",
        table_name="course_path_content_bindings",
    )
    op.drop_index(
        "ix_course_path_content_bindings_course_id",
        table_name="course_path_content_bindings",
    )
    op.drop_table("course_path_content_bindings")
