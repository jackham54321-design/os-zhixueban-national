from __future__ import annotations

import importlib.util
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import String, create_engine, insert, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Base
from os_agent_system.modules.identity.models import EmailVerificationCode

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/b6d8f0a2c4e6_identity_delivery_and_boundary.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "identity_delivery_boundary_migration",
        MIGRATION_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verification_codes_table(connection: Connection) -> None:
    connection.execute(
        text(
            "CREATE TABLE email_verification_codes ("
            "id TEXT PRIMARY KEY, "
            "delivery_status TEXT, "
            "used_at DATETIME"
            ")"
        )
    )


def _roles_table(connection: Connection) -> None:
    connection.execute(
        text(
            "CREATE TABLE roles ("
            "id VARCHAR(36) PRIMARY KEY, "
            "code VARCHAR(40) NOT NULL UNIQUE, "
            "name VARCHAR(80) NOT NULL"
            ")"
        )
    )


def test_email_verification_code_uses_pending_default_and_delivery_constraint(
    sqlite_engine: Engine,
) -> None:
    table = EmailVerificationCode.__table__
    delivery_status = table.c.delivery_status

    assert delivery_status.nullable is False
    assert isinstance(delivery_status.type, String)
    assert delivery_status.type.length == 16
    assert delivery_status.default is not None
    assert delivery_status.default.arg == "pending"
    assert {
        constraint.name for constraint in table.constraints if constraint.name is not None
    } >= {"ck_email_verification_codes_delivery_status"}

    table.create(sqlite_engine)
    now = datetime.now(UTC)
    with sqlite_engine.begin() as connection:
        connection.execute(
            insert(table).values(
                id="verification-1",
                email="student@example.com",
                purpose="register",
                code_digest="a" * 64,
                expires_at=now,
                created_at=now,
            )
        )
        assert connection.scalar(
            select(delivery_status).where(table.c.id == "verification-1")
        ) == "pending"
        with pytest.raises(IntegrityError):
            connection.execute(
                insert(table).values(
                    id="verification-2",
                    email="student2@example.com",
                    purpose="register",
                    code_digest="b" * 64,
                    expires_at=now,
                    created_at=now,
                    delivery_status="bounced",
                )
            )


