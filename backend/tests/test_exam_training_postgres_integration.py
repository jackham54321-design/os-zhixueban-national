from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from pydantic import SecretStr
from scripts.original_408.fixture_profiles import owned_fixture_directory
from sqlalchemy import MetaData, Table, func, select, text
from sqlalchemy.engine import URL

from os_agent_system.core import config as config_module
from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal, RoleAssignment
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.exam_training import (
    DraftRequest,
    ExamTrainingError,
    ExamTrainingService,
    PracticeCreateRequest,
    ReferenceViewRequest,
    SelfReviewRequest,
    SubmitRequest,
)
from os_agent_system.modules.learning.exam_training_models import ExamPracticeSubmission
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    StageAttempt,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent

ROOT = Path(__file__).resolve().parents[2]
SOCKET_ENV = "OS_AGENT_EXAM_POSTGRES_SOCKET"
CANDIDATE = ROOT / "outputs/20261002-408-eighteen-year-bank/course"
LEGACY_TABLES = ("stage_attempts", "question_attempts", "mastery_states", "ai_interactions")


def _legacy_hashes(database: Database) -> dict[str, str]:
    with database.engine.connect() as connection:
        result = {}
        for name in LEGACY_TABLES:
            rows = [
                dict(row)
                for row in connection.execute(text(f"SELECT * FROM {name} ORDER BY id")).mappings()
            ]
            if name == "ai_interactions":
                for row in rows:
                    row.pop("exam_submission_id", None)
                    row.pop("exam_submission_fingerprint", None)
            result[name] = hashlib.sha256(
                json.dumps(rows, sort_keys=True, default=str).encode()
            ).hexdigest()
        return result


def _seed_legacy(database: Database) -> None:
    with database.session_factory.begin() as db:
        user = User(display_name="Synthetic pre-b4 history")
        version = ContentVersion(
            label="synthetic-pre-b4",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/history.xlsx",
            source_assets="/fixture/assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=False,
        )
        course = Course(code="PG-LEGACY", title="Synthetic history")
        db.add_all([user, version, course])
        db.flush()
        session = LearningSession(
            user_id=user.id,
            course_id=course.id,
            content_version_id=version.id,
        )
        db.add(session)
        db.flush()
        stage = StageAttempt(
            session_id=session.id,
            user_id=user.id,
            course_id=course.id,
            content_version_id=version.id,
            stage_source_id="STG-LEGACY",
            blueprint_source_id="TB-LEGACY",
            attempt_number=1,
            random_seed=7,
            question_source_ids=["Q-LEGACY"],
            composition_snapshot={},
            score=0.7,
        )
        db.add(stage)
        db.flush()
        answer = QuestionAttempt(
            session_id=session.id,
            user_id=user.id,
            course_id=course.id,
            content_version_id=version.id,
            stage_attempt_id=stage.id,
            question_source_id="Q-LEGACY",
            response="A",
            scoring_method="fixture",
            scoring_version="v1",
            client_event_id="legacy-answer",
            result_snapshot={"kept": True},
        )
        db.add(answer)
        db.flush()
        db.add(
            MasteryState(
                user_id=user.id,
                course_id=course.id,
                content_version_id=version.id,
                knowledge_point_source_id="KP-LEGACY",
                mastery=0.7,
                evidence_count=1,
                last_attempt_id=answer.id,
            )
        )
        old_ai = Table("ai_interactions", MetaData(), autoload_with=db.connection())
        db.execute(
            old_ai.insert().values(
                id=str(uuid4()),
                user_id=user.id,
                content_version_id=version.id,
                purpose="fixture",
                provider="disabled",
                model_name="offline",
                prompt_version="fixture",
                input_hash="c" * 64,
                output_text="synthetic retained",
                attempt_count=0,
                provider_request_ids=[],
                no_hit=False,
                review_status="pending",
                created_at=datetime.now(UTC),
            )
        )


