"""add teaching content blocks

Revision ID: f1a3c5d7e9b2
Revises: e8f1a3c5d7b9
Create Date: 2026-08-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a3c5d7e9b2"
down_revision: str | None = "e8f1a3c5d7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "learning_stages",
        sa.Column("section_title", sa.String(length=255), nullable=True),
    )
    op.create_table(
        "teaching_content_blocks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("knowledge_point_id", sa.String(length=36), nullable=False),
        sa.Column("block_order", sa.Integer(), nullable=False),
        sa.Column("block_type", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("asset_source_id", sa.String(length=64), nullable=True),
        sa.Column("source_reference", sa.Text(), nullable=False),
        sa.Column("review_status", sa.String(length=40), nullable=False),
        sa.CheckConstraint(
            "block_type IN ("
            "'heading', 'paragraph', 'definition', 'bullet_list', "
            "'numbered_list', 'formula', 'example', 'exam_tip', "
            "'warning', 'image', 'table', 'summary'"
            ")",
            name="ck_teaching_content_blocks_block_type",
        ),
        sa.CheckConstraint(
            "block_order >= 1",
            name="ck_teaching_content_blocks_positive_block_order",
        ),
        sa.CheckConstraint(
            "review_status IN ('pending', 'approved', 'excluded')",
            name="ck_teaching_content_blocks_review_status",
        ),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            name=(
                "fk_teaching_content_blocks_content_version_id_"
                "content_versions"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"],
            ["knowledge_points.id"],
            name=(
                "fk_teaching_content_blocks_knowledge_point_id_"
                "knowledge_points"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_teaching_content_blocks"),
        sa.UniqueConstraint(
            "content_version_id",
            "source_id",
            name="uq_teaching_content_blocks_version_source",
        ),
        sa.UniqueConstraint(
            "content_version_id",
            "knowledge_point_id",
            "block_order",
            name="uq_teaching_content_blocks_point_order",
        ),
    )
    op.create_index(
        "ix_teaching_content_blocks_content_version_id",
        "teaching_content_blocks",
        ["content_version_id"],
    )
    op.create_index(
        "ix_teaching_content_blocks_knowledge_point_id",
        "teaching_content_blocks",
        ["knowledge_point_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_teaching_content_blocks_knowledge_point_id",
        table_name="teaching_content_blocks",
    )
    op.drop_index(
        "ix_teaching_content_blocks_content_version_id",
        table_name="teaching_content_blocks",
    )
    op.drop_table("teaching_content_blocks")
    op.drop_column("learning_stages", "section_title")
