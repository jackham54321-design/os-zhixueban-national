"""Bind account verification records to erasure subjects.

Revision ID: d2e4f6a8b0c2
Revises: c9d4e8a1f2b4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from pathlib import Path

revision: str = "d2e4f6a8b0c2"
down_revision: str | None = "c9d4e8a1f2b4"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text(
        "SELECT count(*) FROM data_deletion_requests AS requests "
        "WHERE requests.status <> 'completed' AND NOT EXISTS "
        "(SELECT 1 FROM users WHERE users.id = requests.user_id)"
    )).scalar_one():
        raise RuntimeError("verification_erasure_subject_reconciliation_required")
    with op.batch_alter_table("email_verification_codes") as batch:
        batch.add_column(sa.Column("user_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_email_verification_codes_user_id_users", "users", ["user_id"], ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_email_verification_codes_user_id", ["user_id"], unique=False)
    bind.execute(sa.text(
        "UPDATE email_verification_codes SET user_id = "
        "(SELECT users.id FROM users WHERE lower(users.email) = "
        "lower(email_verification_codes.email)) "
        "WHERE EXISTS (SELECT 1 FROM users WHERE lower(users.email) = "
        "lower(email_verification_codes.email))"
    ))
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/identity-boundary-b5.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text(
        "SELECT count(*) FROM email_verification_codes WHERE user_id IS NOT NULL"
    )).scalar_one():
        raise RuntimeError("verification_erasure_binding_downgrade_unsafe")
    if bind.dialect.name == "postgresql":
        sql = Path(__file__).resolve().parents[1] / "sql/identity-boundary-b3.sql"
        bind.exec_driver_sql(sql.read_text(encoding="utf-8"))
    with op.batch_alter_table("email_verification_codes") as batch:
        batch.drop_index("ix_email_verification_codes_user_id")
        batch.drop_constraint("fk_email_verification_codes_user_id_users", type_="foreignkey")
        batch.drop_column("user_id")