def test_migration_invalidates_all_legacy_verification_codes(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    migrated_at = datetime(2026, 8, 29, 8, 0, tzinfo=UTC)
    prior_used_at = datetime(2026, 8, 28, 8, 0, tzinfo=UTC)

    with sqlite_engine.begin() as connection:
        _verification_codes_table(connection)
        connection.execute(
            text(
                "INSERT INTO email_verification_codes (id, delivery_status, used_at) "
                "VALUES "
                "('unused', NULL, NULL), "
                "('used', NULL, :prior_used_at)"
            ),
            {"prior_used_at": prior_used_at.isoformat()},
        )

        migration._invalidate_legacy_verification_codes(connection, migrated_at)

        rows = connection.execute(
            text(
                "SELECT id, delivery_status, used_at "
                "FROM email_verification_codes ORDER BY id"
            )
        ).all()

    assert rows[0].id == "unused"
    assert rows[0].delivery_status == "failed"
    assert datetime.fromisoformat(rows[0].used_at) == migrated_at
    assert rows[1].id == "used"
    assert rows[1].delivery_status == "failed"
    assert datetime.fromisoformat(rows[1].used_at) == prior_used_at


def test_migration_seeds_missing_roles_without_overwriting_existing_names(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _roles_table(connection)
        connection.execute(
            text("INSERT INTO roles (id, code, name) VALUES ('legacy-id', 'student', '旧名称')")
        )

        migration._seed_missing_roles(connection)
        migration._seed_missing_roles(connection)

        rows = connection.execute(
            text("SELECT id, code, name FROM roles ORDER BY code")
        ).all()

    assert [(row.code, row.name) for row in rows] == [
        ("admin", "管理员"),
        ("student", "旧名称"),
        ("teacher", "教师"),
    ]
    for row in rows:
        if row.code != "student":
            assert str(UUID(row.id)) == row.id


@pytest.mark.parametrize(
    ("delivery_status", "used_at"),
    [
        ("pending", datetime(2026, 8, 29, 8, 0, tzinfo=UTC)),
        ("sent", datetime(2026, 8, 29, 8, 0, tzinfo=UTC)),
        ("failed", None),
    ],
)
def test_migration_blocks_lossy_delivery_downgrade(
    sqlite_engine: Engine,
    delivery_status: str,
    used_at: datetime | None,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _verification_codes_table(connection)
        connection.execute(
            text(
                "INSERT INTO email_verification_codes (id, delivery_status, used_at) "
                "VALUES ('verification-1', :delivery_status, :used_at)"
            ),
            {
                "delivery_status": delivery_status,
                "used_at": used_at.isoformat() if used_at is not None else None,
            },
        )

        with pytest.raises(RuntimeError, match="identity_delivery_downgrade_unsafe"):
            migration._require_safe_delivery_downgrade(connection)


def test_migration_allows_only_legacy_shaped_delivery_downgrade(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _verification_codes_table(connection)
        connection.execute(
            text(
                "INSERT INTO email_verification_codes (id, delivery_status, used_at) "
                "VALUES ('verification-1', 'failed', :used_at)"
            ),
            {"used_at": datetime(2026, 8, 29, 8, 0, tzinfo=UTC).isoformat()},
        )

        migration._require_safe_delivery_downgrade(connection)


def test_migration_revision_chain_is_single_head_extension() -> None:
    migration = _migration_module()

    assert migration.revision == "b6d8f0a2c4e6"
    assert migration.down_revision == "a3c5e7f9b1d2"


def test_actual_postgresql_migration_preserves_delivery_boundary_contract() -> None:
    database_url = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if database_url is None:
        pytest.skip("OS_AGENT_POSTGRES_TEST_URL is required for PostgreSQL migration test")

    migration = _migration_module()
    engine = create_engine(database_url)
    schema_name = f"task1_identity_{uuid4().hex}"
    prior_used_at = datetime(2026, 8, 28, 8, 0, tzinfo=UTC)
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
                connection.execute(text(f'SET LOCAL search_path TO "{schema_name}"'))
                connection.execute(
                    text(
                        "CREATE TABLE roles ("
                        "id VARCHAR(36) PRIMARY KEY, "
                        "code VARCHAR(40) NOT NULL UNIQUE, "
                        "name VARCHAR(80) NOT NULL"
                        ")"
                    )
                )
                connection.execute(
                    text(
                        "CREATE TABLE email_verification_codes ("
                        "id VARCHAR(36) PRIMARY KEY, "
                        "used_at TIMESTAMP WITH TIME ZONE"
                        ")"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO roles (id, code, name) "
                        "VALUES ('legacy-id', 'student', '旧名称')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO email_verification_codes (id, used_at) "
                        "VALUES "
                        "('unused-1', NULL), "
                        "('unused-2', NULL), "
                        "('used-1', :prior_used_at)"
                    ),
                    {"prior_used_at": prior_used_at},
                )

                context = MigrationContext.configure(
                    connection,
                    opts={"target_metadata": Base.metadata},
                )
                with Operations.context(context):
                    migration.upgrade()

                delivery_rows = connection.execute(
                    text(
                        "SELECT id, delivery_status, used_at "
                        "FROM email_verification_codes ORDER BY id"
                    )
                ).mappings().all()
                assert [row["delivery_status"] for row in delivery_rows] == [
                    "failed",
                    "failed",
                    "failed",
                ]
                assert delivery_rows[0]["used_at"] == delivery_rows[1]["used_at"]
                assert delivery_rows[2]["used_at"] == prior_used_at

                column = connection.execute(
                    text(
                        "SELECT a.attnotnull, "
                        "format_type(a.atttypid, a.atttypmod) AS type_name, "
                        "pg_get_expr(d.adbin, d.adrelid) AS server_default "
                        "FROM pg_attribute AS a "
                        "JOIN pg_class AS c ON c.oid = a.attrelid "
                        "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
                        "LEFT JOIN pg_attrdef AS d "
                        "ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                        "WHERE n.nspname = :schema_name "
                        "AND c.relname = 'email_verification_codes' "
                        "AND a.attname = 'delivery_status'"
                    ),
                    {"schema_name": schema_name},
                ).mappings().one()
                assert column["attnotnull"] is True
                assert column["type_name"] == "character varying(16)"
                assert column["server_default"] is None

                checks = connection.execute(
                    text(
                        "SELECT con.conname, pg_get_constraintdef(con.oid) AS definition "
                        "FROM pg_constraint AS con "
                        "JOIN pg_class AS c ON c.oid = con.conrelid "
                        "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = :schema_name "
                        "AND c.relname = 'email_verification_codes' "
                        "AND con.contype = 'c'"
                    ),
                    {"schema_name": schema_name},
                ).mappings().all()
                assert [check["conname"] for check in checks] == [
                    "ck_email_verification_codes_delivery_status"
                ]
                assert all(
                    value in checks[0]["definition"]
                    for value in ("pending", "sent", "failed")
                )

                assert connection.execute(
                    text("SELECT code, name FROM roles ORDER BY code")
                ).all() == [
                    ("admin", "管理员"),
                    ("student", "旧名称"),
                    ("teacher", "教师"),
                ]
                migration._seed_missing_roles(connection)
                assert connection.scalar(text("SELECT count(*) FROM roles")) == 3

                with Operations.context(context):
                    migration.downgrade()
                assert connection.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_schema = :schema_name "
                        "AND table_name = 'email_verification_codes' "
                        "AND column_name = 'delivery_status'"
                    ),
                    {"schema_name": schema_name},
                ) == 0
                assert connection.scalar(text("SELECT count(*) FROM roles")) == 3

                with Operations.context(context):
                    migration.upgrade()
                connection.execute(
                    text(
                        "INSERT INTO email_verification_codes "
                        "(id, delivery_status, used_at) "
                        "VALUES ('pending-1', 'pending', :used_at)"
                    ),
                    {"used_at": datetime(2026, 8, 29, 8, 0, tzinfo=UTC)},
                )
                with (
                    pytest.raises(
                        RuntimeError,
                        match="identity_delivery_downgrade_unsafe",
                    ),
                    Operations.context(context),
                ):
                    migration.downgrade()
                assert connection.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_schema = :schema_name "
                        "AND table_name = 'email_verification_codes' "
                        "AND column_name = 'delivery_status'"
                    ),
                    {"schema_name": schema_name},
                ) == 1
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
