"""The remaining release failures in an owned PG fixture, without production data."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from test_exam_training_postgres_integration import (
    ROOT,
    _legacy_hashes,
    _seed_legacy,
    _submit,
)
from test_exam_training_postgres_integration import actors as actors_fixture
from test_exam_training_postgres_integration import pg as pg_fixture

from os_agent_system.core.database import Database
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.exam_training import (
    DraftRequest,
    ExamTrainingError,
    ExamTrainingService,
    PracticeCreateRequest,
    SelfReviewRequest,
)
from os_agent_system.modules.release.database_api import (
    ReleaseDatabaseError,
    TransitionRequest,
    execute_transition,
    prepare_transition,
)

pg = pg_fixture
actors = actors_fixture
PREVIOUS = ROOT / "outputs/20261002-408-ten-year-bank/course"


def _receipt(pg: dict, name: str, data: dict) -> None:
    directory = Path(pg["admin"].engine.url.query["host"]).parent
    (directory / (name + ".json")).write_text(json.dumps(data, indent=2, default=str) + "\n")


def _worker_upgrade(
    url: str, *, revision: str = "c9d4e8a1f2b4", lose_ack: bool = False
) -> subprocess.CompletedProcess:
    # Installed interpreter, no dotenv/key files, and only the parent-verified fixture URL.
    code = """
import os,sys
from alembic.config import Config
from alembic import command
from os_agent_system.core import config
s=config.Settings(_env_file=None,environment='test',database_url=sys.argv[1],
 model_provider='disabled',model_api_key=None,model_api_key_file=None)
config.get_settings=lambda:s
c=Config(sys.argv[2]);c.set_main_option('script_location',sys.argv[3])
command.upgrade(c,sys.argv[4])
if sys.argv[5]=='lose-ack': os._exit(86)
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "OS_AGENT_", "PYTHON"))}
    env["PGPASSFILE"] = os.environ["PGPASSFILE"]
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            code,
            url,
            str(ROOT / "backend/alembic.ini"),
            str(ROOT / "backend/migrations"),
            revision,
            "lose-ack" if lose_ack else "normal",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )


