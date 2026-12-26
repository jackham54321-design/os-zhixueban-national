from __future__ import annotations

from datetime import timedelta

from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER, FIXTURE_TOKEN
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_school_final_local_api import school_course as _school_course
from test_school_final_progress import command as practice_command

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.core.teacher_progress import TEACHER_PROGRESS_CONSENT_VERSION
from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import (
    Enrollment,
    Role,
    TeacherProgressCohortGrant,
    User,
    UserRole,
)
from os_agent_system.modules.identity import auth
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.identity.models import (
    AccessToken,
    EmailVerificationCode,
    StudentRosterEntry,
)
from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank
from os_agent_system.modules.learning.school_final_progress import EVENT_TYPE, TOPIC_EVENT_TYPE
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    PilotConsentEvent,
)

school_course = _school_course


def enable(client: TestClient, *, roster: bool = True) -> None:
    client.app.state.settings = client.app.state.settings.model_copy(update={
        "student_roster_required": roster,
        "teacher_final_progress_enabled": True,
        "pilot_consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
        "teacher_final_progress_policy_sha256": FIXTURE_CONSENT_POLICY_SHA256,
        "school_final_course_id": load_school_final_bank().course_id,
    })


def add_consent(db, user_id: str, *, version: str = TEACHER_PROGRESS_CONSENT_VERSION,
                decision: str = "granted") -> None:
    db.add(PilotConsentEvent(
        user_id=user_id, consent_version=version, policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        decision=decision, occurred_at=utc_now() + timedelta(seconds=1),
    ))


def test_old_account_matches_after_new_consent_and_keeps_history(
    client: TestClient, database: Database, school_course: str,
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(Enrollment.course_id == school_course))
        db.add(StudentRosterEntry(
            course_id=school_course, student_number="TEST0001", full_name="示例甲",
        ))
    scope = {"course_id": school_course}
    path = "/api/v1/learning/school-final-bank/progress"
    old_practice = practice_command(client, school_course)
    saved_before = client.put(path, json=old_practice)
    assert saved_before.status_code == 200
    enable(client)
    assert client.get(path, params=scope).status_code == 403
    payload = {"student_number": "TEST0001", "full_name": "示例甲"}
    assert client.post("/api/v1/auth/student-roster", json=payload).status_code == 403
    assert client.post("/api/v1/pilot/consents", json={
        "consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
        "policy_sha256": FIXTURE_CONSENT_POLICY_SHA256, "accepted": True,
    }).status_code == 201
    assert client.post("/api/v1/auth/student-roster", json={
        **payload, "full_name": "示例乙",
    }).status_code == 400
    assert client.post("/api/v1/auth/student-roster", json=payload).json() == {"bound": True}
    assert client.get("/api/v1/pilot/status").json()["roster_bound"] is True
    response = client.get(path, params=scope)
    assert response.status_code == 200
    assert response.json()["snapshot"] == saved_before.json()["snapshot"]
    assert response.json()["user_id"] == user_id


def test_teacher_sees_current_class_with_or_without_individual_consent(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    bank = load_school_final_bank()
    enable(client)
    with database.session_factory.begin() as db:
        first = db.scalar(select(Enrollment.user_id).where(Enrollment.course_id == school_course))
        db.scalar(select(Enrollment).where(Enrollment.user_id == first,
                  Enrollment.course_id == school_course)).cohort_code = "A"
        add_consent(db, first)
        db.add(StudentRosterEntry(course_id=school_course, student_number="TEST0001",
                                  full_name="示例甲", bound_user_id=first))
        second = User(email="synthetic-2@example.invalid", display_name="synthetic")
        old = User(email="synthetic-old@example.invalid")
        deleting = User(email="synthetic-delete@example.invalid")
        teacher = User(email="synthetic-teacher@example.invalid")
        db.add_all([second, old, deleting, teacher])
        db.flush()
        teacher_role = Role(code="teacher", name="教师")
        db.add(teacher_role)
        db.flush()
        student_role = db.scalar(select(Role).where(Role.code == "student"))
        for student in (second, old, deleting):
            db.add_all([
                Enrollment(user_id=student.id, course_id=school_course, cohort_code="A"),
                UserRole(user_id=student.id, role_id=student_role.id, scope_type="course",
                         scope_id=school_course),
            ])
        add_consent(db, second.id)
        add_consent(db, old.id, version="pilot-consent-v1")
        add_consent(db, deleting.id)
        db.add_all([
            StudentRosterEntry(course_id=school_course, student_number="TEST0003",
                               full_name="示例丙", bound_user_id=old.id),
            StudentRosterEntry(course_id=school_course, student_number="TEST0004",
                               full_name="示例丁", bound_user_id=deleting.id),
            DataDeletionRequest(user_id=deleting.id, subject_tombstone_sha256="a" * 64,
                                status="pending"),
            UserRole(user_id=teacher.id, role_id=teacher_role.id, scope_type="course",
                     scope_id=school_course),
            TeacherProgressCohortGrant(teacher_id=teacher.id, course_id=school_course,
                                       cohort_code="A"),
            AccessToken(user_id=teacher.id, label="synthetic",
                        token_digest=digest_access_token("synthetic-teacher", FIXTURE_PEPPER),
                        expires_at=utc_now() + timedelta(hours=1)),
        ])
        question = bank.questions[0].id
        db.add_all([
            LearningEvent(user_id=first, event_type=TOPIC_EVENT_TYPE,
                          payload={"course_id": school_course, "bank_sha256": BANK_SHA256,
                                   "topic_id": bank.topics[0].id, "revision": 1,
                                   "completed": True}),
            LearningEvent(user_id=first, event_type=EVENT_TYPE,
                          payload={"course_id": school_course, "bank_sha256": BANK_SHA256,
                                   "snapshot": {"question_ids": [question], "responses": {
                                       question: {"answer": "PRIVATE_ANSWER", "checked": True}}}}),
        ])
    enable(client, roster=False)
    client.headers["Authorization"] = "Bearer synthetic-teacher"
    response = client.get("/api/v1/teacher/final-progress", params={"course_id": school_course})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["registered_total"] == 4 and result["visible_total"] == 3
    matched = next(row for row in result["students"] if row["student_number"] == "TEST0001")
    assert matched["full_name"] == "示例甲"
    assert matched["summary"]["completed_topic_ids"] == [bank.topics[0].id]
    assert matched["summary"]["answered_questions"] == 1
    assert matched["summary"]["checked_questions"] == 1
    assert len(result["students"]) == 3
    assert "PRIVATE_ANSWER" not in response.text and "example.invalid" not in response.text
    assert "示例丙" in response.text and "示例丁" not in response.text
    assert result["cohorts"] == ["A"] and result["cohort_code"] == "A"
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/api/v1/teacher/final-progress", params={
        "course_id": school_course, "cohort_code": "B",
    }).status_code == 403
    assert client.get("/api/v1/teacher/final-progress", params={
        "course_id": seeded_ids["course_id"],
    }).status_code == 403
    client.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
    assert client.get("/api/v1/teacher/final-progress", params={
        "course_id": school_course,
    }).status_code == 403


