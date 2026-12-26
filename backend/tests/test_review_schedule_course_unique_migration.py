from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/e2b4c6d8f0a1_scope_review_schedules_by_course.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "review_schedule_course_unique_migration",
        MIGRATION_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _review_schedules_table(connection: Connection) -> None:
    connection.execute(
        text(
            "CREATE TABLE review_schedules ("
            "user_id TEXT NOT NULL, "
            "course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, "
            "knowledge_point_source_id TEXT NOT NULL"
            ")"
        )
    )


def test_review_schedule_downgrade_rejects_cross_course_collisions(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _review_schedules_table(connection)
        connection.execute(
            text(
                "INSERT INTO review_schedules "
                "(user_id, course_id, content_version_id, "
                "knowledge_point_source_id) VALUES "
                "('student-1', 'course-1', 'version-1', 'KP-01-001'), "
                "('student-1', 'course-2', 'version-1', 'KP-01-001')"
            )
        )

        with pytest.raises(
            RuntimeError,
            match="review_schedule_course_downgrade_conflict",
        ):
            migration._require_downgrade_without_course_collisions(connection)
