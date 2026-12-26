"""add explicit mastery inheritance run evidence

Revision ID: c3f9a4d6e7b8
Revises: b2e8f3c4d5a6
Create Date: 2026-08-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f9a4d6e7b8"
down_revision: str | None = "b2e8f3c4d5a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mastery_inheritance_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("source_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("rule_version", sa.String(length=40), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("eligible_learner_count", sa.Integer(), nullable=False),
        sa.Column("inherited_count", sa.Integer(), nullable=False),
        sa.Column("review_required_count", sa.Integer(), nullable=False),
        sa.Column("preserved_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed')",
            name="ck_mastery_inheritance_runs_status",
        ),
        sa.CheckConstraint(
            "eligible_learner_count >= 0 AND inherited_count >= 0 "
            "AND review_required_count >= 0 AND preserved_count >= 0",
            name="ck_mastery_inheritance_runs_nonnegative_counts",
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "course_id",
            "source_content_version_id",
            "target_content_version_id",
            "rule_version",
            name="uq_mastery_inheritance_runs_course_versions_rule",
        ),
    )
    op.create_index(
        "ix_mastery_inheritance_runs_source_content_version_id",
        "mastery_inheritance_runs",
        ["source_content_version_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_runs_target_content_version_id",
        "mastery_inheritance_runs",
        ["target_content_version_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_runs_actor_user_id",
        "mastery_inheritance_runs",
        ["actor_user_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    table = sa.table("mastery_inheritance_runs", sa.column("id", sa.String(length=36)))
    record_count = connection.execute(
        sa.select(sa.func.count()).select_from(table)
    ).scalar_one()
    if record_count:
        raise RuntimeError(
            "mastery-inheritance run evidence exists; refusing destructive downgrade"
        )
    op.drop_index(
        "ix_mastery_inheritance_runs_actor_user_id",
        table_name="mastery_inheritance_runs",
    )
    op.drop_index(
        "ix_mastery_inheritance_runs_target_content_version_id",
        table_name="mastery_inheritance_runs",
    )
    op.drop_index(
        "ix_mastery_inheritance_runs_source_content_version_id",
        table_name="mastery_inheritance_runs",
    )
    op.drop_table("mastery_inheritance_runs")
