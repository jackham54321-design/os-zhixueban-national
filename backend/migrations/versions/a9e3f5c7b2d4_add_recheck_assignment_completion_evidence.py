"""add mastery inheritance recheck completion evidence

Revision ID: a9e3f5c7b2d4
Revises: f8b2d4e6a1c3
Create Date: 2026-08-16
"""

from alembic import op
import sqlalchemy as sa


revision = "a9e3f5c7b2d4"
down_revision = "f8b2d4e6a1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mastery_inheritance_recheck_assignments",
        sa.Column("completion_attempt_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "mastery_inheritance_recheck_assignments",
        sa.Column("cancellation_reason_code", sa.String(length=80), nullable=True),
    )
    op.create_foreign_key(
        "fk_mastery_inheritance_recheck_assignments_completion_attempt",
        "mastery_inheritance_recheck_assignments",
        "question_attempts",
        ["completion_attempt_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_mira_assignments_completion_attempt_id",
        "mastery_inheritance_recheck_assignments",
        ["completion_attempt_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mira_assignments_completion_attempt_id",
        table_name="mastery_inheritance_recheck_assignments",
    )
    op.drop_constraint(
        "fk_mastery_inheritance_recheck_assignments_completion_attempt",
        "mastery_inheritance_recheck_assignments",
        type_="foreignkey",
    )
    op.drop_column("mastery_inheritance_recheck_assignments", "cancellation_reason_code")
    op.drop_column("mastery_inheritance_recheck_assignments", "completion_attempt_id")
