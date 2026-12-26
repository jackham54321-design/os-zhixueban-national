"""Allow prepared publish and disable transitions for the 408 path.

Revision ID: c7e9a1b3d5f0
Revises: b6d8f0a2c4e7
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7e9a1b3d5f0"
down_revision: str | None = "b6d8f0a2c4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_OPERATIONS = (
    "'enter_course_current_review', 'publish_course_current', "
    "'disable_course_current', 'restore_course_current', 'rollback_course_current'"
)
_OPERATIONS = _OLD_OPERATIONS + ", 'publish_exam_408', 'disable_exam_408'"


def upgrade() -> None:
    with op.batch_alter_table("release_prepared_authorizations") as batch:
        batch.drop_constraint(
            "ck_release_prepared_authorizations_operation", type_="check"
        )
        batch.create_check_constraint(
            "ck_release_prepared_authorizations_operation",
            f"operation IN ({_OPERATIONS})",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text(
            "SELECT count(*) FROM release_prepared_authorizations "
            "WHERE operation IN ('publish_exam_408', 'disable_exam_408')"
        )
    ).scalar_one():
        raise RuntimeError("exam408_prepared_release_downgrade_unsafe")
    with op.batch_alter_table("release_prepared_authorizations") as batch:
        batch.drop_constraint(
            "ck_release_prepared_authorizations_operation", type_="check"
        )
        batch.create_check_constraint(
            "ck_release_prepared_authorizations_operation",
            f"operation IN ({_OLD_OPERATIONS})",
        )
