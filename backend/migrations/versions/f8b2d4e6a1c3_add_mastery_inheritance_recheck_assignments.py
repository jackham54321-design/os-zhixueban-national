"""add mastery inheritance recheck assignments

Revision ID: f8b2d4e6a1c3
Revises: e5c9a6d3b2f1
Create Date: 2026-08-16
"""

from alembic import op
import sqlalchemy as sa


revision = "f8b2d4e6a1c3"
down_revision = "e5c9a6d3b2f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mastery_inheritance_recheck_assignment_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("review_disposition_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column(
            "target_knowledge_point_source_id", sa.String(length=64), nullable=False
        ),
        sa.Column("stage_source_id", sa.String(length=64), nullable=False),
        sa.Column("client_event_id", sa.String(length=120), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("eligible_learner_count", sa.Integer(), nullable=False),
        sa.Column("assigned_learner_count", sa.Integer(), nullable=False),
        sa.Column("assigned_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status = 'assigned'",
            name="ck_mastery_inheritance_recheck_assignment_runs_status",
        ),
        sa.CheckConstraint(
            "eligible_learner_count >= 0 AND assigned_learner_count >= 0",
            name="ck_mira_runs_nonnegative_counts",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["review_disposition_id"],
            ["mastery_inheritance_review_dispositions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"],
            ["content_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "review_disposition_id",
            name="uq_mastery_inheritance_recheck_assignment_runs_disposition",
        ),
        sa.UniqueConstraint(
            "review_disposition_id",
            "client_event_id",
            name="uq_mastery_inheritance_recheck_assignment_runs_event",
        ),
    )
    op.create_index(
        "ix_mira_runs_review_disposition_id",
        "mastery_inheritance_recheck_assignment_runs",
        ["review_disposition_id"],
    )
    op.create_index(
        "ix_mira_runs_target_content_version_id",
        "mastery_inheritance_recheck_assignment_runs",
        ["target_content_version_id"],
    )
    op.create_index(
        "ix_mira_runs_assigned_by_user_id",
        "mastery_inheritance_recheck_assignment_runs",
        ["assigned_by_user_id"],
    )
    op.create_table(
        "mastery_inheritance_recheck_assignments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("assignment_run_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=False),
        sa.Column(
            "target_knowledge_point_source_id", sa.String(length=64), nullable=False
        ),
        sa.Column("stage_source_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('assigned', 'completed', 'cancelled')",
            name="ck_mastery_inheritance_recheck_assignments_status",
        ),
        sa.ForeignKeyConstraint(
            ["assignment_run_id"],
            ["mastery_inheritance_recheck_assignment_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"],
            ["content_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assignment_run_id",
            "user_id",
            name="uq_mastery_inheritance_recheck_assignments_run_user",
        ),
    )
    op.create_index(
        "ix_mastery_inheritance_recheck_assignments_assignment_run_id",
        "mastery_inheritance_recheck_assignments",
        ["assignment_run_id"],
    )
    op.create_index(
        "ix_mastery_inheritance_recheck_assignments_user_id",
        "mastery_inheritance_recheck_assignments",
        ["user_id"],
    )
    op.create_index(
        "ix_mira_assignments_target_content_version_id",
        "mastery_inheritance_recheck_assignments",
        ["target_content_version_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mira_assignments_target_content_version_id",
        table_name="mastery_inheritance_recheck_assignments",
    )
    op.drop_index(
        "ix_mastery_inheritance_recheck_assignments_user_id",
        table_name="mastery_inheritance_recheck_assignments",
    )
    op.drop_index(
        "ix_mastery_inheritance_recheck_assignments_assignment_run_id",
        table_name="mastery_inheritance_recheck_assignments",
    )
    op.drop_table("mastery_inheritance_recheck_assignments")
    op.drop_index(
        "ix_mira_runs_assigned_by_user_id",
        table_name="mastery_inheritance_recheck_assignment_runs",
    )
    op.drop_index(
        "ix_mira_runs_target_content_version_id",
        table_name="mastery_inheritance_recheck_assignment_runs",
    )
    op.drop_index(
        "ix_mira_runs_review_disposition_id",
        table_name="mastery_inheritance_recheck_assignment_runs",
    )
    op.drop_table("mastery_inheritance_recheck_assignment_runs")
