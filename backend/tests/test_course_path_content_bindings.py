from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    User,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/e8f1a3c5d7b9_add_course_path_content_bindings.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location("course_path_binding_migration", MIGRATION_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _content_version(*, suffix: str) -> ContentVersion:
    return ContentVersion(
        label=f"wangdao-{suffix}",
        workbook_sha256=suffix * 64,
        assets_sha256=suffix.upper() * 64,
        source_workbook=f"/fixture/{suffix}.xlsx",
        source_assets=f"/fixture/{suffix}-assets",
        status="approved",
        validation_status="ready",
        teacher_approved=True,
    )


def test_exam_408_binding_persists_auditable_fields(database: Database) -> None:
    bound_at = datetime(2026, 8, 28, 9, 30, tzinfo=UTC)
    with database.session_factory.begin() as session:
        course = Course(code="OS-WD-BIND", title="王道 408")
        version = _content_version(suffix="a")
        actor = User(external_subject="teacher:wangdao-binding")
        session.add_all([course, version, actor])
        session.flush()
        binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="exam_408",
            content_version_id=version.id,
            status="active",
            bound_at=bound_at,
            bound_by_user_id=actor.id,
        )
        session.add(binding)
        session.flush()
        binding_id = binding.id

    with database.session_factory() as session:
        persisted = session.get(CoursePathContentBinding, binding_id)
        assert persisted is not None
        assert persisted.path_type == "exam_408"
        assert persisted.status == "active"
        assert persisted.course_id == course.id
        assert persisted.content_version_id == version.id
        assert persisted.bound_by_user_id == actor.id
        assert persisted.bound_at.replace(tzinfo=UTC) == bound_at


@pytest.mark.parametrize(
    ("path_type", "status"),
    [
        ("beginner", "active"),
        ("final_review", "active"),
        ("exam_408", "published"),
    ],
)
def test_binding_rejects_unsupported_path_or_status(
    database: Database,
    path_type: str,
    status: str,
) -> None:
    with database.session_factory() as session:
        course = Course(code=f"OS-WD-{path_type}-{status}", title="王道 408")
        version = _content_version(suffix="b")
        session.add_all([course, version])
        session.flush()
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type=path_type,
                content_version_id=version.id,
                status=status,
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_course_has_only_one_active_exam_408_binding(database: Database) -> None:
    with database.session_factory() as session:
        course = Course(code="OS-WD-ONE-ACTIVE", title="王道 408")
        first = _content_version(suffix="c")
        second = _content_version(suffix="d")
        session.add_all([course, first, second])
        session.flush()
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="exam_408",
                content_version_id=first.id,
                status="active",
            )
        )
        session.commit()
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="exam_408",
                content_version_id=second.id,
                status="active",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_retired_binding_can_coexist_with_one_active_binding(database: Database) -> None:
    with database.session_factory.begin() as session:
        course = Course(code="OS-WD-HISTORY", title="王道 408")
        old = _content_version(suffix="e")
        current = _content_version(suffix="f")
        session.add_all([course, old, current])
        session.flush()
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="exam_408",
                    content_version_id=old.id,
                    status="retired",
                ),
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="exam_408",
                    content_version_id=current.id,
                    status="active",
                ),
            ]
        )


def test_binding_rejects_missing_course_or_content_version(database: Database) -> None:
    with database.session_factory() as session:
        session.add(
            CoursePathContentBinding(
                course_id="missing-course",
                path_type="exam_408",
                content_version_id="missing-version",
                status="draft",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_migration_upgrade_and_downgrade_enforce_binding_contract(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE courses (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE content_versions (id TEXT PRIMARY KEY)"))
        migration.op = Operations(MigrationContext.configure(connection))

        migration.upgrade()

        schema = inspect(connection)
        assert "course_path_content_bindings" in schema.get_table_names()
        column_names = {
            column["name"]
            for column in schema.get_columns("course_path_content_bindings")
        }
        assert column_names == {
            "id",
            "course_id",
            "path_type",
            "content_version_id",
            "status",
            "bound_at",
            "bound_by_user_id",
        }
        connection.execute(text("INSERT INTO courses (id) VALUES ('course-1')"))
        connection.execute(
            text("INSERT INTO content_versions (id) VALUES ('version-1'), ('version-2')")
        )
        connection.execute(
            text(
                "INSERT INTO course_path_content_bindings "
                "(id, course_id, path_type, content_version_id, status, bound_at) "
                "VALUES ('binding-1', 'course-1', 'exam_408', 'version-1', "
                "'active', '2026-08-28T09:30:00Z')"
            )
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO course_path_content_bindings "
                    "(id, course_id, path_type, content_version_id, status, bound_at) "
                    "VALUES ('binding-2', 'course-1', 'exam_408', 'version-2', "
                    "'active', '2026-08-28T09:31:00Z')"
                )
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO course_path_content_bindings "
                    "(id, course_id, path_type, content_version_id, status, bound_at) "
                    "VALUES ('binding-3', 'course-1', 'beginner', 'version-2', "
                    "'draft', '2026-08-28T09:32:00Z')"
                )
            )

        migration.downgrade()

        assert "course_path_content_bindings" not in inspect(connection).get_table_names()


def test_migration_identifiers_fit_postgresql_limit() -> None:
    migration = _migration_module()

    class CapturingOperations:
        def __init__(self) -> None:
            self.names: list[str] = []

        def create_table(self, table_name: str, *elements: object) -> None:
            self.names.append(table_name)
            self.names.extend(
                str(name)
                for element in elements
                if (name := getattr(element, "name", None)) is not None
            )

        def create_index(
            self,
            index_name: str,
            table_name: str,
            columns: list[str],
            **kwargs: object,
        ) -> None:
            del table_name, columns, kwargs
            self.names.append(index_name)

    operations = CapturingOperations()
    migration.op = operations
    migration.upgrade()

    assert operations.names
    assert all(len(name) <= 63 for name in operations.names), operations.names
