"""Enable class progress independently of individual disclosure choices."""
from pathlib import Path

from alembic import op

revision = "b9d4e5f6a7c8"
down_revision = "a8c3d4e5f6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/teacher-class-progress-boundary.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("use_same_schema_compatibility_release")
