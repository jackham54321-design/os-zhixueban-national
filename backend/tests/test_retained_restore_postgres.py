"""Owned socket-only synthetic PG; never use a supplied production URL."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from os_agent_system.core.config import EXPECTED_PRODUCTION_DATABASE_CLUSTER
from os_agent_system.modules.operations.backup import build_backup_manifest
from os_agent_system.modules.operations.restore import (
    RestoreConfig,
    _assert_empty_target_database,
    run_restore_check,
)

BIN = Path("/opt/homebrew/opt/postgresql@17/bin")


@pytest.fixture(scope="module")
def isolated_pg():
    supplied = os.environ.get("OS_AGENT_RETAINED_RESTORE_TEST_SOCKET")
    if not supplied:
        pytest.skip("requires a fresh owned retained-restore socket fixture")
    socket = Path(supplied).resolve(strict=True)
    root = socket.parent
    assert root.parent == Path("/private/tmp")
    assert root.name.startswith("kg-retained-restore-") and root.stat().st_uid == os.getuid()
    assert (root / "fixture-only").read_text() == "synthetic-owned-postgres\n"
    assert root.stat().st_mode & 0o077 == 0
    admin = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="fixture_admin",
            database="postgres",
            query={"host": str(socket)},
        ),
        isolation_level="AUTOCOMMIT",
    )
    with admin.connect() as db:
        identity = db.execute(
            text("SELECT current_user, inet_server_addr(), current_setting('cluster_name')")
        ).one()
        assert identity == ("fixture_admin", None, EXPECTED_PRODUCTION_DATABASE_CLUSTER)
        db.execute(text("CREATE ROLE os_agent_restore LOGIN"))

    def target():
        name = "os_agent_restore_" + uuid4().hex
        with admin.connect() as db:
            db.execute(text(f'CREATE DATABASE "{name}" OWNER os_agent_restore TEMPLATE template0'))
        engine = create_engine(
            URL.create(
                "postgresql+psycopg",
                username="os_agent_restore",
                database=name,
                query={"host": str(socket)},
            )
        )
        config = RestoreConfig(
            target_database_url=f"postgresql://os_agent_restore@/{name}?host={socket}",
            dump_path=root / "unused.pgcustom",
            manifest_path=root / "unused.json",
            pg_restore_path=BIN / "pg_restore",
        )
        return config, engine

    yield root, target
    admin.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE SCHEMA hidden",
        "CREATE SCHEMA hidden; CREATE TABLE hidden.saved_answer (answer text)",
        "CREATE VIEW public.saved_view AS SELECT 1 AS value",
        "CREATE SEQUENCE public.saved_sequence",
        "CREATE TYPE public.saved_enum AS ENUM ('keep')",
        "CREATE FUNCTION public.saved_function() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "SELECT lo_create(0)",
        "CREATE EXTENSION hstore",
        "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO PUBLIC",
        "CREATE PUBLICATION saved_publication",
    ],
)
def test_restore_rejects_objects_missed_by_public_table_count(isolated_pg, statement):
    _root, target = isolated_pg
    config, engine = target()
    try:
        assert (
            _assert_empty_target_database(config)["current_database"] == config.target_database_name
        )
        with engine.begin() as db:
            db.execute(text(statement))
            old_count = db.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema='public' AND table_type='BASE TABLE'"
                )
            ).scalar_one()
            assert old_count == 0  # Reproduce why the former gate incorrectly admitted this DB.
        with pytest.raises(ValueError, match="not empty"):
            _assert_empty_target_database(config)
    finally:
        engine.dispose()


@pytest.mark.parametrize("in_target", [False, True], ids=["other-database", "target-database"])
def test_restore_subscription_scope_is_current_database(isolated_pg, in_target):
    _root, target = isolated_pg
    config, engine = target()
    subscription_config, subscription_engine = (config, engine) if in_target else target()
    admin = create_engine(
        subscription_engine.url.set(username="fixture_admin"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.connect() as db:
            # Synthetic connection string is never contacted: connect=false also
            # disables creating a publisher slot or initially copying any data.
            db.execute(text(
                "CREATE SUBSCRIPTION saved_subscription "
                "CONNECTION 'host=127.0.0.1 port=1 dbname=synthetic_only' "
                "PUBLICATION synthetic_publication WITH (connect=false)"
            ))
            assert db.execute(text(
                "SELECT count(*) FROM pg_subscription "
                "WHERE subdbid = (SELECT oid FROM pg_database WHERE datname=current_database())"
            )).scalar_one() == 1
        if in_target:
            with pytest.raises(ValueError, match="not empty"):
                _assert_empty_target_database(config)
        else:
            assert (
                _assert_empty_target_database(config)["current_database"]
                == config.target_database_name
            )
            with pytest.raises(ValueError, match="not empty"):
                _assert_empty_target_database(subscription_config)
    finally:
        admin.dispose()
        engine.dispose()
        if subscription_engine is not engine:
            subscription_engine.dispose()


def test_real_dump_restore_preserves_new_answers_and_refuses_second_restore(isolated_pg):
    root, target = isolated_pg
    source, source_engine = target()
    restored, restored_engine = target()
    try:
        with source_engine.begin() as db:
            db.execute(text("CREATE TABLE alembic_version (version_num text NOT NULL)"))
            db.execute(text("INSERT INTO alembic_version VALUES ('synthetic-revision')"))
            db.execute(text("CREATE TABLE learning_events (id text PRIMARY KEY, payload text)"))
            db.execute(
                text(
                    "INSERT INTO learning_events VALUES "
                    "('old', 'old answer'), ('new', 'new answer')"
                )
            )
        dump = root / "retained-database.pgcustom"
        env = {
            "PATH": f"{BIN}:/usr/bin:/bin",
            "PGPASSFILE": str(root / "empty-pgpass"),
            "PGSERVICEFILE": str(root / "empty-pgservice"),
        }
        subprocess.run(
            [
                str(BIN / "pg_dump"),
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                str(dump),
                source.target_database_url,
            ],
            env=env,
            check=True,
            capture_output=True,
        )
        dump.chmod(0o600)
        digest = hashlib.sha256(dump.read_bytes()).hexdigest()
        manifest = build_backup_manifest(
            backup_id="synthetic-retained",
            created_at=datetime.now(UTC),
            dump_key="synthetic/database.pgcustom",
            dump_sha256=digest,
            dump_size_bytes=dump.stat().st_size,
            database_name=source.target_database_name,
            alembic_revision="synthetic-revision",
            database_identity={"synthetic": True},
        )
        manifest_path = root / "retained-manifest.json"
        manifest_path.write_text(json.dumps(manifest))
        manifest_path.chmod(0o600)
        config = replace(restored, dump_path=dump, manifest_path=manifest_path)
        receipt = run_restore_check(config)
        assert receipt["status"] == "isolated_database_restored"
        assert receipt["release_gate_eligible"] is False
        assert receipt["application_readiness"] == "pending_separate_isolated_api_check"
        with source_engine.connect() as db:
            expected = db.execute(text("SELECT * FROM learning_events ORDER BY id")).all()
        with restored_engine.connect() as db:
            assert db.execute(text("SELECT * FROM learning_events ORDER BY id")).all() == expected
        with pytest.raises(ValueError, match="not empty"):
            run_restore_check(config)
        assert dump.exists() and hashlib.sha256(dump.read_bytes()).hexdigest() == digest
        assert manifest_path.exists()
        (root / "actual-restore-receipt.json").write_text(json.dumps(receipt, indent=2))
    finally:
        source_engine.dispose()
        restored_engine.dispose()
