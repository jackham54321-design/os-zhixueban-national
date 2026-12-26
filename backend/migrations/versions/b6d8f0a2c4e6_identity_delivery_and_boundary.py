"""expand identity delivery state and required roles

Revision ID: b6d8f0a2c4e6
Revises: a3c5e7f9b1d2
Create Date: 2026-08-29
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "b6d8f0a2c4e6"
down_revision: str | None = "a3c5e7f9b1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DELIVERY_STATUS_CONSTRAINT = "ck_email_verification_codes_delivery_status"
_REQUIRED_ROLES = (
    ("student", "学生"),
    ("teacher", "教师"),
    ("admin", "管理员"),
)


def _invalidate_legacy_verification_codes(
    connection: Connection,
    migrated_at: datetime,
) -> None:
    migrated_at_value: datetime | str = migrated_at
    if connection.dialect.name == "sqlite":
        migrated_at_value = migrated_at.isoformat()
    connection.execute(
        sa.text(
            "UPDATE email_verification_codes "
            "SET delivery_status = 'failed', "
            "used_at = COALESCE(used_at, :migrated_at)"
        ),
        {"migrated_at": migrated_at_value},
    )


def _seed_missing_roles(connection: Connection) -> None:
    for code, name in _REQUIRED_ROLES:
        connection.execute(
            sa.text(
                "INSERT INTO roles (id, code, name) "
                "VALUES (:id, :code, :name) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {
                "id": str(uuid5(NAMESPACE_URL, f"os-agent-system:role:{code}")),
                "code": code,
                "name": name,
            },
        )


def _require_safe_delivery_downgrade(connection: Connection) -> None:
    unsafe_count = connection.execute(
        sa.text(
            "SELECT count(*) FROM email_verification_codes "
            "WHERE delivery_status IS NULL "
            "OR delivery_status != 'failed' "
            "OR used_at IS NULL"
        )
    ).scalar_one()
    if unsafe_count:
        raise RuntimeError("identity_delivery_downgrade_unsafe")


def upgrade() -> None:
    op.add_column(
        "email_verification_codes",
        sa.Column("delivery_status", sa.String(length=16), nullable=True),
    )
    migrated_at = datetime.now(UTC)
    connection = op.get_bind()
    _invalidate_legacy_verification_codes(connection, migrated_at)
    _seed_missing_roles(connection)
    op.alter_column(
        "email_verification_codes",
        "delivery_status",
        existing_type=sa.String(length=16),
        nullable=False,
    )
    op.create_check_constraint(
        op.f(_DELIVERY_STATUS_CONSTRAINT),
        "email_verification_codes",
        "delivery_status IN ('pending', 'sent', 'failed')",
    )


def downgrade() -> None:
    _require_safe_delivery_downgrade(op.get_bind())
    op.drop_constraint(
        op.f(_DELIVERY_STATUS_CONSTRAINT),
        "email_verification_codes",
        type_="check",
    )
    op.drop_column("email_verification_codes", "delivery_status")
