"""consume content revision handoffs on publish

Revision ID: f2c4e6d8a0b1
Revises: e2b4c6d8f0a1
Create Date: 2026-08-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2c4e6d8a0b1"
down_revision: str | None = "e2b4c6d8f0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_revision_handoff_consumptions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("binding_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("release_consumption_id", sa.String(length=36), nullable=False),
        sa.Column("consumed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["binding_id"],
            ["content_revision_handoff_bindings.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["consumed_by_user_id"],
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "binding_id",
            name="uq_revision_handoff_consumption_binding",
        ),
    )
    op.create_index(
        "ix_content_revision_handoff_consumptions_binding_id",
        "content_revision_handoff_consumptions",
        ["binding_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_consumptions_course_id",
        "content_revision_handoff_consumptions",
        ["course_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_consumptions_content_version_id",
        "content_revision_handoff_consumptions",
        ["content_version_id"],
    )
    op.create_index(
        "ix_content_revision_handoff_consumptions_consumed_by_user_id",
        "content_revision_handoff_consumptions",
        ["consumed_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_content_revision_handoff_consumptions_consumed_by_user_id",
        table_name="content_revision_handoff_consumptions",
    )
    op.drop_index(
        "ix_content_revision_handoff_consumptions_content_version_id",
        table_name="content_revision_handoff_consumptions",
    )
    op.drop_index(
        "ix_content_revision_handoff_consumptions_course_id",
        table_name="content_revision_handoff_consumptions",
    )
    op.drop_index(
        "ix_content_revision_handoff_consumptions_binding_id",
        table_name="content_revision_handoff_consumptions",
    )
    op.drop_table("content_revision_handoff_consumptions")