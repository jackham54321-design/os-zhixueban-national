"""normalize auto-score eligibility values

Revision ID: f3a84d7b9650
Revises: e2f73c98a451
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a84d7b9650"
down_revision: str | None = "e2f73c98a451"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE question_governance
            SET auto_score_eligibility = CASE
                WHEN trim(auto_score_eligibility) = '量规辅助'
                THEN 'rubric_assisted'
                WHEN lower(trim(auto_score_eligibility))
                    IN ('eligible', '是', 'true', 'yes', '1')
                THEN 'eligible'
                ELSE 'ineligible'
            END
            """
        )
    )


def downgrade() -> None:
    # The original workbook spelling is not recoverable and is not semantically
    # relevant. Keep the stable enum values on downgrade.
    pass
