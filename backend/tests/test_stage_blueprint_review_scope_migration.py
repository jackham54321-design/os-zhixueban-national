from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from os_agent_system.modules.content.models import StageBlueprint

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/e1b3d5f7a9c2_stage_blueprint_review_scope.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "stage_blueprint_review_scope_migration",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_review_scope_migration_extends_current_development_head() -> None:
    migration = _migration_module()

    assert migration.revision == "e1b3d5f7a9c2"
    assert migration.down_revision == "d8f0a2c4e6b8"
    column = StageBlueprint.__table__.c.review_knowledge_point_source_ids
    assert column.nullable is False


def test_review_scope_upgrade_is_backfilled_and_nonempty_downgrade_fails_closed(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE stage_blueprints (id TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO stage_blueprints (id) VALUES ('TB-1')"))
        migration.op = Operations(MigrationContext.configure(connection))

        migration.upgrade()

        columns = {row["name"]: row for row in inspect(connection).get_columns("stage_blueprints")}
        assert columns["review_knowledge_point_source_ids"]["nullable"] is False
        assert connection.scalar(
            text(
                "SELECT review_knowledge_point_source_ids "
                "FROM stage_blueprints WHERE id = 'TB-1'"
            )
        ) == "[]"
        connection.execute(
            text(
                "UPDATE stage_blueprints "
                "SET review_knowledge_point_source_ids = '[\"KP-01-001\"]' "
                "WHERE id = 'TB-1'"
            )
        )

        with pytest.raises(
            RuntimeError,
            match="stage_blueprint_review_scope_downgrade_unsafe",
        ):
            migration.downgrade()


def test_review_scope_downgrade_accepts_only_empty_arrays(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE stage_blueprints (id TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO stage_blueprints (id) VALUES ('TB-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        migration.downgrade()

        columns = {
            row["name"] for row in inspect(connection).get_columns("stage_blueprints")
        }
        assert "review_knowledge_point_source_ids" not in columns


@pytest.mark.parametrize("malformed", ["{}", '"KP-01-001"', "null", "1"])
def test_review_scope_downgrade_rejects_non_array_json(
    sqlite_engine: Engine,
    malformed: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE stage_blueprints (id TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO stage_blueprints (id) VALUES ('TB-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(
            text(
                "UPDATE stage_blueprints "
                "SET review_knowledge_point_source_ids = :malformed "
                "WHERE id = 'TB-1'"
            ),
            {"malformed": malformed},
        )

        with pytest.raises(
            RuntimeError,
            match="stage_blueprint_review_scope_downgrade_unsafe",
        ):
            migration.downgrade()
