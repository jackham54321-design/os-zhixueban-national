"""add native 408 practice records and grounded feedback links

Revision ID: c9d4e8a1f2b4
Revises: c9d4e8a1f2b3
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d4e8a1f2b4"
down_revision: str | None = "c9d4e8a1f2b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exam_practice_attempts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("course_id", sa.String(36), nullable=False),
        sa.Column("content_version_id", sa.String(36), nullable=False),
        sa.Column("binding_id", sa.String(36), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("topic", sa.String(255), nullable=True),
        sa.Column("question_source_ids", sa.JSON(), nullable=False),
        sa.Column("selector_snapshot", sa.JSON(), nullable=False),
        sa.Column("answer_drafts", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("last_submission_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "mode IN ('year', 'topic', 'question')", name="ck_exam_practice_attempts_mode"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'submitted')", name="ck_exam_practice_attempts_status"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["binding_id"], ["course_path_content_bindings.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "user_id", name="uq_exam_practice_attempts_owner"),
    )
    op.create_index("ix_exam_practice_attempts_user_id", "exam_practice_attempts", ["user_id"])
    op.create_index("ix_exam_practice_attempts_course_id", "exam_practice_attempts", ["course_id"])
    op.create_index(
        "ix_exam_practice_attempts_content_version_id",
        "exam_practice_attempts",
        ["content_version_id"],
    )
    op.create_index(
        "ix_exam_practice_attempts_binding_id", "exam_practice_attempts", ["binding_id"]
    )
    op.create_index(
        "ix_exam_practice_attempts_last_submission_id",
        "exam_practice_attempts",
        ["last_submission_id"],
    )

    op.create_table(
        "exam_practice_draft_revisions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("attempt_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("changed_source_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["exam_practice_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attempt_id", "revision", name="uq_exam_practice_draft_revisions_attempt_revision"
        ),
    )
    op.create_index(
        "ix_exam_practice_draft_revisions_attempt_id",
        "exam_practice_draft_revisions",
        ["attempt_id"],
    )
    op.create_index(
        "ix_exam_practice_draft_revisions_user_id", "exam_practice_draft_revisions", ["user_id"]
    )

    op.create_table(
        "exam_practice_submissions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("attempt_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("course_id", sa.String(36), nullable=False),
        sa.Column("content_version_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("answers_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("previous_submission_id", sa.String(36), nullable=True),
        sa.Column("reference_viewed", sa.JSON(), nullable=False),
        sa.Column("ai_assisted", sa.Boolean(), nullable=False),
        sa.Column("self_reviews", sa.JSON(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["exam_practice_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["previous_submission_id"], ["exam_practice_submissions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attempt_id", "idempotency_key", name="uq_exam_practice_submissions_idempotency"
        ),
        sa.UniqueConstraint(
            "attempt_id",
            "revision",
            "fingerprint",
            name="uq_exam_practice_submissions_attempt_revision",
        ),
        sa.UniqueConstraint("id", "user_id", name="uq_exam_practice_submissions_owner"),
    )
    op.create_index(
        "ix_exam_practice_submissions_attempt_id", "exam_practice_submissions", ["attempt_id"]
    )
    op.create_index(
        "ix_exam_practice_submissions_user_id", "exam_practice_submissions", ["user_id"]
    )
    op.create_index(
        "ix_exam_practice_submissions_course_id", "exam_practice_submissions", ["course_id"]
    )
    op.create_index(
        "ix_exam_practice_submissions_content_version_id",
        "exam_practice_submissions",
        ["content_version_id"],
    )

    op.create_table(
        "exam_practice_review_items",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("course_id", sa.String(36), nullable=False),
        sa.Column("content_version_id", sa.String(36), nullable=False),
        sa.Column("question_source_id", sa.String(64), nullable=False),
        sa.Column("item_type", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("remediation_url", sa.Text(), nullable=True),
        sa.Column("previous_submission_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "item_type IN ('incorrect_mc', 'marked_comp')",
            name="ck_exam_practice_review_items_type",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'done')", name="ck_exam_practice_review_items_status"
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["exam_practice_submissions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "submission_id",
            "question_source_id",
            "item_type",
            name="uq_exam_practice_review_items_question",
        ),
    )
    for name, cols in (
        ("submission_id", "submission_id"),
        ("user_id", "user_id"),
        ("course_id", "course_id"),
        ("content_version_id", "content_version_id"),
        ("question_source_id", "question_source_id"),
    ):
        op.create_index(
            f"ix_exam_practice_review_items_{name}", "exam_practice_review_items", [cols]
        )
    with op.batch_alter_table("ai_interactions") as batch:
        batch.add_column(sa.Column("exam_submission_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("exam_submission_fingerprint", sa.String(64), nullable=True))
        batch.create_index("ix_ai_interactions_exam_submission_id", ["exam_submission_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "GRANT SELECT, INSERT ON exam_practice_attempts, "
            "exam_practice_draft_revisions, exam_practice_submissions, "
            "exam_practice_review_items TO os_agent_runtime"
        )
        op.execute(
            "GRANT UPDATE (answer_drafts, revision, status, last_submission_id, updated_at) "
            "ON exam_practice_attempts TO os_agent_runtime"
        )
        op.execute(
            "GRANT UPDATE (reference_viewed, ai_assisted, self_reviews) "
            "ON exam_practice_submissions TO os_agent_runtime"
        )
        op.execute(
            "GRANT UPDATE (status, reason) ON exam_practice_review_items TO os_agent_runtime"
        )
        op.execute(
            "GRANT SELECT (user_id) ON exam_practice_attempts, "
            "exam_practice_draft_revisions, exam_practice_submissions, "
            "exam_practice_review_items TO os_agent_privacy"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "REVOKE ALL ON exam_practice_attempts, exam_practice_draft_revisions, "
            "exam_practice_submissions, exam_practice_review_items "
            "FROM os_agent_runtime"
        )
    with op.batch_alter_table("ai_interactions") as batch:
        batch.drop_index("ix_ai_interactions_exam_submission_id")
        batch.drop_column("exam_submission_fingerprint")
        batch.drop_column("exam_submission_id")
    for name in (
        "question_source_id",
        "content_version_id",
        "course_id",
        "user_id",
        "submission_id",
    ):
        op.drop_index(
            f"ix_exam_practice_review_items_{name}", table_name="exam_practice_review_items"
        )
    op.drop_table("exam_practice_review_items")
    op.drop_index(
        "ix_exam_practice_submissions_content_version_id", table_name="exam_practice_submissions"
    )
    op.drop_index("ix_exam_practice_submissions_course_id", table_name="exam_practice_submissions")
    op.drop_index("ix_exam_practice_submissions_user_id", table_name="exam_practice_submissions")
    op.drop_index("ix_exam_practice_submissions_attempt_id", table_name="exam_practice_submissions")
    op.drop_table("exam_practice_submissions")
    op.drop_index(
        "ix_exam_practice_draft_revisions_user_id", table_name="exam_practice_draft_revisions"
    )
    op.drop_index(
        "ix_exam_practice_draft_revisions_attempt_id", table_name="exam_practice_draft_revisions"
    )
    op.drop_table("exam_practice_draft_revisions")
    for name in ("last_submission_id", "binding_id", "content_version_id", "course_id", "user_id"):
        op.drop_index(f"ix_exam_practice_attempts_{name}", table_name="exam_practice_attempts")
    op.drop_table("exam_practice_attempts")
