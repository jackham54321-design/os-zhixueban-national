"""persist final review difficulty governance

Revision ID: f4a6c8e0b2d3
Revises: e1b3d5f7a9c2
Create Date: 2026-09-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4a6c8e0b2d3"
down_revision: str | None = "e1b3d5f7a9c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOWNGRADE_UNSAFE = "final_review_difficulty_band_downgrade_unsafe"


def _require_safe_downgrade(bind: sa.Connection) -> None:
    review_band_exists = bind.execute(
        sa.text(
            "SELECT 1 FROM question_governance "
            "WHERE review_difficulty_band IS NOT NULL LIMIT 1"
        )
    ).first()
    composition_exists = bind.execute(
        sa.text(
            "SELECT 1 FROM stage_attempts "
            "WHERE composition_snapshot IS NOT NULL LIMIT 1"
        )
    ).first()
    if review_band_exists is not None or composition_exists is not None:
        raise RuntimeError(_DOWNGRADE_UNSAFE)


def _lock_downgrade_tables(bind: sa.Connection) -> None:
    if bind.dialect.name == "postgresql":
        bind.execute(
            sa.text(
                "LOCK TABLE question_governance, stage_attempts "
                "IN ACCESS EXCLUSIVE MODE"
            )
        )


def _prepare_safe_downgrade(bind: sa.Connection) -> None:
    _lock_downgrade_tables(bind)
    _require_safe_downgrade(bind)


def upgrade() -> None:
    with op.batch_alter_table("question_governance") as batch:
        batch.add_column(
            sa.Column("review_difficulty_band", sa.String(length=16), nullable=True)
        )
        batch.create_check_constraint(
            "ck_question_governance_review_difficulty_band",
            "review_difficulty_band IS NULL OR review_difficulty_band "
            "IN ('foundation', 'core', 'challenge')",
        )
    with op.batch_alter_table("stage_attempts") as batch:
        batch.add_column(sa.Column("composition_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    _prepare_safe_downgrade(op.get_bind())
    with op.batch_alter_table("stage_attempts") as batch:
        batch.drop_column("composition_snapshot")
    with op.batch_alter_table("question_governance") as batch:
        batch.drop_constraint(
            "ck_question_governance_review_difficulty_band",
            type_="check",
        )
        batch.drop_column("review_difficulty_band")
