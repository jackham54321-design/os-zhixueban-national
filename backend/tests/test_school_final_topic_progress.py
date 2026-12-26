from __future__ import annotations

from datetime import timedelta

from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_school_final_local_api import school_course as _school_course

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.core.teacher_progress import TEACHER_PROGRESS_CONSENT_VERSION
from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import Enrollment, Role, User, UserRole
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256
from os_agent_system.modules.pilot.models import PilotConsentEvent

school_course = _school_course
PATH = "/api/v1/learning/school-final-bank/topic-progress"


def enable(client: TestClient) -> None:
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_topic_progress_enabled": True,
                "pilot_consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
                "teacher_final_progress_policy_sha256": FIXTURE_CONSENT_POLICY_SHA256}
    )
    with client.app.state.database.session_factory.begin() as db:
        for user_id in db.scalars(select(PilotConsentEvent.user_id).distinct()):
            db.add(PilotConsentEvent(
                user_id=user_id, consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                policy_sha256=FIXTURE_CONSENT_POLICY_SHA256, decision="granted",
                occurred_at=utc_now() + timedelta(seconds=1),
            ))


def test_explicit_marker_is_optional_versioned_and_reversible(
    client: TestClient, school_course: str
) -> None:
    scope = {"course_id": school_course, "topic_id": "os-functions"}
    assert client.get(PATH, params=scope).status_code == 404
    enable(client)
    initial = client.get(PATH, params=scope)
    assert initial.status_code == 200
    assert initial.json()["revision"] == 0 and initial.json()["saved_at"] is None
    assert initial.json()["completed"] is False  # No marker is not proof of not learning.
    payload = {**scope, "bank_sha256": BANK_SHA256, "expected_revision": 0, "completed": True}
    first = client.put(PATH, json=payload)
    assert first.status_code == 200 and first.json()["completed"] is True
    assert first.json()["revision"] == 1
    assert client.put(PATH, json=payload).json() == first.json()  # Lost response replay.
    stale = client.put(PATH, json={**payload, "completed": False})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "school_final_progress_conflict"
    undone = client.put(PATH, json={**payload, "expected_revision": 1, "completed": False})
    assert undone.status_code == 200
    assert undone.json()["revision"] == 2 and undone.json()["completed"] is False
    assert client.get(PATH, params=scope).json() == undone.json()


def test_rejects_unknown_topic_bank_and_forged_user(
    client: TestClient, school_course: str
) -> None:
    enable(client)
    payload = {"course_id": school_course, "topic_id": "os-functions", "bank_sha256": BANK_SHA256,
               "expected_revision": 0, "completed": True}
    assert client.put(PATH, json={**payload, "topic_id": "not-a-topic"}).status_code == 404
    assert client.put(PATH, json={**payload, "bank_sha256": "0" * 64}).status_code == 409
    assert client.put(PATH, json={**payload, "user_id": "somebody-else"}).status_code == 422
    assert client.put(PATH, json={**payload, "completed": "true"}).status_code == 422


def test_topic_marks_do_not_cross_student_accounts(
    client: TestClient, database: Database, school_course: str
) -> None:
    enable(client)
    payload = {"course_id": school_course, "topic_id": "os-functions", "bank_sha256": BANK_SHA256,
               "expected_revision": 0, "completed": True}
    assert client.put(PATH, json=payload).status_code == 200
    token = "fixture-topic-second-student"
    with database.session_factory.begin() as db:
        student = User(display_name="合成学生")
        db.add(student)
        db.flush()
        role = db.scalar(select(Role).where(Role.code == "student"))
        db.add_all([
            Enrollment(user_id=student.id, course_id=school_course),
            UserRole(
                user_id=student.id, role_id=role.id, scope_type="course", scope_id=school_course
            ),
            PilotConsentEvent(user_id=student.id, consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                              policy_sha256=FIXTURE_CONSENT_POLICY_SHA256, decision="granted"),
            AccessToken(
                user_id=student.id, label="fixture",
                token_digest=digest_access_token(token, FIXTURE_PEPPER),
                expires_at=utc_now() + timedelta(hours=1),
            ),
        ])
    client.headers["Authorization"] = f"Bearer {token}"
    result = client.get(PATH, params={"course_id": school_course, "topic_id": "os-functions"})
    assert result.status_code == 200
    assert result.json()["revision"] == 0 and result.json()["saved_at"] is None


def test_student_marker_remains_available_without_teacher_disclosure(
    client: TestClient, school_course: str,
) -> None:
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_topic_progress_enabled": True}
    )
    response = client.get(PATH, params={"course_id": school_course, "topic_id": "os-functions"})
    assert response.status_code == 200
