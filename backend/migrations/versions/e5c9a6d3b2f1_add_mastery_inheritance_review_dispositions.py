"""add mastery inheritance review dispositions

Revision ID: e5c9a6d3b2f1
Revises: d4a8e5f6b7c9
Create Date: 2026-08-16
"""

from alembic import op
import sqlalchemy as sa


revision = "e5c9a6d3b2f1"
down_revision = "d4a8e5f6b7c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mastery_inheritance_review_dispositions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("review_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("client_event_id", sa.String(length=120), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("supersedes_disposition_id", sa.String(length=36), nullable=True),
        sa.Column("decided_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('none', 'student_recheck', 'content_revision')",
            name="ck_mastery_inheritance_review_dispositions_action",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["review_id"], ["mastery_inheritance_reviews.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_disposition_id"],
            ["mastery_inheritance_review_dispositions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "review_id",
            "client_event_id",
            name="uq_mastery_inheritance_review_dispositions_event",
        ),
    )
    op.create_index(
        "ix_mastery_inheritance_review_dispositions_review_id",
        "mastery_inheritance_review_dispositions",
        ["review_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_review_dispositions_decided_by_user_id",
        "mastery_inheritance_review_dispositions",
        ["decided_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mastery_inheritance_review_dispositions_decided_by_user_id",
        table_name="mastery_inheritance_review_dispositions",
    )
    op.drop_index(
        "ix_mastery_inheritance_review_dispositions_review_id",
        table_name="mastery_inheritance_review_dispositions",
    )
    op.drop_table("mastery_inheritance_review_dispositions")
