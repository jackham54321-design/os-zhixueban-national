"""Keep optional teacher disclosure consent separate from learning consent."""
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "a8c3d4e5f6b7"
down_revision = "f7b2c3d4e5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teacher_disclosure_consents",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("course_id", sa.String(36), sa.ForeignKey("courses.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("policy_sha256", sa.String(64), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/teacher-disclosure-boundary.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("teacher_disclosure_consent_downgrade_requires_review")
