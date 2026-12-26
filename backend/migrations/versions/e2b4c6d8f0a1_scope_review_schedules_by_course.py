"""scope review schedules by course

Revision ID: e2b4c6d8f0a1
Revises: d1f4a6b8c0e2
Create Date: 2026-08-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2b4c6d8f0a1"
down_revision: str | None = "d1f4a6b8c0e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _require_downgrade_without_course_collisions(bind: sa.Connection) -> None:
    collision = bind.execute(
        sa.text(
            "SELECT 1 FROM review_schedules "
            "GROUP BY user_id, content_version_id, knowledge_point_source_id "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if collision is not None:
        raise RuntimeError("review_schedule_course_downgrade_conflict")


def upgrade() -> None:
    op.drop_constraint(
        "uq_review_schedules_user_id",
        "review_schedules",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_review_schedules_course_point",
        "review_schedules",
        [
            "user_id",
            "course_id",
            "content_version_id",
            "knowledge_point_source_id",
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    _require_downgrade_without_course_collisions(bind)
    op.drop_constraint(
        "uq_review_schedules_course_point",
        "review_schedules",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_review_schedules_user_id",
        "review_schedules",
        [
            "user_id",
            "content_version_id",
            "knowledge_point_source_id",
        ],
    )
