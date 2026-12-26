from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/d1f4a6b8c0e2_scope_stage_attempts_by_path.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "stage_attempt_path_migration",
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
            "course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, "
            "path_type TEXT, "
            "stage_source_id TEXT NOT NULL, "
            "attempt_number INTEGER NOT NULL"
            ")"
        )
    )


def test_stage_attempt_path_migration_rejects_unresolved_path_backfill(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _stage_attempts_table(connection)
        connection.execute(
            text(
                "INSERT INTO stage_attempts "
                "(user_id, course_id, content_version_id, path_type, "
                "stage_source_id, attempt_number) "
                "VALUES ('student-1', 'course-1', 'version-1', NULL, "
                "'STG-01-1', 1)"
            )
        )

        with pytest.raises(RuntimeError, match="stage_attempt_path_backfill_incomplete"):
            migration._require_complete_path_backfill(connection)


def test_stage_attempt_path_migration_rejects_lossy_downgrade(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _stage_attempts_table(connection)
        connection.execute(
            text(
                "INSERT INTO stage_attempts "
                "(user_id, course_id, content_version_id, path_type, "
                "stage_source_id, attempt_number) "
                "VALUES "
                "('student-1', 'course-1', 'version-1', 'beginner', "
                "'STG-01-1', 1), "
                "('student-1', 'course-1', 'version-1', 'exam_408', "
                "'STG-01-1', 1)"
            )
        )

        migration._require_complete_path_backfill(connection)
        with pytest.raises(
            RuntimeError,
            match="stage_attempt_path_budget_downgrade_conflict",
        ):
            migration._require_downgrade_without_path_collisions(connection)