def test_b4_lock_interruption_rolls_back_and_lost_ack_keeps_committed_data(pg):
    name = "os_agent_exam_migration_" + uuid4().hex[:12]
    url = pg["admin"].engine.url
    with pg["admin"].engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.exec_driver_sql(f'CREATE DATABASE "{name}"')
    database = Database(url.set(database=name))
    boot = _worker_upgrade(database.engine.url.render_as_string(), revision="c9d4e8a1f2b3")
    assert boot.returncode == 0, boot.stderr[-1000:]
    _seed_legacy(database)
    before = _legacy_hashes(database)
    with database.engine.connect() as held:
        held.exec_driver_sql("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
        interrupted = _worker_upgrade(
            database.engine.url.update_query_dict(
                {"options": "-c lock_timeout=800ms"}
            ).render_as_string()
        )
        assert interrupted.returncode != 0 and "lock timeout" in interrupted.stderr
        with database.engine.connect() as c:
            assert c.scalar(text("SELECT version_num FROM alembic_version")) == "c9d4e8a1f2b3"
            assert c.scalar(text("SELECT to_regclass('public.exam_practice_attempts')")) is None
        held.rollback()
    assert _legacy_hashes(database) == before
    acknowledgement = _worker_upgrade(database.engine.url.render_as_string(), lose_ack=True)
    assert acknowledgement.returncode == 86
    with database.engine.connect() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == "c9d4e8a1f2b4"
        assert c.scalar(text("SELECT to_regclass('public.exam_practice_submissions')")) is not None
    assert _legacy_hashes(database) == before
    _receipt(
        pg,
        "migration-failure-detail",
        {
            "interrupted_lock_timeout": True,
            "uncommitted_revision": "c9d4e8a1f2b3",
            "uncommitted_practice_table_absent": True,
            "post_commit_process_exit": 86,
            "reconnected_committed_revision": "c9d4e8a1f2b4",
            "history_sha256": before,
            "worker_source_file": str(Path(__file__)),
            "physical_ssh_drop_simulated": False,
            "provider_calls": 0,
            "production_mutated": False,
        },
    )
    database.engine.dispose()


def _training_hashes(database: Database) -> dict:
    result = {}
    with database.engine.connect() as c:
        for table in (
            "exam_practice_attempts",
            "exam_practice_draft_revisions",
            "exam_practice_submissions",
            "exam_practice_review_items",
        ):
            rows = [
                dict(r) for r in c.execute(text(f'SELECT * FROM "{table}" ORDER BY id')).mappings()
            ]
            result[table] = hashlib.sha256(
                json.dumps(rows, sort_keys=True, default=str).encode()
            ).hexdigest()
    return result


def _existing_training_rows(database: Database) -> dict:
    rows = {}
    with database.engine.connect() as c:
        for table in _training_hashes(database):
            rows[table] = {
                r["id"]: hashlib.sha256(
                    json.dumps(dict(r), sort_keys=True, default=str).encode()
                ).hexdigest()
                for r in c.execute(text(f'SELECT * FROM "{table}"')).mappings()
            }
    return rows


def test_legal_generation_failure_disable_restore_and_dump_keep_answers(actors):
    pg = actors["pg"]
    admin = pg["admin"]
    course = actors["course_id"]
    original, submitted = _submit(actors)
    actors["service"].self_review(
        actors["principal"],
        submitted["submission_id"],
        SelfReviewRequest(
            question_source_id=original.questions[0].source_id,
            marked_comp=True,
            note="synthetic retained review",
        ),
    )
    retained_rows = _existing_training_rows(admin)
    with admin.session_factory.begin() as db:
        previous = stage_content_package(
            db,
            PREVIOUS / "original-408-operating-system-v2-candidate.xlsx",
            PREVIOUS / "assets",
            "synthetic-previous-120",
        )
        publisher = User(display_name="Synthetic release owner")
        db.add(publisher)
        db.flush()
        role = db.scalar(select(Role).where(Role.code == "admin"))
        db.add(UserRole(user_id=publisher.id, role_id=role.id, scope_type="system"))
        legacy = db.scalar(select(ContentVersion).where(ContentVersion.label == "synthetic-pre-b4"))
        current = CoursePathContentBinding(
            course_id=course,
            content_version_id=legacy.id,
            path_type="course_current",
            status="active",
        )
        db.add(current)
        db.get(Course, course).current_content_version_id = legacy.id
        db.flush()
        current_id = current.id
        current_version = legacy.id
        publisher_id = publisher.id
    assert previous.content_version_id != pg["version_id"]
    prepare_db = Database(admin.engine.url.set(username="os_agent_release_prepare"))
    execute_db = Database(admin.engine.url.set(username="os_agent_release"))
    for database, expected in (
        (prepare_db, "os_agent_release_prepare"),
        (execute_db, "os_agent_release"),
    ):
        with database.engine.connect() as c:
            assert c.execute(text("SELECT current_user,session_user")).one() == (expected, expected)
    preserved = []
    transitions = []

    def state():
        with admin.session_factory() as db:
            binding = db.scalar(
                select(CoursePathContentBinding).where(
                    CoursePathContentBinding.course_id == course,
                    CoursePathContentBinding.path_type == "exam_408",
                    CoursePathContentBinding.status == "active",
                )
            )
            return (binding.id, binding.content_version_id) if binding else (None, None)

    def unchanged_current():
        with admin.session_factory() as db:
            assert db.get(CoursePathContentBinding, current_id).status == "active"
            assert db.get(Course, course).current_content_version_id == current_version
        assert _legacy_hashes(admin) == pg["legacy"]

    def publish(target):
        active, source = state()
        with admin.session_factory() as db:
            v = db.get(ContentVersion, target)
        common = dict(
            course_id=course,
            expected_pointer_version_id=None,
            expected_active_binding_id=active,
            expected_draft_binding_id=None,
            source_content_version_id=source,
            target_content_version_id=target,
            workbook_sha256=v.workbook_sha256,
            assets_sha256=v.assets_sha256,
            materialization_sha256=v.materialization_sha256,
            approval_sha256=None,
            target_receipt_sha256=None,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        prepared = []
        for op, pair in (("disable_exam_408", None), ("publish_exam_408", "pair")):
            request = TransitionRequest(
                operation=op,
                release_id="fixture-" + uuid4().hex,
                authorization_sha256=uuid4().hex * 2,
                paired_prepared_id=prepared[0]["prepared_id"] if pair else None,
                request_id=uuid4().hex,
                **common,
            )
            with prepare_db.session_factory.begin() as db:
                prepared.append(
                    prepare_transition(
                        db,
                        request,
                        publisher_user_id=publisher_id,
                        approved_by="synthetic-fixture-owner",
                    )
                )
        before = state()
        publish_receipt = prepared[1]
        request_id = uuid4().hex
        with (
            pytest.raises(ReleaseDatabaseError, match="release_execute_receipt_mismatch"),
            execute_db.session_factory.begin() as db,
        ):
            execute_transition(
                db,
                prepared_id=publish_receipt["prepared_id"],
                receipt_sha256="0" * 64,
                request_id=request_id,
            )
        assert state() == before
        with execute_db.session_factory.begin() as db:
            result = execute_transition(
                db,
                prepared_id=publish_receipt["prepared_id"],
                receipt_sha256=publish_receipt["receipt_sha256"],
                request_id=request_id,
            )
        with execute_db.session_factory.begin() as db:
            replay = execute_transition(
                db,
                prepared_id=publish_receipt["prepared_id"],
                receipt_sha256=publish_receipt["receipt_sha256"],
                request_id=request_id,
            )
        assert replay["replayed"] is True
        assert state()[1] == target and state()[0] != active
        unchanged_current()
        transitions.append(result)
        return prepared[0]

    publish(previous.content_version_id)
    historical = actors["service"].get_attempt(actors["principal"], original.id)
    assert historical.read_only and historical.is_historical
    assert historical.submissions[0]["id"] == submitted["submission_id"]
    with pytest.raises(ExamTrainingError, match="content_generation_changed"):
        actors["service"].save_draft(
            actors["principal"],
            original.id,
            original.questions[0].source_id,
            DraftRequest(expected_revision=1, response={"1": "blocked"}),
        )
    disable = publish(pg["version_id"])
    new, new_submission = _submit(actors)
    preserved = [original.id, new.id]
    before_disable = _training_hashes(admin)
    with execute_db.session_factory.begin() as db:
        execute_transition(
            db,
            prepared_id=disable["prepared_id"],
            receipt_sha256=disable["receipt_sha256"],
            request_id=uuid4().hex,
        )
    assert state() == (None, None) and _training_hashes(admin) == before_disable
    publish(previous.content_version_id)
    assert actors["service"].get_attempt(actors["principal"], new.id).is_historical
    # Restore creates a new binding; it cannot reactivate either retired binding.
    publish(pg["version_id"])
    old_reads = [actors["service"].get_attempt(actors["principal"], aid) for aid in preserved]
    assert all(r.read_only and not r.is_historical for r in old_reads)
    with admin.session_factory() as db:
        assert db.get(CoursePathContentBinding, actors["binding_id"]).status == "retired"
        assert db.get(ContentVersion, pg["version_id"]).teacher_approved is False
        assert db.get(ContentVersion, previous.content_version_id).teacher_approved is False
    fresh = actors["service"].create_attempt(
        actors["principal"],
        PracticeCreateRequest(
            course_id=course,
            content_version_id=pg["version_id"],
            mode="question",
            question_source_id="OS408-SD-Q-TRUE-2017-46",
        ),
    )
    assert not fresh.read_only and fresh.submissions == []
    after_rows = _existing_training_rows(admin)
    assert all(
        after_rows[table][row_id] == digest
        for table, rows in retained_rows.items()
        for row_id, digest in rows.items()
    )
    unchanged_current()
    # Private custom dump; no clean/drop/downgrade or database replacement.
    cluster = Path(admin.engine.url.query["host"]).parent
    dump = cluster / "data" / ("acceptance-backup-" + uuid4().hex + ".pgcustom")
    command = [
        "pg_dump",
        "-h",
        str(cluster / "socket"),
        "-p",
        "55436",
        "-U",
        "os_agent_fixture_admin",
        "-d",
        admin.engine.url.database,
        "-Fc",
        "--no-owner",
        "--no-acl",
        "-f",
        str(dump),
    ]
    dumped = subprocess.run(command, capture_output=True, text=True, timeout=45)
    assert dumped.returncode == 0, dumped.stderr[-1000:]
    dump.chmod(0o600)
    assert dump.stat().st_size > 0
    restored_name = "os_agent_exam_restore_" + uuid4().hex[:12]
    with admin.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.exec_driver_sql(f'CREATE DATABASE "{restored_name}"')
    restored = subprocess.run(
        [
            "pg_restore",
            "-h",
            str(cluster / "socket"),
            "-p",
            "55436",
            "-U",
            "os_agent_fixture_admin",
            "-d",
            restored_name,
            "--exit-on-error",
            "--no-owner",
            "--no-acl",
            str(dump),
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert restored.returncode == 0, restored.stderr[-1000:]
    restored_admin = Database(admin.engine.url.set(database=restored_name))
    assert _training_hashes(restored_admin) == _training_hashes(admin)
    with restored_admin.engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM exam_practice_review_items")) == 1
    assert _legacy_hashes(restored_admin) == pg["legacy"]
    grant = list(pg["grant_command"])
    grant[grant.index("-d") + 1] = restored_name
    assert subprocess.run(grant, capture_output=True, text=True, timeout=30).returncode == 0
    restored_runtime = Database(
        admin.engine.url.set(database=restored_name, username="os_agent_runtime")
    )
    restored_service = ExamTrainingService(
        session_factory=restored_runtime.session_factory, settings=pg["settings"]
    )
    restored_reads = [restored_service.get_attempt(actors["principal"], aid) for aid in preserved]
    assert [r.submissions[0]["id"] for r in restored_reads] == [
        submitted["submission_id"],
        new_submission["submission_id"],
    ]
    _receipt(
        pg,
        "course-dump-recovery-detail",
        {
            "legal_publish_transitions": transitions,
            "invalid_receipt_rejected_without_mutation": True,
            "armed_disable_then_new_binding_restore": True,
            "retired_binding_not_reactivated": True,
            "old_attempts_read_only_same_version_after_new_binding": True,
            "fresh_attempt_blank": True,
            "pre_transition_training_row_sha256": retained_rows,
            "pre_transition_training_rows_unchanged": True,
            "course_current_binding_unchanged": current_id,
            "teacher_approved": False,
            "submission_ids_retained": [
                submitted["submission_id"],
                new_submission["submission_id"],
            ],
            "dump_sha256": hashlib.sha256(dump.read_bytes()).hexdigest(),
            "dump_bytes": dump.stat().st_size,
            "restored_training_sha256": _training_hashes(restored_admin),
            "restored_legacy_sha256": _legacy_hashes(restored_admin),
            "normal_runtime_restored_submissions_read": 2,
            "restored_review_items": 1,
            "production_backup_cli_verified": False,
            "provider_calls": 0,
            "production_mutated": False,
        },
    )
    for database in (restored_runtime, restored_admin, prepare_db, execute_db):
        database.engine.dispose()
