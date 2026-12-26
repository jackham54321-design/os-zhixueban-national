from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/c9d4e8a1f2b4_exam_408_native_training.py"
    )
    spec = importlib.util.spec_from_file_location("exam_training_migration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_additive_migration_preserves_prior_ai_record_and_adds_tables(tmp_path: Path) -> None:
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'migration.sqlite'}")
    with engine.begin() as connection:
        for table in ("users", "courses", "content_versions", "course_path_content_bindings"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(
            sa.text("CREATE TABLE ai_interactions (id VARCHAR(36) PRIMARY KEY, output_text TEXT)")
        )
        connection.execute(sa.text("INSERT INTO ai_interactions VALUES ('old', 'retained')"))
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            _migration().upgrade()
        inspector = sa.inspect(connection)
        assert {
            f"exam_practice_{suffix}"
            for suffix in (
                "attempts",
                "draft_revisions",
                "submissions",
                "review_items",
            )
        } <= set(inspector.get_table_names())
        assert (
            connection.execute(
                sa.text("SELECT output_text FROM ai_interactions WHERE id='old'")
            ).scalar_one()
            == "retained"
        )
        assert {c["name"] for c in inspector.get_columns("ai_interactions")} >= {
            "exam_submission_id",
            "exam_submission_fingerprint",
        }
    engine.dispose()


def test_postgresql_migration_sql_contains_column_limited_runtime_grants() -> None:
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        _migration().upgrade()
    sql = output.getvalue()
    assert "CREATE TABLE exam_practice_submissions" in sql
    assert "GRANT UPDATE (reference_viewed, ai_assisted, self_reviews)" in sql
    assert "GRANT SELECT (user_id)" in sql and "TO os_agent_privacy" in sql
    assert "GRANT DELETE" not in sql
    assert "DROP TABLE" not in sql
