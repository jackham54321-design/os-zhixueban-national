"""enforce scoped role bindings

Revision ID: d1e4b6097c32
Revises: c8a5f7d20e41
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1e4b6097c32"
down_revision: str | None = "c8a5f7d20e41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_user_roles_user_id", "user_roles", type_="unique")
    op.create_check_constraint(
        "ck_user_roles_scope_shape",
        "user_roles",
        "(scope_type = 'system' AND scope_id IS NULL) OR "
        "(scope_type = 'course' AND scope_id IS NOT NULL)",
    )
    op.create_unique_constraint(
        "uq_user_roles_scoped",
        "user_roles",
        ["user_id", "role_id", "scope_type", "scope_id"],
    )
    op.create_index(
        "uq_user_roles_system_scope",
        "user_roles",
        ["user_id", "role_id"],
        unique=True,
        postgresql_where=sa.text("scope_type = 'system' AND scope_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_user_roles_system_scope", table_name="user_roles")
    op.drop_constraint("uq_user_roles_scoped", "user_roles", type_="unique")
    op.drop_constraint("ck_user_roles_scope_shape", "user_roles", type_="check")
    op.create_unique_constraint(
        "uq_user_roles_user_id",
        "user_roles",
        ["user_id", "role_id"],
    )
