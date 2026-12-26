"""add course-current generations and review-QA authorizations

Revision ID: a5c7e9f1b3d4
Revises: c5e7f9a1b3d4
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "a5c7e9f1b3d4"
down_revision: str | None = "c5e7f9a1b3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOWNGRADE_UNSAFE = "course_current_generation_downgrade_unsafe"


@contextmanager
def _sqlite_foreign_key_batch(bind: sa.Connection) -> Iterator[None]:
    if bind.dialect.name != "sqlite":
        yield
        return
    with op.get_context().autocommit_block():
        bind.execute(sa.text("PRAGMA foreign_keys=OFF"))
    try:
        yield
    finally:
        with op.get_context().autocommit_block():
            bind.execute(sa.text("PRAGMA foreign_keys=ON"))


def _seed_course_current_baselines(bind: sa.Connection) -> list[tuple[str, str, str]]:
    courses = bind.execute(
        sa.text(
            "SELECT id, current_content_version_id FROM courses "
            "WHERE status = 'active' AND current_content_version_id IS NOT NULL"
        )
    ).mappings()
    bindings: list[tuple[str, str, str]] = []
    for course in courses:
        course_id = str(course["id"])
        content_version_id = str(course["current_content_version_id"])
        existing = bind.execute(
            sa.text(
                "SELECT id, content_version_id FROM course_path_content_bindings "
                "WHERE course_id = :course_id AND path_type = 'course_current' "
                "AND status = 'active'"
            ),
            {"course_id": course_id},
        ).mappings().first()
        if existing is not None:
            if existing["content_version_id"] != content_version_id:
                raise RuntimeError("course_current_baseline_pointer_conflict")
            bindings.append((course_id, content_version_id, str(existing["id"])))
            continue

        binding_id = str(uuid4())
        bind.execute(
            sa.text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES (:id, :course_id, 'course_current', :content_version_id, "
                "'active', CURRENT_TIMESTAMP)"
            ),
            {
                "id": binding_id,
                "course_id": course_id,
                "content_version_id": content_version_id,
            },
        )
        bindings.append((course_id, content_version_id, binding_id))
    return bindings


def _backfill_unambiguous_open_sessions(
    bind: sa.Connection,
    *,
    course_id: str,
    content_version_id: str,
    binding_id: str,
) -> None:
    path_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("learning_paths")
    }
    path_status_predicate = (
        "AND path.status = 'active' " if "status" in path_columns else ""
    )
    bind.execute(
        sa.text(
            "WITH path_evidence AS ("
            "SELECT session.id AS session_id, path.path_type AS path_type "
            "FROM learning_sessions AS session "
            "JOIN learning_paths AS path ON path.id = session.learning_path_id "
            "AND path.user_id = session.user_id "
            "AND path.course_id = session.course_id "
            "AND path.content_version_id = session.content_version_id "
            "WHERE path.path_type IN ('beginner', 'final_review') "
            f"{path_status_predicate}"
            "UNION "
            "SELECT attempt.session_id, attempt.path_type "
            "FROM stage_attempts AS attempt "
            "JOIN learning_sessions AS session ON session.id = attempt.session_id "
            "AND attempt.user_id = session.user_id "
            "AND attempt.course_id = session.course_id "
            "AND attempt.content_version_id = session.content_version_id "
            "WHERE attempt.path_type IN ('beginner', 'final_review')"
            "), eligible_sessions AS ("
            "SELECT session.id FROM learning_sessions AS session "
            "WHERE session.course_id = :course_id "
            "AND session.content_version_id = :content_version_id "
            "AND session.course_path_binding_id IS NULL "
            "AND session.status = 'active' AND session.ended_at IS NULL "
            "AND NOT EXISTS ("
            "SELECT 1 FROM learning_paths AS path "
            "WHERE path.id = session.learning_path_id "
            "AND ("
            "path.user_id != session.user_id "
            "OR path.course_id != session.course_id "
            "OR path.content_version_id != session.content_version_id "
            "OR path.path_type NOT IN ('beginner', 'final_review')"
            ")"
            ") "
            "AND NOT EXISTS ("
            "SELECT 1 FROM stage_attempts AS attempt "
            "WHERE attempt.session_id = session.id "
            "AND ("
            "attempt.user_id != session.user_id "
            "OR attempt.course_id != session.course_id "
            "OR attempt.content_version_id != session.content_version_id "
            "OR attempt.path_type NOT IN ('beginner', 'final_review')"
            ")"
            ") "
            "AND (SELECT COUNT(DISTINCT evidence.path_type) FROM path_evidence AS evidence "
            "WHERE evidence.session_id = session.id) = 1 "
            "AND NOT EXISTS ("
            "SELECT 1 FROM learning_paths AS path "
            "WHERE path.id = session.learning_path_id "
            "AND path.user_id = session.user_id "
            "AND path.course_id = session.course_id "
            "AND path.content_version_id = session.content_version_id "
            "AND path.path_type = 'exam_408'"
            ") "
            "AND NOT EXISTS ("
            "SELECT 1 FROM stage_attempts AS attempt "
            "WHERE attempt.session_id = session.id "
            "AND attempt.user_id = session.user_id "
            "AND attempt.course_id = session.course_id "
            "AND attempt.content_version_id = session.content_version_id "
            "AND attempt.path_type = 'exam_408'"
            ")"
            ") UPDATE learning_sessions SET course_path_binding_id = :binding_id "
            "WHERE id IN (SELECT id FROM eligible_sessions)"
        ),
        {
            "course_id": course_id,
            "content_version_id": content_version_id,
            "binding_id": binding_id,
        },
    )


def _backfill_stage_attempts_from_bound_sessions(bind: sa.Connection) -> None:
    bind.execute(
        sa.text(
            "UPDATE stage_attempts SET course_path_binding_id = ("
            "SELECT session.course_path_binding_id "
            "FROM learning_sessions AS session "
            "JOIN course_path_content_bindings AS binding "
            "ON binding.id = session.course_path_binding_id "
            "AND binding.course_id = session.course_id "
            "AND binding.content_version_id = session.content_version_id "
            "WHERE session.id = stage_attempts.session_id "
            "AND session.user_id = stage_attempts.user_id "
            "AND session.course_id = stage_attempts.course_id "
            "AND session.content_version_id = stage_attempts.content_version_id "
            "AND ("
            "(binding.path_type = 'exam_408' AND stage_attempts.path_type = 'exam_408') "
            "OR (binding.path_type = 'course_current' "
            "AND stage_attempts.path_type IN ('beginner', 'final_review'))"
            ")"
            ") WHERE course_path_binding_id IS NULL "
            "AND EXISTS ("
            "SELECT 1 FROM learning_sessions AS session "
            "JOIN course_path_content_bindings AS binding "
            "ON binding.id = session.course_path_binding_id "
            "AND binding.course_id = session.course_id "
            "AND binding.content_version_id = session.content_version_id "
            "WHERE session.id = stage_attempts.session_id "
            "AND session.user_id = stage_attempts.user_id "
            "AND session.course_id = stage_attempts.course_id "
            "AND session.content_version_id = stage_attempts.content_version_id "
            "AND ("
            "(binding.path_type = 'exam_408' AND stage_attempts.path_type = 'exam_408') "
            "OR (binding.path_type = 'course_current' "
            "AND stage_attempts.path_type IN ('beginner', 'final_review'))"
            ")"
            ")"
        )
    )


def _backfill_derived_state_from_bound_attempts(
    bind: sa.Connection,
    table_name: str,
) -> None:
    bind.execute(
        sa.text(
            f"UPDATE {table_name} SET course_path_binding_id = ("
            "SELECT stage.course_path_binding_id "
            "FROM question_attempts AS question "
            "JOIN stage_attempts AS stage ON stage.id = question.stage_attempt_id "
            "JOIN learning_sessions AS session ON session.id = question.session_id "
            "JOIN course_path_content_bindings AS binding "
            "ON binding.id = stage.course_path_binding_id "
            "AND binding.course_id = stage.course_id "
            "AND binding.content_version_id = stage.content_version_id "
            f"WHERE question.id = {table_name}.last_attempt_id "
            f"AND question.user_id = {table_name}.user_id "
            f"AND question.course_id = {table_name}.course_id "
            f"AND question.content_version_id = {table_name}.content_version_id "
            f"AND stage.user_id = {table_name}.user_id "
            f"AND stage.course_id = {table_name}.course_id "
            f"AND stage.content_version_id = {table_name}.content_version_id "
            "AND question.session_id = stage.session_id "
            "AND session.id = question.session_id "
            "AND session.user_id = stage.user_id "
            "AND session.course_id = stage.course_id "
            "AND session.content_version_id = stage.content_version_id "
            "AND session.course_path_binding_id = stage.course_path_binding_id"
            ") WHERE course_path_binding_id IS NULL "
            "AND last_attempt_id IS NOT NULL "
            "AND EXISTS ("
            "SELECT 1 FROM question_attempts AS question "
            "JOIN stage_attempts AS stage ON stage.id = question.stage_attempt_id "
            "JOIN learning_sessions AS session ON session.id = question.session_id "
            "JOIN course_path_content_bindings AS binding "
            "ON binding.id = stage.course_path_binding_id "
            "AND binding.course_id = stage.course_id "
            "AND binding.content_version_id = stage.content_version_id "
            f"WHERE question.id = {table_name}.last_attempt_id "
            f"AND question.user_id = {table_name}.user_id "
            f"AND question.course_id = {table_name}.course_id "
            f"AND question.content_version_id = {table_name}.content_version_id "
            f"AND stage.user_id = {table_name}.user_id "
            f"AND stage.course_id = {table_name}.course_id "
            f"AND stage.content_version_id = {table_name}.content_version_id "
            "AND question.session_id = stage.session_id "
            "AND session.id = question.session_id "
            "AND session.user_id = stage.user_id "
            "AND session.course_id = stage.course_id "
            "AND session.content_version_id = stage.content_version_id "
            "AND session.course_path_binding_id = stage.course_path_binding_id"
            ")"
        )
    )


def _backfill_unambiguous_learning_paths(
    bind: sa.Connection,
    *,
    course_id: str,
    content_version_id: str,
    binding_id: str,
) -> None:
    path_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("learning_paths")
    }
    status_predicate = "AND status = 'active' " if "status" in path_columns else ""
    bind.execute(
        sa.text(
            "UPDATE learning_paths SET course_path_binding_id = :binding_id "
            "WHERE course_id = :course_id "
            "AND content_version_id = :content_version_id "
            "AND path_type IN ('beginner', 'final_review') "
            f"{status_predicate}AND course_path_binding_id IS NULL"
        ),
        {
            "course_id": course_id,
            "content_version_id": content_version_id,
            "binding_id": binding_id,
        },
    )


def _has_transition_consumption(bind: sa.Connection) -> bool:
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if {
        "release_consumptions",
        "release_prepared_authorizations",
    } - tables:
        return False
    prepared_columns = {
        column["name"]
        for column in inspector.get_columns("release_prepared_authorizations")
    }
    consumption_columns = {
        column["name"] for column in inspector.get_columns("release_consumptions")
    }
    binding_columns = [
        column
        for column in (
            "expected_active_binding_id",
            "expected_draft_binding_id",
        )
        if column in prepared_columns
    ]
    if "id" not in prepared_columns or not binding_columns:
        return False
    if "prepared_authorization_id" not in consumption_columns:
        return False
    binding_predicate = " OR ".join(
        f"binding.id = prepared.{column}" for column in binding_columns
    )
    return bind.execute(
        sa.text(
            "SELECT 1 FROM release_consumptions AS consumption "
            "JOIN release_prepared_authorizations AS prepared "
            "ON prepared.id = consumption.prepared_authorization_id "
            "JOIN course_path_content_bindings AS binding "
            f"ON {binding_predicate} "
            "WHERE binding.path_type = 'course_current' LIMIT 1"
        )
    ).first() is not None


def _require_safe_downgrade(bind: sa.Connection) -> None:
    if bind.dialect.name == "postgresql":
        bind.execute(
            sa.text("LOCK TABLE course_path_content_bindings IN ACCESS EXCLUSIVE MODE")
        )
        bind.execute(
            sa.text("LOCK TABLE learning_sessions IN ACCESS EXCLUSIVE MODE")
        )
        tables = set(sa.inspect(bind).get_table_names())
        for table_name in (
            "learning_paths",
            "stage_attempts",
            "ai_interactions",
            "mastery_states",
            "wrong_book_entries",
            "review_schedules",
            "mastery_inheritance_reviews",
            "mastery_inheritance_review_dispositions",
            "mastery_inheritance_recheck_assignment_runs",
            "mastery_inheritance_recheck_assignments",
            "release_prepared_authorizations",
            "release_consumptions",
        ):
            if table_name in tables:
                bind.execute(
                    sa.text(f"LOCK TABLE {table_name} IN ACCESS EXCLUSIVE MODE")
                )
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    def has_bound_reference(table_name: str) -> bool:
        if table_name not in tables:
            return False
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "course_path_binding_id" not in columns:
            return False
        return bind.execute(
            sa.text(
                f"SELECT 1 FROM {table_name} AS referenced "
                "WHERE referenced.course_path_binding_id IS NOT NULL LIMIT 1"
            )
        ).first() is not None

    if (
        any(
            has_bound_reference(table_name)
            for table_name in (
                "learning_paths",
                "stage_attempts",
                "ai_interactions",
                "mastery_states",
                "wrong_book_entries",
                "review_schedules",
                "mastery_inheritance_reviews",
                "mastery_inheritance_review_dispositions",
                "mastery_inheritance_recheck_assignment_runs",
                "mastery_inheritance_recheck_assignments",
            )
        )
        or bind.execute(
            sa.text(
                "SELECT 1 FROM learning_sessions AS session "
                "JOIN course_path_content_bindings AS binding "
                "ON binding.id = session.course_path_binding_id "
                "WHERE binding.path_type = 'course_current' LIMIT 1"
            )
        ).first()
        is not None
        or _has_transition_consumption(bind)
    ):
        raise RuntimeError(_DOWNGRADE_UNSAFE)


def upgrade() -> None:
    bind = op.get_bind()
    with (
        _sqlite_foreign_key_batch(bind),
        op.batch_alter_table("course_path_content_bindings") as batch_op,
    ):
            batch_op.drop_constraint(
                "ck_course_path_content_bindings_exam_408_path",
                type_="check",
            )
            batch_op.create_check_constraint(
                "ck_course_path_content_bindings_supported_path",
                "path_type IN ('exam_408', 'course_current')",
            )
            batch_op.create_unique_constraint(
                "uq_course_path_content_bindings_scope",
                ["id", "course_id", "content_version_id"],
            )
    op.create_table(
        "content_review_qa_authorizations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("course_path_binding_id", sa.String(length=36), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("intended_delta_sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'revoked', 'expired')",
            name="ck_content_review_qa_authorizations_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_content_review_qa_authorizations_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name="fk_content_review_qa_authorizations_course",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["course_path_binding_id"],
            ["course_path_content_bindings.id"],
            name="fk_content_review_qa_authorizations_path_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            name="fk_content_review_qa_authorizations_content_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["course_path_binding_id", "course_id", "content_version_id"],
            [
                "course_path_content_bindings.id",
                "course_path_content_bindings.course_id",
                "course_path_content_bindings.content_version_id",
            ],
            name="fk_content_review_qa_authorizations_scope",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_content_review_qa_authorizations"),
    )
    op.create_index(
        "ix_content_review_qa_authorizations_user_id",
        "content_review_qa_authorizations",
        ["user_id"],
    )
    op.create_index(
        "ix_content_review_qa_authorizations_course_id",
        "content_review_qa_authorizations",
        ["course_id"],
    )
    op.create_index(
        "ix_content_review_qa_authorizations_course_path_binding_id",
        "content_review_qa_authorizations",
        ["course_path_binding_id"],
    )
    op.create_index(
        "ix_content_review_qa_authorizations_content_version_id",
        "content_review_qa_authorizations",
        ["content_version_id"],
    )
    op.create_index(
        "uq_content_review_qa_authorizations_active",
        "content_review_qa_authorizations",
        ["user_id", "course_path_binding_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )

    with _sqlite_foreign_key_batch(bind):
        with op.batch_alter_table("learning_paths") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_learning_paths_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            if any(
                constraint.get("name") == "uq_learning_paths_user_course_version_path"
                for constraint in sa.inspect(bind).get_unique_constraints("learning_paths")
            ):
                batch_op.drop_constraint(
                    "uq_learning_paths_user_course_version_path", type_="unique"
                )
        with op.batch_alter_table("stage_attempts") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_stage_attempts_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            if any(
                constraint.get("name") == "uq_stage_attempts_path_budget"
                for constraint in sa.inspect(bind).get_unique_constraints("stage_attempts")
            ):
                batch_op.drop_constraint("uq_stage_attempts_path_budget", type_="unique")
        with op.batch_alter_table("mastery_states") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_mastery_states_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.drop_constraint("uq_mastery_states_user_id", type_="unique")
        with op.batch_alter_table("wrong_book_entries") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_wrong_book_entries_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.drop_constraint(
                "uq_wrong_book_entries_user_course_content_question", type_="unique"
            )
        with op.batch_alter_table("review_schedules") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_review_schedules_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.drop_constraint("uq_review_schedules_course_point", type_="unique")
        with op.batch_alter_table("mastery_inheritance_reviews") as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "binding_chain_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
                        "ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.create_foreign_key(
                "fk_mir_review_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_unique_constraint(
                "uq_mir_review_chain_key",
                ["id", "binding_chain_key"],
            )
            batch_op.drop_constraint(
                "uq_mastery_inheritance_reviews_key",
                type_="unique",
            )
        with op.batch_alter_table(
            "mastery_inheritance_review_dispositions"
        ) as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "review_binding_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || review_id "
                        "ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "binding_chain_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
                        "ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.create_foreign_key(
                "fk_mird_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_mird_review_chain",
                "mastery_inheritance_reviews",
                ["review_id", "review_binding_key"],
                ["id", "binding_chain_key"],
                ondelete="CASCADE",
            )
            batch_op.create_unique_constraint(
                "uq_mird_chain_key",
                ["id", "binding_chain_key"],
            )
        with op.batch_alter_table(
            "mastery_inheritance_recheck_assignment_runs"
        ) as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "disposition_binding_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || "
                        "review_disposition_id ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "binding_chain_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
                        "ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.create_foreign_key(
                "fk_mira_runs_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_mira_run_disp_chain",
                "mastery_inheritance_review_dispositions",
                ["review_disposition_id", "disposition_binding_key"],
                ["id", "binding_chain_key"],
                ondelete="RESTRICT",
            )
            batch_op.create_unique_constraint(
                "uq_mira_run_chain_key",
                ["id", "binding_chain_key"],
            )
        with op.batch_alter_table(
            "mastery_inheritance_recheck_assignments"
        ) as batch_op:
            batch_op.add_column(
                sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "run_binding_key",
                    sa.String(length=38),
                    sa.Computed(
                        "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || "
                        "assignment_run_id ELSE 'b:' || course_path_binding_id END",
                        persisted=True,
                    ),
                    nullable=False,
                )
            )
            batch_op.create_foreign_key(
                "fk_mira_assignments_path_binding",
                "course_path_content_bindings",
                ["course_path_binding_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_mira_assignment_run_chain",
                "mastery_inheritance_recheck_assignment_runs",
                ["assignment_run_id", "run_binding_key"],
                ["id", "binding_chain_key"],
                ondelete="CASCADE",
            )
        if "ai_interactions" in sa.inspect(bind).get_table_names():
            with op.batch_alter_table("ai_interactions") as batch_op:
                batch_op.add_column(
                    sa.Column("course_path_binding_id", sa.String(length=36), nullable=True)
                )
                batch_op.create_foreign_key(
                    "fk_ai_interactions_path_binding",
                    "course_path_content_bindings",
                    ["course_path_binding_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )
                batch_op.create_index(
                    "ix_ai_interactions_course_path_binding_id",
                    ["course_path_binding_id"],
                )
    op.create_index(
        "uq_learning_paths_bound_generation",
        "learning_paths",
        ["user_id", "course_id", "course_path_binding_id", "path_type"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_learning_paths_unbound_legacy",
        "learning_paths",
        ["user_id", "course_id", "content_version_id", "path_type"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_learning_paths_course_path_binding_id",
        "learning_paths",
        ["course_path_binding_id"],
    )
    op.create_index(
        "uq_stage_attempts_bound_generation_budget",
        "stage_attempts",
        [
            "user_id", "course_id", "course_path_binding_id", "path_type",
            "stage_source_id", "attempt_number",
        ],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_stage_attempts_unbound_legacy_budget",
        "stage_attempts",
        [
            "user_id", "course_id", "content_version_id", "path_type",
            "stage_source_id", "attempt_number",
        ],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_stage_attempts_course_path_binding_id",
        "stage_attempts",
        ["course_path_binding_id"],
    )
    op.create_index(
        "uq_mastery_states_bound_generation",
        "mastery_states",
        ["user_id", "course_id", "course_path_binding_id", "knowledge_point_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_mastery_states_unbound_legacy",
        "mastery_states",
        ["user_id", "course_id", "content_version_id", "knowledge_point_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_mastery_states_course_path_binding_id",
        "mastery_states",
        ["course_path_binding_id"],
    )
    op.create_index(
        "uq_wrong_book_entries_bound_generation",
        "wrong_book_entries",
        ["user_id", "course_id", "course_path_binding_id", "question_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_wrong_book_entries_unbound_legacy",
        "wrong_book_entries",
        ["user_id", "course_id", "content_version_id", "question_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_wrong_book_entries_course_path_binding_id",
        "wrong_book_entries",
        ["course_path_binding_id"],
    )
    op.create_index(
        "uq_review_schedules_bound_generation",
        "review_schedules",
        ["user_id", "course_id", "course_path_binding_id", "knowledge_point_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_review_schedules_unbound_legacy",
        "review_schedules",
        ["user_id", "course_id", "content_version_id", "knowledge_point_source_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_review_schedules_course_path_binding_id",
        "review_schedules",
        ["course_path_binding_id"],
    )
    op.create_index(
        "ix_mir_reviews_course_path_binding_id",
        "mastery_inheritance_reviews",
        ["course_path_binding_id"],
    )
    op.create_index(
        "uq_mir_reviews_bound_generation_key",
        "mastery_inheritance_reviews",
        ["review_key", "course_path_binding_id"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NOT NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NOT NULL"),
    )
    op.create_index(
        "uq_mir_reviews_unbound_legacy_key",
        "mastery_inheritance_reviews",
        ["review_key"],
        unique=True,
        postgresql_where=sa.text("course_path_binding_id IS NULL"),
        sqlite_where=sa.text("course_path_binding_id IS NULL"),
    )
    op.create_index(
        "ix_mird_course_path_binding_id",
        "mastery_inheritance_review_dispositions",
        ["course_path_binding_id"],
    )
    op.create_index(
        "ix_mira_runs_course_path_binding_id",
        "mastery_inheritance_recheck_assignment_runs",
        ["course_path_binding_id"],
    )
    op.create_index(
        "ix_mira_assignments_course_path_binding_id",
        "mastery_inheritance_recheck_assignments",
        ["course_path_binding_id"],
    )

    for course_id, content_version_id, binding_id in _seed_course_current_baselines(bind):
        _backfill_unambiguous_learning_paths(
            bind,
            course_id=course_id,
            content_version_id=content_version_id,
            binding_id=binding_id,
        )
        _backfill_unambiguous_open_sessions(
            bind,
            course_id=course_id,
            content_version_id=content_version_id,
            binding_id=binding_id,
        )
    _backfill_stage_attempts_from_bound_sessions(bind)
    _backfill_derived_state_from_bound_attempts(bind, "mastery_states")
    _backfill_derived_state_from_bound_attempts(bind, "wrong_book_entries")


def downgrade() -> None:
    bind = op.get_bind()
    _require_safe_downgrade(bind)
    op.drop_index("ix_learning_paths_course_path_binding_id", table_name="learning_paths")
    op.drop_index("uq_learning_paths_unbound_legacy", table_name="learning_paths")
    op.drop_index("uq_learning_paths_bound_generation", table_name="learning_paths")
    op.drop_index("ix_stage_attempts_course_path_binding_id", table_name="stage_attempts")
    op.drop_index("uq_stage_attempts_unbound_legacy_budget", table_name="stage_attempts")
    op.drop_index("uq_stage_attempts_bound_generation_budget", table_name="stage_attempts")
    op.drop_index(
        "ix_mastery_states_course_path_binding_id", table_name="mastery_states"
    )
    op.drop_index("uq_mastery_states_unbound_legacy", table_name="mastery_states")
    op.drop_index("uq_mastery_states_bound_generation", table_name="mastery_states")
    op.drop_index(
        "ix_wrong_book_entries_course_path_binding_id", table_name="wrong_book_entries"
    )
    op.drop_index(
        "uq_wrong_book_entries_unbound_legacy", table_name="wrong_book_entries"
    )
    op.drop_index(
        "uq_wrong_book_entries_bound_generation", table_name="wrong_book_entries"
    )
    op.drop_index(
        "ix_review_schedules_course_path_binding_id", table_name="review_schedules"
    )
    op.drop_index("uq_review_schedules_unbound_legacy", table_name="review_schedules")
    op.drop_index("uq_review_schedules_bound_generation", table_name="review_schedules")
    op.drop_index(
        "ix_mir_reviews_course_path_binding_id",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "uq_mir_reviews_bound_generation_key",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "uq_mir_reviews_unbound_legacy_key",
        table_name="mastery_inheritance_reviews",
    )
    op.drop_index(
        "ix_mird_course_path_binding_id",
        table_name="mastery_inheritance_review_dispositions",
    )
    op.drop_index(
        "ix_mira_runs_course_path_binding_id",
        table_name="mastery_inheritance_recheck_assignment_runs",
    )
    op.drop_index(
        "ix_mira_assignments_course_path_binding_id",
        table_name="mastery_inheritance_recheck_assignments",
    )
    with _sqlite_foreign_key_batch(bind):
        if "ai_interactions" in sa.inspect(bind).get_table_names():
            with op.batch_alter_table("ai_interactions") as batch_op:
                batch_op.drop_index("ix_ai_interactions_course_path_binding_id")
                batch_op.drop_constraint("fk_ai_interactions_path_binding", type_="foreignkey")
                batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("learning_paths") as batch_op:
            batch_op.create_unique_constraint(
                "uq_learning_paths_user_course_version_path",
                ["user_id", "course_id", "content_version_id", "path_type"],
            )
            batch_op.drop_constraint("fk_learning_paths_path_binding", type_="foreignkey")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("stage_attempts") as batch_op:
            batch_op.create_unique_constraint(
                "uq_stage_attempts_path_budget",
                [
                    "user_id", "course_id", "content_version_id", "path_type",
                    "stage_source_id", "attempt_number",
                ],
            )
            batch_op.drop_constraint("fk_stage_attempts_path_binding", type_="foreignkey")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("mastery_states") as batch_op:
            batch_op.create_unique_constraint(
                "uq_mastery_states_user_id",
                ["user_id", "course_id", "content_version_id", "knowledge_point_source_id"],
            )
            batch_op.drop_constraint("fk_mastery_states_path_binding", type_="foreignkey")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("wrong_book_entries") as batch_op:
            batch_op.create_unique_constraint(
                "uq_wrong_book_entries_user_course_content_question",
                ["user_id", "course_id", "content_version_id", "question_source_id"],
            )
            batch_op.drop_constraint(
                "fk_wrong_book_entries_path_binding", type_="foreignkey"
            )
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("review_schedules") as batch_op:
            batch_op.create_unique_constraint(
                "uq_review_schedules_course_point",
                ["user_id", "course_id", "content_version_id", "knowledge_point_source_id"],
            )
            batch_op.drop_constraint("fk_review_schedules_path_binding", type_="foreignkey")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table(
            "mastery_inheritance_recheck_assignments"
        ) as batch_op:
            batch_op.drop_constraint("fk_mira_assignment_run_chain", type_="foreignkey")
            batch_op.drop_constraint("fk_mira_assignments_path_binding", type_="foreignkey")
            batch_op.drop_column("run_binding_key")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table(
            "mastery_inheritance_recheck_assignment_runs"
        ) as batch_op:
            batch_op.drop_constraint("fk_mira_run_disp_chain", type_="foreignkey")
            batch_op.drop_constraint("uq_mira_run_chain_key", type_="unique")
            batch_op.drop_constraint("fk_mira_runs_path_binding", type_="foreignkey")
            batch_op.drop_column("disposition_binding_key")
            batch_op.drop_column("binding_chain_key")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table(
            "mastery_inheritance_review_dispositions"
        ) as batch_op:
            batch_op.drop_constraint("fk_mird_review_chain", type_="foreignkey")
            batch_op.drop_constraint("uq_mird_chain_key", type_="unique")
            batch_op.drop_constraint("fk_mird_path_binding", type_="foreignkey")
            batch_op.drop_column("review_binding_key")
            batch_op.drop_column("binding_chain_key")
            batch_op.drop_column("course_path_binding_id")
        with op.batch_alter_table("mastery_inheritance_reviews") as batch_op:
            batch_op.create_unique_constraint(
                "uq_mastery_inheritance_reviews_key",
                ["review_key"],
            )
            batch_op.drop_constraint("uq_mir_review_chain_key", type_="unique")
            batch_op.drop_constraint("fk_mir_review_path_binding", type_="foreignkey")
            batch_op.drop_column("binding_chain_key")
            batch_op.drop_column("course_path_binding_id")
    op.drop_index(
        "uq_content_review_qa_authorizations_active",
        table_name="content_review_qa_authorizations",
    )
    op.drop_index(
        "ix_content_review_qa_authorizations_content_version_id",
        table_name="content_review_qa_authorizations",
    )
    op.drop_index(
        "ix_content_review_qa_authorizations_course_path_binding_id",
        table_name="content_review_qa_authorizations",
    )
    op.drop_index(
        "ix_content_review_qa_authorizations_course_id",
        table_name="content_review_qa_authorizations",
    )
    op.drop_index(
        "ix_content_review_qa_authorizations_user_id",
        table_name="content_review_qa_authorizations",
    )
    op.drop_table("content_review_qa_authorizations")
    bind.execute(
        sa.text(
            "DELETE FROM course_path_content_bindings "
            "WHERE path_type = 'course_current'"
        )
    )
    with (
        _sqlite_foreign_key_batch(bind),
        op.batch_alter_table("course_path_content_bindings") as batch_op,
    ):
            batch_op.drop_constraint(
                "uq_course_path_content_bindings_scope",
                type_="unique",
            )
            batch_op.drop_constraint(
                "ck_course_path_content_bindings_supported_path",
                type_="check",
            )
            batch_op.create_check_constraint(
                "ck_course_path_content_bindings_exam_408_path",
                "path_type = 'exam_408'",
            )
