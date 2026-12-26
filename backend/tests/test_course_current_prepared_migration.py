from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/b6d8f0a2c4e7_prepared_course_current_release.py"
)
EXAM_408_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/c7e9a1b3d5f0_exam408_prepared_release.py"
)


def _migration(path: Path = MIGRATION_PATH):
    spec = importlib.util.spec_from_file_location("prepared_release_migration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(connection, migration, method: str) -> None:
    context = MigrationContext.configure(connection, opts={"transaction_per_migration": True})
    with context.begin_transaction(_per_migration=True):
        migration.op = Operations(context)
        getattr(migration, method)()


@pytest.fixture(params=["sqlite", "postgresql"])
def pre_upgrade(request):
    url = "sqlite://" if request.param == "sqlite" else os.environ.get(
        "OS_AGENT_RELEASE_MIGRATION_TEST_URL"
    )
    if not url:
        pytest.skip("explicit private PostgreSQL migration database required")
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()
        if request.param == "postgresql":
            assert str(engine.url.query.get("host", "")).startswith("/tmp/")
            assert connection.scalar(text("SHOW listen_addresses")) == ""
            assert connection.scalar(text(
                "SELECT count(*) FROM pg_tables WHERE schemaname='public'"
            )) == 0
        connection.exec_driver_sql("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE courses (id VARCHAR(36) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE content_versions (id VARCHAR(36) PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE course_path_content_bindings (id VARCHAR(36) PRIMARY KEY)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE release_consumptions (id VARCHAR(36) PRIMARY KEY)"
        )
        try:
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


def test_prepared_release_migration_roundtrip_is_sqlite_compatible(pre_upgrade) -> None:
    migration = _migration()
    _run(pre_upgrade, migration, "upgrade")
    columns = {
        column["name"]
        for column in inspect(pre_upgrade).get_columns("release_prepared_authorizations")
    }
    assert {"receipt_json", "receipt_sha256", "execute_request_id", "paired_prepared_id"} <= columns
    assert "prepared_authorization_id" in {
        column["name"] for column in inspect(pre_upgrade).get_columns("release_consumptions")
    }
    _run(pre_upgrade, migration, "downgrade")
    assert "release_prepared_authorizations" not in inspect(pre_upgrade).get_table_names()


def test_prepared_release_migration_downgrade_fails_closed_with_receipts(pre_upgrade) -> None:
    migration = _migration()
    _run(pre_upgrade, migration, "upgrade")
    pre_upgrade.execute(text("INSERT INTO courses(id) VALUES ('course')"))
    pre_upgrade.execute(
        text(
            "INSERT INTO release_prepared_authorizations "
            "(id,operation,release_id,course_id,workbook_sha256,assets_sha256,"
            "materialization_sha256,authorization_sha256,request_id,state,receipt_json,"
            "receipt_sha256,created_at) VALUES "
            "('prepared','disable_course_current','release','course',:sha,:sha,:sha,:sha,"
            "'request','prepared','{}',:sha,CURRENT_TIMESTAMP)"
        ),
        {"sha": "a" * 64},
    )
    with pytest.raises(RuntimeError, match="prepared_course_current_downgrade_unsafe"):
        _run(pre_upgrade, migration, "downgrade")


def test_exam_408_prepared_release_migration_allows_only_safe_downgrade(pre_upgrade) -> None:
    _run(pre_upgrade, _migration(), "upgrade")
    migration = _migration(EXAM_408_MIGRATION_PATH)
    _run(pre_upgrade, migration, "upgrade")
    pre_upgrade.execute(text("INSERT INTO courses(id) VALUES ('course')"))
    pre_upgrade.execute(
        text(
            "INSERT INTO release_prepared_authorizations "
            "(id,operation,release_id,course_id,workbook_sha256,assets_sha256,"
            "materialization_sha256,authorization_sha256,request_id,state,receipt_json,"
            "receipt_sha256,created_at) VALUES "
            "('exam-prepared','publish_exam_408','exam-release','course',:sha,:sha,:sha,"
            ":sha,'request','prepared','{}',:sha,CURRENT_TIMESTAMP)"
        ),
        {"sha": "b" * 64},
    )
    with pytest.raises(RuntimeError, match="exam408_prepared_release_downgrade_unsafe"):
        _run(pre_upgrade, migration, "downgrade")