def test_notice_only_learning_preserves_existing_progress_without_new_consent(
    client: TestClient, database: Database, school_course: str,
) -> None:
    scope = {"course_id": school_course}
    progress_path = "/api/v1/learning/school-final-bank/progress"
    saved = client.put(progress_path, json=practice_command(client, school_course))
    assert saved.status_code == 200
    client.app.state.settings = client.app.state.settings.model_copy(update={
        "learning_notice_only": True,
    })
    with database.session_factory.begin() as db:
        consent = db.scalar(select(PilotConsentEvent))
        consent.consent_version = "historical-fixture"
    status = client.get("/api/v1/pilot/status").json()
    assert status["learning_access_allowed"] is True
    assert status["current_consent_granted"] is False
    assert client.get(progress_path, params=scope).json() == saved.json()
    assert client.get("/api/v1/pilot/teacher-disclosure", params=scope).status_code == 404


def test_new_registration_is_atomic_and_requires_notice_and_matching_roster(
    client: TestClient, database: Database, school_course: str,
) -> None:
    email = "synthetic-register@example.invalid"
    with database.session_factory.begin() as db:
        db.add_all([
            StudentRosterEntry(course_id=school_course, student_number="TEST0020",
                               full_name="示例庚"),
            EmailVerificationCode(
                email=email, purpose="register", delivery_status="sent",
                code_digest=auth.digest_verification_code(email, "123456", pepper=FIXTURE_PEPPER),
                expires_at=utc_now() + timedelta(minutes=15),
            ),
        ])
    enable(client)
    payload = {
        "email": email, "email_code": "123456", "password": "DemoPass2026!",
        "course_code": "SCHOOL-LOCAL", "student_number": "TEST0020", "full_name": "示例庚",
        "consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
        "policy_sha256": FIXTURE_CONSENT_POLICY_SHA256, "accepted": True,
    }
    policy = client.get("/api/v1/auth/registration-policy")
    assert policy.status_code == 200 and policy.json()["required"] is True
    no_consent = client.post("/api/v1/auth/register", json={**payload, "accepted": False})
    assert no_consent.status_code == 422
    mismatch = client.post("/api/v1/auth/register", json={**payload, "full_name": "示例辛"})
    assert mismatch.status_code == 400
    with database.session_factory() as db:
        assert db.scalar(select(User.id).where(User.email == email)) is None
        assert db.scalar(select(EmailVerificationCode.used_at).where(
            EmailVerificationCode.email == email
        )) is None
    registered = client.post("/api/v1/auth/register", json={**payload, "course_code": "OS-TEST"})
    assert registered.status_code == 200, registered.text
    with database.session_factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == email))
        assert list(db.scalars(select(Enrollment.course_id).where(
            Enrollment.user_id == user_id
        ))) == [school_course]
    client.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    status = client.get("/api/v1/pilot/status").json()
    assert status["current_consent_granted"] and status["roster_bound"]


