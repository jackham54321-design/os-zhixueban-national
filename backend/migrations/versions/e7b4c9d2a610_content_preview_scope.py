"""allow exact content-version preview role scopes

Revision ID: e7b4c9d2a610
Revises: d6a1c4e9b207
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e7b4c9d2a610"
down_revision: str | None = "d6a1c4e9b207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_user_roles_scope_shape",
        "user_roles",
        type_="check",
    )
    op.create_check_constraint(
        "ck_user_roles_scope_shape",
        "user_roles",
        "(scope_type = 'system' AND scope_id IS NULL) OR "
        "(scope_type IN ('course', 'content_version') "
        "AND scope_id IS NOT NULL)",
    )


def downgrade() -> None:
    connection = op.get_bind()
    preview_bindings = connection.exec_driver_sql(
        "SELECT count(*) FROM user_roles "
        "WHERE scope_type = 'content_version'"
    ).scalar_one()
    if preview_bindings:
        raise RuntimeError(
            "content preview role bindings prevent safe downgrade"
        )
    op.drop_constraint(
        "ck_user_roles_scope_shape",
        "user_roles",
        type_="check",
    )
    op.create_check_constraint(
        "ck_user_roles_scope_shape",
        "user_roles",
        "(scope_type = 'system' AND scope_id IS NULL) OR "
        "(scope_type = 'course' AND scope_id IS NOT NULL)",
    )