@pytest.fixture(scope="module")
def pg() -> dict:
    socket_value = os.environ.get(SOCKET_ENV)
    if not socket_value:
        pytest.skip(f"Run scripts/original_408/run_postgres_training_checks.py ({SOCKET_ENV})")
    assert not any(key.startswith("PG") and key != "PGPASSFILE" for key in os.environ), (
        "Use the isolated helper; inherited libpq connection settings are forbidden"
    )
    socket = Path(socket_value).resolve()
    assert socket.name == "socket" and socket.parent.name.startswith("os-agent-exam-pg-")
    owned_fixture_directory(
        socket.parent, os.environ.get("OS_AGENT_EXAM_PROFILE", "darwin-local")
    )
    password_file = socket.parent / "pgpass"
    assert os.environ.get("PGPASSFILE") == str(password_file)
    assert not password_file.is_symlink() and password_file.stat().st_size == 0
    assert password_file.stat().st_uid == os.getuid()
    assert password_file.stat().st_mode & 0o077 == 0
    port = 55436
    name = "os_agent_exam_" + uuid4().hex[:12]
    admin_url = URL.create(
        "postgresql+psycopg",
        username="os_agent_fixture_admin",
        database="postgres",
        query={"host": str(socket), "port": str(port)},
    )
    cluster = Database(admin_url)
    with cluster.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        assert (
            Path(connection.scalar(text("SHOW data_directory"))).resolve() == socket.parent / "data"
        )
        assert connection.scalar(text("SHOW listen_addresses")) == ""
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    cluster.engine.dispose()
    admin = Database(admin_url.set(database=name))
    with admin.engine.begin() as connection:
        role_sql = (ROOT / "infra/postgres/least-privilege.sql").read_text()
        for sql in re.findall(r"CREATE ROLE os_agent_[^;]+;", role_sql):
            role_name = sql.split()[2]
            if not connection.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role_name}
            ):
                connection.exec_driver_sql(sql)
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=admin.engine.url.render_as_string(),
        model_provider="disabled",
        model_api_key=None,
        model_api_key_file=None,
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        auth_token_pepper_file=None,
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        exam_feedback_enabled=False,
    )
    patch = pytest.MonkeyPatch()
    patch.setattr(config_module, "get_settings", lambda: settings)
    migration = Config(str(ROOT / "backend/alembic.ini"))
    migration.set_main_option("script_location", str(ROOT / "backend/migrations"))
    try:
        command.upgrade(migration, "c9d4e8a1f2b3")
        _seed_legacy(admin)
        before = _legacy_hashes(admin)
        command.upgrade(migration, "c9d4e8a1f2b4")
        # Added nullable AI columns are excluded from the old-row comparison.
        with admin.engine.connect() as connection:
            ai = connection.execute(
                text("SELECT exam_submission_id, exam_submission_fingerprint FROM ai_interactions")
            ).one()
            assert ai == (None, None)
        after = _legacy_hashes(admin)
        assert before == after
        current_revision = config_module.EXPECTED_ALEMBIC_REVISION
        if current_revision != "c9d4e8a1f2b4":
            if current_revision != "d2e4f6a8b0c2":
                command.upgrade(migration, "d2e4f6a8b0c2")
                assert _legacy_hashes(admin) == before
            command.upgrade(migration, current_revision)
            assert _legacy_hashes(admin) == before
        grant_command = [
            "psql",
            "-X",
            "--single-transaction",
            "-h",
            str(socket),
            "-p",
            str(port),
            "-U",
            "os_agent_fixture_admin",
            "-d",
            name,
            "-v",
            "ON_ERROR_STOP=1",
            "-f",
            str(ROOT / "infra/postgres/least-privilege.sql"),
        ]
        psql = subprocess.run(
            grant_command,
            capture_output=True,
            text=True,
        )
        assert psql.returncode == 0, psql.stderr[-2000:]
        with admin.session_factory.begin() as db:
            imported = stage_content_package(
                db,
                CANDIDATE / "original-408-operating-system-v2-candidate.xlsx",
                CANDIDATE / "assets",
                "isolated-pg-fixture",
            )
        runtime = Database(admin.engine.url.set(username="os_agent_runtime"))
        yield {
            "admin": admin,
            "runtime": runtime,
            "settings": settings,
            "version_id": imported.content_version_id,
            "legacy": after,
            "grant_command": grant_command,
        }
        runtime.engine.dispose()
    finally:
        patch.undo()
        admin.engine.dispose()


