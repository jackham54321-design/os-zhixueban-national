"""bind attempts to server-issued stages and immutable results

Revision ID: c8a5f7d20e41
Revises: b4c1e7a93d52
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8a5f7d20e41"
down_revision: str | None = "b4c1e7a93d52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    existing_attempts = connection.scalar(
        sa.text("SELECT count(*) FROM question_attempts")
    )
    if existing_attempts:
        raise RuntimeError(
            "question_attempts must be empty before enforcing server-issued stage binding"
        )

    op.drop_constraint(
        "uq_learning_events_client_event_id",
        "learning_events",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_learning_events_user_client_event_id",
        "learning_events",
        ["user_id", "client_event_id"],
    )
    op.drop_constraint(
        "uq_question_attempts_client_event_id",
        "question_attempts",
        type_="unique",
    )
    op.add_column(
        "question_attempts",
        sa.Column("stage_attempt_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "question_attempts",
        sa.Column("result_snapshot", sa.JSON(), nullable=True),
    )
    op.create_foreign_key(
        "fk_question_attempts_stage_attempt_id_stage_attempts",
        "question_attempts",
        "stage_attempts",
        ["stage_attempt_id"],
        ["id"],
    )
    op.create_index(
        "ix_question_attempts_stage_attempt_id",
        "question_attempts",
        ["stage_attempt_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_question_attempts_user_client_event_id",
        "question_attempts",
        ["user_id", "client_event_id"],
    )
    op.create_unique_constraint(
        "uq_question_attempts_stage_question",
        "question_attempts",
        ["stage_attempt_id", "question_source_id"],
    )
    op.alter_column("question_attempts", "stage_attempt_id", nullable=False)
    op.alter_column("question_attempts", "result_snapshot", nullable=False)


def downgrade() -> None:
    op.drop_constraint(
        "uq_question_attempts_stage_question",
        "question_attempts",
        type_="unique",
    )
    op.drop_constraint(
        "uq_question_attempts_user_client_event_id",
        "question_attempts",
        type_="unique",
    )
    op.drop_index(
        "ix_question_attempts_stage_attempt_id",
        table_name="question_attempts",
    )
    op.drop_constraint(
        "fk_question_attempts_stage_attempt_id_stage_attempts",
        "question_attempts",
        type_="foreignkey",
    )
    op.drop_column("question_attempts", "result_snapshot")
    op.drop_column("question_attempts", "stage_attempt_id")
    op.create_unique_constraint(
        "uq_question_attempts_client_event_id",
        "question_attempts",
        ["client_event_id"],
    )
    op.drop_constraint(
        "uq_learning_events_user_client_event_id",
        "learning_events",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_learning_events_client_event_id",
        "learning_events",
        ["client_event_id"],
    )

