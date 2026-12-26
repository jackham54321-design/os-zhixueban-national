from __future__ import annotations

from copy import deepcopy
from datetime import timedelta

import pytest
from conftest import FIXTURE_PEPPER
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_school_final_local_api import school_course as _school_course

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import (
    ContentVersion,
    CoursePathContentBinding,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import LearningEvent, QuestionAttempt, StageAttempt
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank
from os_agent_system.modules.learning.school_final_progress import (
    EVENT_TYPE,
    PracticeSave,
    PracticeScope,
    read_progress,
    save_progress,
)

PATH = "/api/v1/learning/school-final-bank/progress"
school_course = _school_course


def command(client: TestClient, course: str) -> dict:
    selection = {"course_id": course, "mode": "foundation", "question_count": 8, "random_seed": 17}
    result = client.post("/api/v1/learning/school-final-bank/select", json=selection).json()
    ids = [q["id"] for q in result["questions"]]
    return {
        "course_id": course,
        "topic_id": "",
        "practice_mode": "default",
        "bank_sha256": BANK_SHA256,
        "expected_revision": 0,
        "snapshot": {
            "selection": selection,
            "question_ids": ids,
            "responses": {ids[0]: {"answer": "A", "checked": True}},
        },
    }


def test_round_trip_new_login_token_keeps_self_check_and_old_records(
    client: TestClient,
    database: Database,
    school_course: str,
) -> None:
    payload = command(client, school_course)
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        original = LearningEvent(
            user_id=user_id, event_type="legacy_fixture", payload={"old": True}
        )
        db.add(original)
        db.flush()
        original_id = original.id
    result = client.put(PATH, json=payload)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved["revision"] == 1 and saved["formal_grading"] is False
    assert saved["snapshot"]["responses"] == payload["snapshot"]["responses"]
    replacement = "test-school-final-new-session"
    with database.session_factory.begin() as db:
        db.add(
            AccessToken(
                user_id=user_id,
                label="test-new-login",
                token_digest=digest_access_token(replacement, FIXTURE_PEPPER),
                expires_at=utc_now() + timedelta(hours=1),
            )
        )
    client.headers["Authorization"] = f"Bearer {replacement}"
    reread = client.get(PATH, params={"course_id": school_course})
    assert reread.status_code == 200 and reread.json() == saved
    with database.session_factory() as db:
        assert db.get(LearningEvent, original_id).payload == {"old": True}
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0


def test_users_and_scope_have_independent_revisions(
    client: TestClient,
    database: Database,
    school_course: str,
) -> None:
    bank = load_school_final_bank()
    payload = command(client, school_course)
    assert client.put(PATH, json=payload).status_code == 200
    with database.session_factory.begin() as db:
        other = User(email="separate-school-student@example.test")
        db.add(other)
        db.flush()
        scope = PracticeScope(course_id=school_course)
        assert read_progress(db, other.id, scope, bank).revision == 0
        saved = save_progress(db, other.id, PracticeSave.model_validate(payload), bank)
        assert saved.revision == 1 and saved.user_id == other.id
    independent = client.get(
        PATH,
        params={"course_id": school_course, "topic_id": "bridge", "practice_mode": "independent"},
    ).json()
    assert independent["revision"] == 0 and independent["snapshot"] is None
    assert client.put(PATH, json={**payload, "user_id": "someone-else"}).status_code == 422


def test_lost_ack_replay_is_idempotent_but_stale_different_write_conflicts(
    client: TestClient,
    database: Database,
    school_course: str,
) -> None:
    payload = command(client, school_course)
    first = client.put(PATH, json=payload)
    assert first.status_code == 200
    assert client.put(PATH, json=payload).json() == first.json()
    changed = deepcopy(payload)
    key = payload["snapshot"]["question_ids"][0]
    changed["snapshot"]["responses"][key] = {"answer": "B", "checked": False}
    assert (
        client.put(PATH, json=changed).json()["detail"]["code"] == "school_final_progress_conflict"
    )
    assert client.get(PATH, params={"course_id": school_course}).json() == first.json()
    changed["expected_revision"] = 1
    assert client.put(PATH, json=changed).json()["revision"] == 2
    with database.session_factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(LearningEvent)
                .where(LearningEvent.event_type == EVENT_TYPE)
            )
            == 2
        )


@pytest.mark.parametrize(
    "change", ["question", "answer", "blank_checked", "course", "grade", "digest"]
)
def test_rejects_foreign_questions_forged_scores_invalid_answers_and_versions(
    client: TestClient,
    school_course: str,
    change: str,
) -> None:
    payload = command(client, school_course)
    key = payload["snapshot"]["question_ids"][0]
    if change == "question":
        payload["snapshot"]["question_ids"][0] = "OLD-NETWORK-QUESTION"
    elif change == "answer":
        payload["snapshot"]["responses"][key]["answer"] = "not-an-option"
    elif change == "blank_checked":
        payload["snapshot"]["responses"][key]["answer"] = " "
    elif change == "course":
        payload["snapshot"]["selection"]["course_id"] = "foreign-course"
    elif change == "grade":
        payload["snapshot"]["score"] = 100
    else:
        payload["bank_sha256"] = "0" * 64
    assert client.put(PATH, json=payload).status_code == (409 if change == "digest" else 422)
    assert client.get(PATH, params={"course_id": school_course}).json()["revision"] == 0