@pytest.fixture
def actors(pg: dict) -> dict:
    with pg["admin"].session_factory.begin() as db:
        role = db.scalar(select(Role).where(Role.code == "student"))
        course = Course(code="PG-" + uuid4().hex[:12], title="Synthetic native training")
        db.add(course)
        db.flush()
        binding = CoursePathContentBinding(
            course_id=course.id,
            content_version_id=pg["version_id"],
            path_type="exam_408",
            status="active",
        )
        db.add(binding)
        principals = []
        for n in range(2):
            user = User(display_name=f"Synthetic PG student {n}")
            db.add(user)
            db.flush()
            token = AccessToken(
                user_id=user.id,
                label="fixture-only",
                token_digest=uuid4().hex * 2,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
            db.add(token)
            db.add_all(
                [
                    UserRole(
                        user_id=user.id, role_id=role.id, scope_type="course", scope_id=course.id
                    ),
                    Enrollment(user_id=user.id, course_id=course.id),
                    PilotConsentEvent(
                        user_id=user.id,
                        consent_version="pilot-consent-v1",
                        policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
                        decision="granted",
                        adult_confirmed=True,
                    ),
                ]
            )
            db.flush()
            principals.append(
                Principal(
                    user_id=user.id,
                    access_token_id=token.id,
                    roles=frozenset({"student"}),
                    role_assignments=(RoleAssignment("student", "course", course.id),),
                )
            )
    service = ExamTrainingService(
        session_factory=pg["runtime"].session_factory,
        settings=pg["settings"],
    )
    return {
        "service": service,
        "principal": principals[0],
        "other": principals[1],
        "course_id": course.id,
        "binding_id": binding.id,
        "pg": pg,
    }


def _practice(actors: dict, source_id: str = "OS408-SD-Q-TRUE-2017-46"):
    return actors["service"].create_attempt(
        actors["principal"],
        PracticeCreateRequest(
            course_id=actors["course_id"],
            content_version_id=actors["pg"]["version_id"],
            mode="question",
            question_source_id=source_id,
        ),
    )


def _submit(actors: dict):
    attempt = _practice(actors)
    source_id = attempt.questions[0].source_id
    actors["service"].save_draft(
        actors["principal"],
        attempt.id,
        source_id,
        DraftRequest(expected_revision=0, response={"1": "自行复盘"}),
    )
    result = actors["service"].submit(
        actors["principal"], attempt.id, SubmitRequest(expected_revision=1), "pg-submit"
    )
    return attempt, result


def test_real_runtime_is_unprivileged_and_migration_keeps_formal_history(pg: dict) -> None:
    with pg["runtime"].engine.connect() as connection:
        assert connection.scalar(text("SELECT current_user")) == "os_agent_runtime"
        assert connection.scalar(text("SELECT session_user")) == "os_agent_runtime"
        assert connection.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles "
                "WHERE rolname=current_user"
            )
        ).one() == (False, False, False, False)
        for table in (
            "exam_practice_attempts",
            "exam_practice_submissions",
            "exam_practice_draft_revisions",
            "exam_practice_review_items",
        ):
            assert not connection.scalar(
                text("SELECT has_table_privilege(current_user,:t,'DELETE')"), {"t": table}
            )
        assert not connection.scalar(
            text(
                "SELECT has_column_privilege(current_user,'exam_practice_submissions',"
                "'result_snapshot','UPDATE')"
            )
        )
    assert _legacy_hashes(pg["admin"]) == pg["legacy"]


def test_pg_native_save_submit_review_retry_and_verification(actors: dict) -> None:
    service, principal = actors["service"], actors["principal"]
    catalog = service.catalog(principal, course_id=actors["course_id"])
    assert len(catalog.questions) == 217
    assert {
        q.source_id: q.verification_parts for q in catalog.questions if q.verification_parts
    } == {
        "OS408-SD-Q-TRUE-2017-46": [1],
        "OS408-FS-Q-TRUE-2010-45": [2],
    }
    attempt, submitted = _submit(actors)
    source_id = attempt.questions[0].source_id
    restored = service.get_attempt(principal, attempt.id)
    assert restored.submissions[0]["id"] == submitted["submission_id"]
    assert submitted["formal_score"] is None
    service.mark_reference_view(
        principal, submitted["submission_id"], ReferenceViewRequest(question_source_id=source_id)
    )
    service.self_review(
        principal,
        submitted["submission_id"],
        SelfReviewRequest(question_source_id=source_id, marked_comp=True, note="复习"),
    )
    assert service.review_items(principal, actors["course_id"])
    verified = service.verification(principal, submitted["submission_id"], source_id)
    assert verified["model_called"] is False and verified["formal_score"] is None
    retry = service.create_attempt(
        principal,
        PracticeCreateRequest(
            course_id=actors["course_id"],
            content_version_id=actors["pg"]["version_id"],
            mode="question",
            question_source_id=source_id,
            retry_of_submission_id=submitted["submission_id"],
        ),
    )
    assert not retry.submissions and retry.questions[0].standard_answer is None
    assert _legacy_hashes(actors["pg"]["admin"]) == actors["pg"]["legacy"]


def test_pg_concurrent_draft_has_one_winner(actors: dict) -> None:
    attempt = _practice(actors)
    barrier = Barrier(2)

    def save(value: str) -> str:
        barrier.wait(timeout=10)
        try:
            actors["service"].save_draft(
                actors["principal"],
                attempt.id,
                attempt.questions[0].source_id,
                DraftRequest(expected_revision=0, response={"1": value}),
            )
            return "saved"
        except ExamTrainingError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ("first", "second")))
    assert sorted(results) == ["draft_revision_conflict", "saved"]
    assert actors["service"].get_attempt(actors["principal"], attempt.id).revision == 1


