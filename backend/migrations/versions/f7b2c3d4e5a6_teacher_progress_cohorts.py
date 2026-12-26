"""Add explicit teacher access to enrollment cohorts."""
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "f7b2c3d4e5a6"
down_revision = "e6a1b2c3d4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teacher_progress_cohort_grants",
        sa.Column("teacher_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("cohort_code", sa.String(80), primary_key=True),
        sa.CheckConstraint("length(trim(cohort_code)) > 0 AND cohort_code = trim(cohort_code)",
                           name="ck_teacher_progress_cohort_code"),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/teacher-progress-cohort-boundary.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("teacher_progress_cohort_downgrade_requires_review")