def test_student_teacher_dual_role_does_not_bypass_student_roster_gate(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(Enrollment.course_id == school_course))
        teacher_role = Role(code="teacher", name="教师")
        db.add(teacher_role)
        db.flush()
        db.add(UserRole(user_id=user_id, role_id=teacher_role.id, scope_type="course",
                        scope_id=seeded_ids["course_id"]))
    enable(client)
    assert client.get("/api/v1/pilot/status").json()["roster_required"] is True
    response = client.get("/api/v1/learning/school-final-bank", params={"course_id": school_course})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "student_roster_binding_required"
    assert client.get("/api/v1/teacher/cohort-stats", params={
        "course_id": seeded_ids["course_id"],
    }).status_code == 200


def test_matching_an_existing_student_binds_only_the_target_course(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(Enrollment.course_id == school_course))
        add_consent(db, user_id)
        db.add_all([
            StudentRosterEntry(course_id=school_course, student_number="TEST0021",
                               full_name="示例辛"),
            StudentRosterEntry(course_id=seeded_ids["course_id"], student_number="TEST0021",
                               full_name="示例辛"),
        ])
    enable(client)
    result = client.post("/api/v1/auth/student-roster", json={
        "student_number": "TEST0021", "full_name": "示例辛",
    })
    assert result.status_code == 200
    with database.session_factory() as db:
        entries = list(db.scalars(select(StudentRosterEntry).where(
            StudentRosterEntry.student_number == "TEST0021"
        )))
        assert len(entries) == 2
        target = next(row for row in entries if row.course_id == school_course)
        assert target.bound_user_id == user_id
        assert next(row for row in entries if row.course_id != school_course).bound_user_id is None


def test_other_course_binding_does_not_satisfy_target_roster_gate(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(Enrollment.course_id == school_course))
        add_consent(db, user_id)
        db.add(StudentRosterEntry(course_id=seeded_ids["course_id"], student_number="TEST0022",
                                  full_name="示例壬", bound_user_id=user_id))
    enable(client)
    assert client.get("/api/v1/pilot/status").json()["roster_bound"] is False
    response = client.get("/api/v1/learning/school-final-bank", params={"course_id": school_course})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "student_roster_binding_required"


def test_student_only_in_another_course_is_not_blocked_by_target_roster(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db:
        student = User(email="other-course@example.invalid")
        db.add(student)
        db.flush()
        role_id = db.scalar(select(Role.id).where(Role.code == "student"))
        db.add_all([
            Enrollment(user_id=student.id, course_id=seeded_ids["course_id"]),
            UserRole(user_id=student.id, role_id=role_id, scope_type="course",
                     scope_id=seeded_ids["course_id"]),
            AccessToken(user_id=student.id, label="synthetic",
                        token_digest=digest_access_token("other-course", FIXTURE_PEPPER),
                        expires_at=utc_now() + timedelta(hours=1)),
        ])
        add_consent(db, student.id)
    enable(client)
    client.headers["Authorization"] = "Bearer other-course"
    assert "roster_required" not in client.get("/api/v1/pilot/status").json()
    response = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert response.status_code == 201, response.text


def test_roster_configuration_missing_target_course_fails_closed(
    client: TestClient, school_course: str,
) -> None:
    enable(client)
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_course_id": None}
    )
    assert client.get("/api/v1/auth/registration-policy").status_code == 503
    assert client.get("/api/v1/learning/school-final-bank", params={
        "course_id": school_course,
    }).status_code == 503
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_course_id": "00000000-0000-0000-0000-000000000001"}
    )
    assert client.get("/api/v1/auth/registration-policy").status_code == 503
    assert client.get("/api/v1/pilot/status").status_code == 503
    assert client.get("/api/v1/learning/school-final-bank", params={
        "course_id": school_course,
    }).status_code == 503


def test_enrollment_without_target_student_role_cannot_claim_roster(
    client: TestClient, database: Database, school_course: str, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db:
        student = User(email="unscoped@example.invalid")
        db.add(student)
        db.flush()
        user_id = student.id
        role_id = db.scalar(select(Role.id).where(Role.code == "student"))
        token = AccessToken(user_id=user_id, label="synthetic",
                            token_digest=digest_access_token("unscoped", FIXTURE_PEPPER),
                            expires_at=utc_now() + timedelta(hours=1))
        db.add_all([
            Enrollment(user_id=user_id, course_id=school_course),
            UserRole(user_id=user_id, role_id=role_id, scope_type="course",
                     scope_id=seeded_ids["course_id"]),
            StudentRosterEntry(course_id=school_course, student_number="TEST0023",
                               full_name="示例癸"),
            token,
        ])
        add_consent(db, user_id)
        db.flush()
        token_id = token.id
    enable(client)
    client.headers["Authorization"] = "Bearer unscoped"
    assert client.post("/api/v1/auth/student-roster", json={
        "student_number": "TEST0023", "full_name": "示例癸",
    }).status_code == 403
    with database.session_factory.begin() as db:
        result = IdentityDatabaseApi(db).bind_student_roster(
            user_id=user_id, access_token_id=token_id, course_id=school_course,
            student_number="TEST0023", full_name="示例癸",
            consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
            policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        )
        assert result == "not_matched"
