"""Isolated PostgreSQL proof for the maintenance-only legacy tombstone import."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_exam_training_postgres_integration import pg as pg

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import ContentVersion, Course, User
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError
from os_agent_system.modules.qa.legacy_forget_import import (
    PostgresImportIdentity,
    import_and_seal_legacy_forgets,
)


def _identity(database) -> PostgresImportIdentity:
    with database.engine.connect() as connection:
        row = connection.execute(text(
            "SELECT current_database(), current_user, (SELECT system_identifier::text FROM pg_control_system()), "
            "COALESCE(inet_server_addr()::text, 'local'), current_setting('port'), "
            "current_setting('cluster_name'), current_setting('data_directory')"
        )).one()
    return PostgresImportIdentity(*row)


def _journal(tmp_path: Path) -> MemoryJournal:
    journal_dir, checkpoint_dir = tmp_path / "log", tmp_path / "anchor"
    journal_dir.mkdir()
    checkpoint_dir.mkdir(mode=0o700)
    journal = MemoryJournal(journal_dir / "forget.jsonl", "synthetic-pepper",
                            checkpoint_dir / "head.json", maintenance=True)
    journal.initialize()
    return journal


def test_wrong_database_identity_cannot_seal_the_journal(pg, tmp_path):
    journal = _journal(tmp_path)
    identity = replace(_identity(pg["admin"]), database="synthetic-wrong-database")
    with pg["admin"].session_factory() as session:
        with pytest.raises(MemoryJournalError, match="identity_mismatch"):
            import_and_seal_legacy_forgets(session, journal, expected_postgres=identity)
    assert journal.import_phase() == "importing"
    with pg["admin"].session_factory() as session:
        with pytest.raises(MemoryJournalError, match="identity_mismatch"):
            import_and_seal_legacy_forgets(session, journal,
                expected_postgres=replace(_identity(pg["admin"]), data_directory="/synthetic/old-clone"))
    assert journal.import_phase() == "importing"


def test_verified_import_holds_a_real_postgres_writer_lock_until_commit(pg, tmp_path):
    database = pg["admin"]
    identity = _identity(database)
    with database.session_factory.begin() as session:
        owner = session.scalar(select(User.id).limit(1))
        course = session.scalar(select(Course.id).limit(1))
        version = session.scalar(select(ContentVersion.id).limit(1))
        identifier = str(uuid4())
        session.add(AiInteraction(id=identifier, user_id=owner, course_id=course,
                                  content_version_id=version, purpose="knowledge_point_qa",
                                  provider="offline-fixture", model_name="none", prompt_version="fixture",
                                  input_hash="a" * 64, processing_status="forgotten"))
    journal = _journal(tmp_path)
    with database.session_factory() as session:
        result = import_and_seal_legacy_forgets(session, journal, expected_postgres=identity)
        assert result["forgotten_records"] >= 1
        with database.engine.connect() as other:
            transaction = other.begin()
            other.execute(text("SET LOCAL lock_timeout = '250ms'"))
            with pytest.raises(DBAPIError) as blocked:
                other.execute(text("UPDATE ai_interactions SET processing_status = 'completed' WHERE id = :id"),
                              {"id": identifier})
            assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"
            transaction.rollback()
    with database.engine.begin() as connection:
        changed = connection.execute(text("UPDATE public.ai_interactions SET processing_status = 'completed' WHERE id = :id"),
                                     {"id": identifier})
        assert changed.rowcount == 1
    assert identifier in journal.read(owner).source_turn_ids
    assert journal.import_phase() == "ready"


def test_temporary_shadow_table_cannot_replace_public_legacy_tombstones(pg, tmp_path):
    database = pg["admin"]
    identity = _identity(database)
    with database.session_factory.begin() as session:
        owner = session.scalar(select(User.id).limit(1))
        course = session.scalar(select(Course.id).limit(1))
        version = session.scalar(select(ContentVersion.id).limit(1))
        identifier = str(uuid4())
        session.add(AiInteraction(id=identifier, user_id=owner, course_id=course,
                                  content_version_id=version, purpose="knowledge_point_qa",
                                  provider="offline-fixture", model_name="none", prompt_version="fixture",
                                  input_hash="b" * 64, processing_status="forgotten"))
    journal = _journal(tmp_path)
    with database.engine.connect() as connection:
        connection.detach()
        connection.exec_driver_sql("CREATE TEMP TABLE ai_interactions (user_id text, id text, purpose text, processing_status text)")
        connection.commit()
        with Session(bind=connection) as session:
            result = import_and_seal_legacy_forgets(session, journal, expected_postgres=identity)
            assert result["forgotten_records"] >= 1
    assert identifier in journal.read(owner).source_turn_ids
