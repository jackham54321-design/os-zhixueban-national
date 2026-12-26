from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/b7c2d9e4f6a1_scope_stage_attempts_by_course.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "stage_attempt_course_migration",
        MIGRATION_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stage_attempts_table(connection: Connection) -> None:
    connection.execute(
        text(
            "CREATE TABLE stage_attempts ("
            "user_id TEXT NOT NULL, "
            "course_id TEXT, "
            "content_version_id TEXT NOT NULL, "
            "stage_source_id TEXT NOT NULL, "
            "attempt_number INTEGER NOT NULL"
            ")"
        )
    )


def test_stage_attempt_course_migration_rejects_unresolved_course_backfill(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _stage_attempts_table(connection)
        connection.execute(
            text(
                "INSERT INTO stage_attempts "
                "(user_id, course_id, content_version_id, stage_source_id, attempt_number) "
                "VALUES ('student-1', NULL, 'version-1', 'STG-01-1', 1)"
            )
        )

        with pytest.raises(RuntimeError, match="stage_attempt_course_backfill_incomplete"):
            migration._require_complete_course_backfill(connection)


def test_stage_attempt_course_migration_rejects_lossy_downgrade(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _stage_attempts_table(connection)
        connection.execute(
            text(
                "INSERT INTO stage_attempts "
                "(user_id, course_id, content_version_id, stage_source_id, attempt_number) "
                "VALUES "
                "('student-1', 'course-1', 'version-1', 'STG-01-1', 1), "
                "('student-1', 'course-2', 'version-1', 'STG-01-1', 1)"
            )
        )

        migration._require_complete_course_backfill(connection)
        with pytest.raises(
            RuntimeError,
            match="stage_attempt_course_budget_downgrade_conflict",
        ):
            migration._require_downgrade_without_course_collisions(connection)
