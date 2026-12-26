"""Add a restricted roster binding surface.

Revision ID: e6a1b2c3d4f5
Revises: d2e4f6a8b0c2
"""
from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "e6a1b2c3d4f5"
down_revision = "d2e4f6a8b0c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "student_roster_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("student_number", sa.String(80), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("bound_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("course_id", "student_number", name="uq_roster_course_number"),
        sa.UniqueConstraint("course_id", "bound_user_id", name="uq_roster_course_user"),
    )
    op.create_index("ix_student_roster_entries_bound_user_id", "student_roster_entries",
                    ["bound_user_id"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/student-roster-boundary.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("student_roster_downgrade_requires_review")
