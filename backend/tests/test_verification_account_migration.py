import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]


def _migration(connection):
    path = ROOT / "backend/migrations/versions/d2e4f6a8b0c2_bind_verification_account.py"
    spec = importlib.util.spec_from_file_location("verification_account_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = Operations(MigrationContext.configure(connection))
    return module


def _old_schema(connection):
    connection.execute(text("CREATE TABLE users(id varchar(36) PRIMARY KEY,email varchar(255))"))
    connection.execute(
        text(
            "CREATE TABLE email_verification_codes(id varchar(36) PRIMARY KEY,"
            "email varchar(255),purpose varchar(40))"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE data_deletion_requests(id varchar(36) PRIMARY KEY,"
            "user_id varchar(36),status varchar(32))"
        )
    )


@pytest.mark.parametrize("postgres", [False, True])
def test_verification_migration_backfills_account_without_binding_unregistered_email(
    tmp_path, postgres
):
    url = (
        os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
        if postgres
        else f"sqlite+pysqlite:///{tmp_path / 'migration.db'}"
    )
    if url is None:
        pytest.skip("owned PostgreSQL fixture required")
    engine = create_engine(url)
    with engine.connect() as connection, connection.begin():
        if postgres:
            schema = "verification_" + uuid4().hex
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        else:
            connection.execute(text("PRAGMA foreign_keys=ON"))
        _old_schema(connection)
        connection.execute(
            text("INSERT INTO users VALUES ('account','registered@example.invalid')")
        )
        connection.execute(
            text(
                "INSERT INTO email_verification_codes VALUES "
                "('old','REGISTERED@example.invalid','register'),"
                "('reset','registered@example.invalid','password_reset'),"
                "('unregistered','new@example.invalid','register')"
            )
        )
        migration = _migration(connection)
        migration.upgrade()
        assert dict(
            connection.execute(text("SELECT id,user_id FROM email_verification_codes")).all()
        ) == {
            "old": "account",
            "reset": "account",
            "unregistered": None,
        }
        with pytest.raises(RuntimeError, match="binding_downgrade_unsafe"):
            migration.downgrade()
        connection.execute(text("DELETE FROM users WHERE id='account'"))
        assert connection.execute(
            text("SELECT id FROM email_verification_codes")
        ).scalars().all() == ["unregistered"]
        if postgres:
            connection.rollback()
    engine.dispose()


def test_migration_blocks_missing_pending_erasure_subject(tmp_path):
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'missing.db'}")
    with engine.begin() as connection:
        _old_schema(connection)
        connection.execute(
            text("INSERT INTO data_deletion_requests VALUES ('request','missing','pending')")
        )
        with pytest.raises(RuntimeError, match="reconciliation_required"):
            _migration(connection).upgrade()
        assert [
            r[1] for r in connection.execute(text("PRAGMA table_info(email_verification_codes)"))
        ] == ["id", "email", "purpose"]
    engine.dispose()


def test_full_postgres_chain_and_empty_binding_downgrade_restore_identity_functions(monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.engine import make_url

    from os_agent_system.core import config as config_module
    from os_agent_system.core.config import Settings

    raw = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if raw is None:
        pytest.skip("owned PostgreSQL fixture required")
    url = make_url(raw)
    if not str(url.query.get("host", "")).startswith("/tmp/os-fix-pg-"):
        pytest.skip("requires fresh owned os-fix-pg fixture")
    name = "fix_migration_" + uuid4().hex[:12]
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as db:
        db.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    target = url.set(database=name)
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=target.render_as_string(),
        model_provider="disabled",
    )
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    migration = Config(str(ROOT / "backend/alembic.ini"))
    migration.set_main_option("script_location", str(ROOT / "backend/migrations"))
    command.upgrade(migration, "head")
    engine = create_engine(target)
    with engine.connect() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "d2e4f6a8b0c2"
    command.downgrade(migration, "c9d4e8a1f2b4")
    with engine.begin() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "c9d4e8a1f2b4"
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_name='email_verification_codes' AND column_name='user_id'"
                )
            )
            == 0
        )
        course_id = str(uuid4())
        db.execute(
            text(
                "INSERT INTO courses(id,code,title,status,created_at) "
                "VALUES(:id,'MIGRATION-FIXTURE','Synthetic','active',now())"
            ),
            {"id": course_id},
        )
        email = "migration@example.invalid"
        request = str(uuid4())
        code = db.execute(
            text(
                "SELECT * FROM identity_api.prepare_registration_code("
                ":email,:digest,15::smallint,:request)"
            ),
            {"email": email, "digest": "d" * 64, "request": request},
        ).one()
        db.execute(
            text(
                "SELECT * FROM identity_api.finalize_registration_code_delivery("
                ":id,'sent',:request)"
            ),
            {"id": code.code_id, "request": request},
        )
        result = db.execute(
            text(
                "SELECT * FROM identity_api.register_student("
                ":email,:digest,:password,'MIGRATION-FIXTURE',:token,60::smallint,:request)"
            ),
            {
                "email": email,
                "digest": "d" * 64,
                "request": request,
                "token": "c" * 64,
                "password": "scrypt$131072$8$1$" + "a" * 32 + "$" + "b" * 64,
            },
        ).one()
        assert result[0] == "ok"
    engine.dispose()
