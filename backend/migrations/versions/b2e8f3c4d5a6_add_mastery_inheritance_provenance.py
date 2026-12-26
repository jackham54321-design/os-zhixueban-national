"""add version mappings and derived mastery provenance

Revision ID: b2e8f3c4d5a6
Revises: a71c5e9d0b2f
Create Date: 2026-08-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2e8f3c4d5a6"
down_revision: str | None = "a71c5e9d0b2f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_point_version_mappings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("source_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("source_knowledge_point_source_id", sa.String(length=64), nullable=False),
        sa.Column("target_knowledge_point_source_id", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("rule_version", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('unchanged', 'substantive_change', 'split', 'merged')",
            name="ck_knowledge_point_version_mappings_decision",
        ),
        sa.CheckConstraint(
            "source_content_version_id <> target_content_version_id",
            name="ck_knowledge_point_version_mappings_distinct_versions",
        ),
        sa.ForeignKeyConstraint(
            ["source_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_content_version_id",
            "target_content_version_id",
            "source_knowledge_point_source_id",
            "target_knowledge_point_source_id",
            name="uq_knowledge_point_version_mappings_pair",
        ),
    )
    op.create_index(
        "ix_knowledge_point_version_mappings_source_content_version_id",
        "knowledge_point_version_mappings",
        ["source_content_version_id"],
    )
    op.create_index(
        "ix_knowledge_point_version_mappings_target_content_version_id",
        "knowledge_point_version_mappings",
        ["target_content_version_id"],
    )
    op.create_table(
        "mastery_inheritance_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("source_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column("source_knowledge_point_source_id", sa.String(length=64), nullable=True),
        sa.Column("target_knowledge_point_source_id", sa.String(length=64), nullable=False),
        sa.Column("source_mastery_state_id", sa.String(length=36), nullable=True),
        sa.Column("target_mastery_state_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("reason_code", sa.String(length=80), nullable=False),
        sa.Column("rule_version", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('inherited', 'review_required', 'preserved')",
            name="ck_mastery_inheritance_records_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_mastery_state_id"], ["mastery_states.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["target_mastery_state_id"], ["mastery_states.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "course_id",
            "target_content_version_id",
            "target_knowledge_point_source_id",
            "rule_version",
            name="uq_mastery_inheritance_records_target_rule",
        ),
    )
    op.create_index(
        "ix_mastery_inheritance_records_user_id",
        "mastery_inheritance_records",
        ["user_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_records_source_content_version_id",
        "mastery_inheritance_records",
        ["source_content_version_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_records_target_content_version_id",
        "mastery_inheritance_records",
        ["target_content_version_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    for table_name in (
        "mastery_inheritance_records",
        "knowledge_point_version_mappings",
    ):
        table = sa.table(table_name, sa.column("id", sa.String(length=36)))
        record_count = connection.execute(
            sa.select(sa.func.count()).select_from(table)
        ).scalar_one()
        if record_count:
            raise RuntimeError(
                "version-inheritance provenance exists; refusing destructive downgrade"
            )
    op.drop_index(
        "ix_mastery_inheritance_records_target_content_version_id",
        table_name="mastery_inheritance_records",
    )
    op.drop_index(
        "ix_mastery_inheritance_records_source_content_version_id",
        table_name="mastery_inheritance_records",
    )
    op.drop_index(
        "ix_mastery_inheritance_records_user_id",
        table_name="mastery_inheritance_records",
    )
    op.drop_table("mastery_inheritance_records")
    op.drop_index(
        "ix_knowledge_point_version_mappings_target_content_version_id",
        table_name="knowledge_point_version_mappings",
    )
    op.drop_index(
        "ix_knowledge_point_version_mappings_source_content_version_id",
        table_name="knowledge_point_version_mappings",
    )
    op.drop_table("knowledge_point_version_mappings")
