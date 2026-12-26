"""Real least-privilege PG contracts and compatible rollback without restoring old DB."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier, local
from uuid import uuid4

import pytest
from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from test_exam_training_postgres_integration import _legacy_hashes
from test_exam_training_postgres_integration import pg as pg

import os_agent_system
from os_agent_system.core.security import digest_access_token
from os_agent_system.core.types import utc_now
from os_agent_system.main import create_app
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
from os_agent_system.modules.learning import school_final_progress as service
from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank
from os_agent_system.modules.pilot.models import PilotConsentEvent

PATH = "/api/v1/learning/school-final-bank/progress"


@pytest.fixture
def school(pg, tmp_path):
    course_id = str(uuid4())
    tokens = ["isolated-final-A-" + uuid4().hex, "isolated-final-B-" + uuid4().hex]
    with pg["admin"].session_factory.begin() as db:
        users = [
            User(display_name="isolated final account A"),
            User(display_name="isolated final account B"),
        ]
        version = ContentVersion(
            label="school-final-fixture-" + uuid4().hex,
            workbook_sha256=uuid4().hex * 2,
            assets_sha256=uuid4().hex * 2,
            source_workbook="/fixture/school.xlsx",
            source_assets="/fixture/assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        db.add_all([*users, version])
        db.flush()
        course = Course(
            id=course_id,
            code="SF-" + uuid4().hex[:10],
            title="school final fixture",
            current_content_version_id=version.id,
        )
        db.add(course)
        db.flush()
        db.add(
            CoursePathContentBinding(
                course_id=course_id,
                path_type="course_current",
                status="active",
                content_version_id=version.id,
            )
        )
        role = db.scalar(select(Role).where(Role.code == "student"))
        if role is None:
            role = Role(code="student", name="student")
            db.add(role)
            db.flush()
        for user, token in zip(users, tokens, strict=True):
            db.add_all(
                [
                    Enrollment(user_id=user.id, course_id=course_id),
                    UserRole(
                        user_id=user.id, role_id=role.id, scope_type="course", scope_id=course_id
                    ),
                    AccessToken(
                        user_id=user.id,
                        label="final-pg-fixture",
                        token_digest=digest_access_token(token, FIXTURE_PEPPER),
                        expires_at=utc_now() + timedelta(hours=1),
                    ),
                    PilotConsentEvent(
                        user_id=user.id,
                        consent_version="pilot-consent-v1",
                        policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
                        decision="granted",
                        adult_confirmed=True,
                    ),
                ]
            )
        user_ids = [user.id for user in users]
    settings = pg["settings"].model_copy(
        update={
            "school_final_bank_enabled": True,
            "school_final_course_id": course_id,
            "school_final_bank_sha256": BANK_SHA256,
            "auth_token_pepper": SecretStr(FIXTURE_PEPPER),
        }
    )
    with TestClient(create_app(settings=settings, database=pg["runtime"])) as client:
        client.headers["Authorization"] = "Bearer " + tokens[0]
        yield {
            "client": client,
            "users": user_ids,
            "tokens": tokens,
            "course": course_id,
            "settings": settings,
            "version": version.id,
        }


def payload(school, *, revision=0, answer="A's self-check solution"):
    return {
        "course_id": school["course"],
        "topic_id": "bridge",
        "practice_mode": "independent",
        "bank_sha256": BANK_SHA256,
        "expected_revision": revision,
        "snapshot": {
            "selection": None,
            "question_ids": ["SF-PROBLEM-bridge"],
            "responses": {"SF-PROBLEM-bridge": {"answer": answer, "checked": False}},
        },
    }


def test_pg_runtime_auth_account_isolation_and_numeric_revisions(pg, school):
    if installed_root := os.environ.get("OS_AGENT_INSTALLED_WHEEL_ROOT"):
        assert Path(os_agent_system.__file__).resolve().is_relative_to(Path(installed_root))
    client = school["client"]
    old = _legacy_hashes(pg["admin"])
    for revision in range(12):
        response = client.put(
            PATH, json=payload(school, revision=revision, answer=f"self-check step {revision}")
        )
        assert response.status_code == 200, response.text
        assert response.json()["formal_grading"] is False
    scope = {
        key: value
        for key, value in payload(school).items()
        if key in ("course_id", "topic_id", "practice_mode")
    }
    saved = client.get(PATH, params=scope).json()
    assert saved["revision"] == 12
    client.headers["Authorization"] = "Bearer " + school["tokens"][1]
    assert client.get(PATH, params=scope).json()["snapshot"] is None
    assert (
        client.put(PATH, json=payload(school, answer="B's distinct solution")).json()["revision"]
        == 1
    )
    client.headers["Authorization"] = "Bearer " + school["tokens"][0]
    assert client.get(PATH, params=scope).json() == saved
    client.headers.pop("Authorization")
    assert client.get(PATH, params=scope).status_code == 401
    assert _legacy_hashes(pg["admin"]) == old


@pytest.mark.parametrize("enabled", [True, False])
def test_pg_bound_course_never_creates_legacy_final_sessions(pg, school, enabled):
    client = school["client"]
    old = _legacy_hashes(pg["admin"])
    client.app.state.settings = school["settings"].model_copy(
        update={"school_final_bank_enabled": enabled}
    )
    for stage in ("FINAL-REVIEW", "FINAL-REVIEW-CHAPTER-1"):
        response = client.post("/api/v1/learning/sessions", json={
            "course_id": school["course"], "content_version_id": school["version"],
            "stage_source_id": stage,
        })
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    assert _legacy_hashes(pg["admin"]) == old


@pytest.mark.parametrize("same_answer", [False, True])
def test_pg_two_sessions_conflict_or_idempotent_without_lost_answer(
    pg, school, monkeypatch, same_answer
):
    barrier, calls = Barrier(2), local()
    original = service._latest

    def synchronized(*args):
        result = original(*args)
        if not getattr(calls, "started", False):
            calls.started = True
            barrier.wait(timeout=15)
        return result

    monkeypatch.setattr(service, "_latest", synchronized)
    bank = load_school_final_bank().model_copy(update={"course_id": school["course"]})

    def write(answer):
        with pg["runtime"].session_factory.begin() as db:
            try:
                result = service.save_progress(
                    db,
                    school["users"][0],
                    service.PracticeSave.model_validate(payload(school, answer=answer)),
                    bank,
                )
                return 200, result.snapshot.responses["SF-PROBLEM-bridge"].answer
            except HTTPException as error:
                assert error.status_code == 409
                return error.status_code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["winner A", "winner A" if same_answer else "winner B"]))
    assert sorted(status for status, _ in results) == ([200, 200] if same_answer else [200, 409])
    with pg["admin"].session_factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(LearningEvent)
                .where(
                    LearningEvent.user_id == school["users"][0],
                    LearningEvent.event_type == service.EVENT_TYPE,
                )
            )
            == 1
        )


def test_pg_compatible_rollback_disables_new_entry_keeps_new_answers_and_old_pool_closed(
    pg, school
):
    client = school["client"]
    old = _legacy_hashes(pg["admin"])
    scope = {
        key: value
        for key, value in payload(school).items()
        if key in ("course_id", "topic_id", "practice_mode")
    }
    saved = client.put(PATH, json=payload(school, answer="new answer written after release")).json()
    assert saved["revision"] == 1
    client.app.state.settings = school["settings"].model_copy(
        update={"school_final_bank_enabled": False}
    )
    assert client.get(PATH, params=scope).status_code == 404
    legacy = client.get("/api/v1/learning/final-review", params={"course_id": school["course"]})
    assert (
        legacy.status_code == 409
        and legacy.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    )
    with pg["runtime"].engine.connect() as connection:
        assert connection.scalar(text("SELECT current_user")) == "os_agent_runtime"
        assert not connection.scalar(
            text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")
        )
    # A new app/client represents restoring the compatible candidate after fallback.
    with TestClient(create_app(settings=school["settings"], database=pg["runtime"])) as restarted:
        restarted.headers["Authorization"] = "Bearer " + school["tokens"][0]
        assert restarted.get(PATH, params=scope).json() == saved
    assert _legacy_hashes(pg["admin"]) == old