def test_all_original_big_questions_and_four_variants_can_resume(
    client: TestClient,
    school_course: str,
) -> None:
    bank = load_school_final_bank()
    scopes = [(q.original_id, "independent", q.id) for q in bank.questions if q.kind == "problem"]
    scopes += [
        (slug, "variant", "SF-VARIANT-" + slug)
        for slug in ["pipeline", "file-directory", "file-linked", "file-bitmap"]
    ]
    for slug, mode, question_id in scopes:
        scope = {"course_id": school_course, "topic_id": slug, "practice_mode": mode}
        snapshot = {
            "selection": None,
            "question_ids": [question_id],
            "responses": {
                question_id: {"answer": "完整过程\nP(resource);\nV(resource);", "checked": True}
            },
        }
        payload = {
            **scope,
            "bank_sha256": BANK_SHA256,
            "expected_revision": 0,
            "snapshot": snapshot,
        }
        result = client.put(PATH, json=payload)
        assert result.status_code == 200, result.text
        assert client.get(PATH, params=scope).json()["snapshot"] == snapshot
        assert result.json()["formal_grading"] is False


def test_closed_flag_and_revoked_enrollment_block_reads_and_writes(
    client: TestClient,
    database: Database,
    school_course: str,
) -> None:
    payload = command(client, school_course)
    assert client.put(PATH, json=payload).status_code == 200
    settings = client.app.state.settings
    client.app.state.settings = settings.model_copy(
        update={"school_final_local_bank_enabled": False}
    )
    assert client.get(PATH, params={"course_id": school_course}).status_code == 404
    assert client.put(PATH, json=payload).status_code == 404
    client.app.state.settings = settings
    with database.session_factory.begin() as db:
        db.scalar(
            select(Enrollment).where(Enrollment.course_id == school_course)
        ).status = "inactive"
    assert client.get(PATH, params={"course_id": school_course}).status_code == 403
    assert client.put(PATH, json=payload).status_code == 403


def test_scope_limits_written_length_and_does_not_mix_topic_selection(
    client: TestClient,
    school_course: str,
) -> None:
    payload = command(client, school_course)
    assert client.put(PATH, json={**payload, "topic_id": "foreign"}).status_code == 404
    assert client.put(PATH, json={**payload, "topic_id": "bridge"}).status_code == 422
    assert (
        client.get(
            PATH, params={"course_id": school_course, "practice_mode": "variant"}
        ).status_code
        == 422
    )
    selection = {
        "course_id": school_course,
        "mode": "writing",
        "question_count": 1,
        "random_seed": 17,
        "topic_ids": ["process-thread"],
    }
    selected = client.post("/api/v1/learning/school-final-bank/select", json=selection).json()
    question_id = selected["questions"][0]["id"]
    payload = {
        "course_id": school_course,
        "topic_id": "process-thread",
        "practice_mode": "scope",
        "bank_sha256": BANK_SHA256,
        "expected_revision": 0,
        "snapshot": {
            "selection": selection,
            "question_ids": [question_id],
            "responses": {question_id: {"answer": "a" * 2001, "checked": False}},
        },
    }
    assert client.put(PATH, json=payload).status_code == 422
    payload["snapshot"]["responses"][question_id]["answer"] = "只作自查，不自动给分"
    assert client.put(PATH, json=payload).status_code == 200


def test_readonly_draft_previewer_cannot_write_self_check_records(
    client: TestClient,
    database: Database,
    school_course: str,
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        binding = db.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == school_course,
                CoursePathContentBinding.status == "active",
            )
        )
        version = db.get(ContentVersion, binding.content_version_id)
        version.status, version.teacher_approved = "staging", False
        binding.status = "retired"
        db.add(
            CoursePathContentBinding(
                course_id=school_course,
                path_type="course_current",
                status="draft",
                content_version_id=version.id,
            )
        )
        role = Role(code="content_previewer", name="只读预览")
        db.add(role)
        db.flush()
        db.add(
            UserRole(
                user_id=user_id, role_id=role.id, scope_type="content_version", scope_id=version.id
            )
        )
    payload = command(client, school_course)
    assert client.get(PATH, params={"course_id": school_course}).status_code == 200
    response = client.put(PATH, json=payload)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "teacher_review_read_only"
    assert client.get(PATH, params={"course_id": school_course}).json()["revision"] == 0
