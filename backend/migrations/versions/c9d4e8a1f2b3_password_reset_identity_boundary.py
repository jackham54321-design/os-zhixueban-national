"""install password-reset identity boundary functions

Revision ID: c9d4e8a1f2b3
Revises: c7e9a1b3d5f0
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "c9d4e8a1f2b3"
down_revision: str | None = "c7e9a1b3d5f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    sql = Path(__file__).resolve().parents[1] / "sql/identity-boundary-b3.sql"
    op.get_bind().exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    pending = bind.execute(sa.text(
        "SELECT count(*) FROM email_verification_codes "
        "WHERE purpose='password_reset' AND delivery_status='sent' AND used_at IS NULL"
    )).scalar_one()
    if pending:
        raise RuntimeError("password_reset_downgrade_unsafe")
    bind.exec_driver_sql(
        "DROP FUNCTION identity_api.reset_password(text,text,text,text);"
        "DROP FUNCTION identity_api.prepare_password_reset_code(text,text,smallint,text);"
    )
