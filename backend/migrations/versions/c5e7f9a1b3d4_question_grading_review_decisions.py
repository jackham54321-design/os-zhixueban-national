"""add authoritative question grading review decisions

Revision ID: c5e7f9a1b3d4
Revises: f4a6c8e0b2d3
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5e7f9a1b3d4"
down_revision: str | None = "f4a6c8e0b2d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOWNGRADE_UNSAFE = "question_grading_review_decisions_downgrade_unsafe"
_WRONG_BOOK_DOWNGRADE_UNSAFE = "wrong_book_entries_downgrade_unsafe"
_OLD_WRONG_BOOK_UNIQUE = "uq_wrong_book_entries_user_id"
_WRONG_BOOK_UNIQUE = "uq_wrong_book_entries_user_course_content_question"


def _prepare_safe_downgrade(bind: sa.Connection) -> None:
    if bind.dialect.name == "postgresql":
        bind.execute(
            sa.text("LOCK TABLE question_grading_review_decisions IN ACCESS EXCLUSIVE MODE")
        )
    if bind.execute(
        sa.text("SELECT 1 FROM question_grading_review_decisions LIMIT 1")
    ).first() is not None:
        raise RuntimeError(_DOWNGRADE_UNSAFE)
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("LOCK TABLE wrong_book_entries IN ACCESS EXCLUSIVE MODE"))
    if bind.execute(
        sa.text(
            "SELECT 1 FROM wrong_book_entries "
            "GROUP BY user_id, content_version_id, question_source_id "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first() is not None:
        raise RuntimeError(_WRONG_BOOK_DOWNGRADE_UNSAFE)


def upgrade() -> None:
    op.create_table(
        "question_grading_review_decisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("question_attempt_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("teacher_user_id", sa.String(length=36), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("provisional_score", sa.Float(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("request_id", sa.String(length=120), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approve_score', 'override_score')",
            name="ck_question_grading_review_decisions_decision",
        ),
        sa.CheckConstraint(
            "provisional_score >= 0 AND provisional_score <= 1",
            name="ck_question_grading_review_decisions_provisional_score",
        ),
        sa.CheckConstraint(
            "final_score >= 0 AND final_score <= 1",
            name="ck_question_grading_review_decisions_final_score",
        ),
        sa.CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_question_grading_review_decisions_reason_nonblank",
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["question_attempt_id"], ["question_attempts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["teacher_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "question_attempt_id",
            name="uq_question_grading_review_decisions_attempt",
        ),
        sa.UniqueConstraint(
            "teacher_user_id",
            "request_id",
            name="uq_question_grading_review_decisions_teacher_request",
        ),
    )
    op.create_index(
        "ix_question_grading_review_decisions_course_id",
        "question_grading_review_decisions",
        ["course_id"],
    )
    op.create_index(
        "ix_question_grading_review_decisions_teacher_user_id",
        "question_grading_review_decisions",
        ["teacher_user_id"],
    )
    with op.batch_alter_table("wrong_book_entries") as batch_op:
        batch_op.drop_constraint(_OLD_WRONG_BOOK_UNIQUE, type_="unique")
        batch_op.create_unique_constraint(
            _WRONG_BOOK_UNIQUE,
            ["user_id", "course_id", "content_version_id", "question_source_id"],
        )


def downgrade() -> None:
    _prepare_safe_downgrade(op.get_bind())
    with op.batch_alter_table("wrong_book_entries") as batch_op:
        batch_op.drop_constraint(_WRONG_BOOK_UNIQUE, type_="unique")
        batch_op.create_unique_constraint(
            _OLD_WRONG_BOOK_UNIQUE,
            ["user_id", "content_version_id", "question_source_id"],
        )
    op.drop_index(
        "ix_question_grading_review_decisions_teacher_user_id",
        table_name="question_grading_review_decisions",
    )
    op.drop_index(
        "ix_question_grading_review_decisions_course_id",
        table_name="question_grading_review_decisions",
    )
    op.drop_table("question_grading_review_decisions")