def test_pg_permission_reapply_is_idempotent_and_failure_is_atomic(actors: dict) -> None:
    command_args = actors["pg"]["grant_command"]
    reapplied = subprocess.run(command_args, capture_output=True, text=True, timeout=30)
    assert reapplied.returncode == 0, reapplied.stderr
    with actors["pg"]["admin"].engine.begin() as connection:
        connection.exec_driver_sql(
            "REVOKE UPDATE (self_reviews) ON exam_practice_submissions FROM os_agent_runtime"
        )
    failed = subprocess.run(
        [*command_args, "-c", "SELECT 1 / 0"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert failed.returncode != 0 and "division by zero" in failed.stderr
    with actors["pg"]["admin"].engine.connect() as connection:
        assert not connection.scalar(
            text(
                "SELECT has_column_privilege('os_agent_runtime','exam_practice_submissions',"
                "'self_reviews','UPDATE')"
            )
        )
    restored = subprocess.run(command_args, capture_output=True, text=True, timeout=30)
    assert restored.returncode == 0, restored.stderr
    with actors["pg"]["admin"].engine.connect() as connection:
        assert connection.scalar(
            text(
                "SELECT has_column_privilege('os_agent_runtime','exam_practice_submissions',"
                "'self_reviews','UPDATE')"
            )
        )
    assert _practice(actors).questions
    assert _legacy_hashes(actors["pg"]["admin"]) == actors["pg"]["legacy"]


def test_pg_duplicate_submit_is_idempotent(actors: dict) -> None:
    attempt = _practice(actors)
    actors["service"].save_draft(
        actors["principal"],
        attempt.id,
        attempt.questions[0].source_id,
        DraftRequest(expected_revision=0, response={"1": "独立回答"}),
    )
    barrier = Barrier(2)

    def submit(_: int) -> dict:
        barrier.wait(timeout=10)
        result = actors["service"].submit(
            actors["principal"], attempt.id, SubmitRequest(expected_revision=1), "pg-submit"
        )
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert results[0]["submission_id"] == results[1]["submission_id"]
    assert sum(r.get("idempotent_replay", False) for r in results) == 1
    with actors["pg"]["admin"].session_factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ExamPracticeSubmission)
                .where(
                    ExamPracticeSubmission.attempt_id == attempt.id,
                )
            )
            == 1
        )


@pytest.mark.parametrize("change", ["other_user", "revoked", "binding"])
def test_pg_live_authority_rejects_foreign_revoked_and_retired(actors: dict, change: str) -> None:
    attempt, submitted = _submit(actors)
    principal = actors["principal"]
    expected = "submission_not_found"
    if change == "other_user":
        principal = actors["other"]
    else:
        with actors["pg"]["admin"].session_factory.begin() as db:
            if change == "revoked":
                db.get(AccessToken, principal.access_token_id).status = "revoked"
                expected = "invalid_access_token"
            else:
                db.get(CoursePathContentBinding, actors["binding_id"]).status = "retired"
                expected = "content_generation_changed"
    with pytest.raises(ExamTrainingError, match=expected):
        actors["service"].verification(
            principal, submitted["submission_id"], attempt.questions[0].source_id
        )
    assert _legacy_hashes(actors["pg"]["admin"]) == actors["pg"]["legacy"]


def test_pg_restart_keeps_submissions_and_formal_history(actors: dict) -> None:
    attempt, submitted = _submit(actors)
    with actors["pg"]["admin"].session_factory() as db:
        before = db.get(ExamPracticeSubmission, submitted["submission_id"]).result_snapshot
    actors["pg"]["runtime"].engine.dispose()
    actors["pg"]["admin"].engine.dispose()
    socket = Path(os.environ[SOCKET_ENV]).resolve()
    restarted = subprocess.run(
        [
            "pg_ctl",
            "-D",
            str(socket.parent / "data"),
            "-l",
            str(socket.parent / "server.log"),
            "-m",
            "fast",
            "-o",
            f"-c listen_addresses='' -c unix_socket_permissions=0700 -k {socket} -p 55436",
            "-w",
            "restart",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert restarted.returncode == 0, restarted.stderr
    replacement = ExamTrainingService(
        session_factory=actors["pg"]["runtime"].session_factory,
        settings=actors["pg"]["settings"],
    )
    restored = replacement.get_attempt(actors["principal"], attempt.id)
    assert restored.submissions[0]["id"] == submitted["submission_id"]
    with actors["pg"]["admin"].session_factory() as db:
        assert db.get(ExamPracticeSubmission, submitted["submission_id"]).result_snapshot == before
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 1
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 1
    assert _legacy_hashes(actors["pg"]["admin"]) == actors["pg"]["legacy"]
