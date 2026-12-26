"""bind stage attempt budgets across sessions

Revision ID: 04b19d8c2e73
Revises: f3a84d7b9650
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "04b19d8c2e73"
down_revision: str | None = "f3a84d7b9650"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_stage_attempts_session_id",
        "stage_attempts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_stage_attempts_global_budget",
        "stage_attempts",
        [
            "user_id",
            "content_version_id",
            "stage_source_id",
            "attempt_number",
        ],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_stage_attempts_global_budget",
        "stage_attempts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_stage_attempts_session_id",
        "stage_attempts",
        ["session_id", "stage_source_id", "attempt_number"],
    )

