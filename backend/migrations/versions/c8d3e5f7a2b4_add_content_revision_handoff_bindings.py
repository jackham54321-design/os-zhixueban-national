"""add content revision handoff bindings

Revision ID: c8d3e5f7a2b4
Revises: b7c2d9e4f6a1
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d3e5f7a2b4"
down_revision: str | None = "b7c2d9e4f6a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_revision_handoff_bindings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("review_disposition_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("revision_base_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("bound_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("bound_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "content_version_id <> revision_base_content_version_id",
            name="ck_content_revision_handoff_bindings_distinct_versions",
        ),
        sa.ForeignKeyConstraint(
            ["bound_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["review_disposition_id"],
            ["mastery_inheritance_review_dispositions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revision_base_content_version_id"],
            ["content_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "review_disposition_id",
            "content_version_id",
            name="uq_content_revision_handoff_bindings_disposition_version",
        ),
    )
    op.create_index(
        "ix_content_revision_handoff_bindings_review_disposition_id",
        "content_revision_handoff_bindings",
        ["review_disposition_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_bindings_course_id",
        "content_revision_handoff_bindings",
        ["course_id"],
    )
    op.create_index(
        "ix_cr_handoffs_revision_base_content_version_id",
        "content_revision_handoff_bindings",
        ["revision_base_content_version_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_bindings_content_version_id",
        "content_revision_handoff_bindings",
        ["content_version_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_bindings_bound_by_user_id",
        "content_revision_handoff_bindings",
        ["bound_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_content_revision_handoff_bindings_bound_by_user_id",
        table_name="content_revision_handoff_bindings",
    )
    op.drop_index(
        "ix_content_revision_handoff_bindings_content_version_id",
        table_name="content_revision_handoff_bindings",
    )
    op.drop_index(
        "ix_cr_handoffs_revision_base_content_version_id",
        table_name="content_revision_handoff_bindings",
    )
    op.drop_index(
        "ix_content_revision_handoff_bindings_course_id",
        table_name="content_revision_handoff_bindings",
    )
    op.drop_index(
        "ix_content_revision_handoff_bindings_review_disposition_id",
        table_name="content_revision_handoff_bindings",
    )
    op.drop_table("content_revision_handoff_bindings")
