"""Restricted-role checks against the retained, isolated PostgreSQL test cluster."""
from __future__ import annotations

import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import partial
from pathlib import Path
from threading import Barrier

import pytest
from conftest import FIXTURE_CONSENT_DOCUMENT, FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import ProgrammingError
from test_exam_training_postgres_integration import pg as pg

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.core.teacher_progress import TEACHER_PROGRESS_CONSENT_VERSION
from os_agent_system.core.types import utc_now
from os_agent_system.main import create_identity_app, create_runtime_app
from os_agent_system.modules.content.models import (
    Course,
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
from os_agent_system.modules.identity.roster_import import import_roster
from os_agent_system.modules.learning import teacher_final_progress as teacher_progress
from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank
from os_agent_system.modules.learning.school_final_progress import EVENT_TYPE
from os_agent_system.modules.pilot.models import PilotConsentEvent


def test_pg_roster_privileges_and_course_teacher_view(pg, tmp_path, monkeypatch):
    bank = load_school_final_bank()
    with pg["admin"].session_factory.begin() as db:
        student, teacher, outsider = User(), User(), User()
        course = Course(code="SYNTHETIC-ROSTER", title="虚构课程")
        other_course = Course(code="SYNTHETIC-OTHER", title="另一虚构课程")
        student_role = db.scalar(select(Role).where(Role.code == "student"))
        if student_role is None:
            student_role = Role(code="student", name="student")
            db.add(student_role)
        teacher_role = db.scalar(select(Role).where(Role.code == "teacher"))
        if teacher_role is None:
            teacher_role = Role(code="teacher", name="teacher")
            db.add(teacher_role)
        db.add_all([student, teacher, outsider, course, other_course])
        db.flush()
        student_id, course_id, other_course_id = student.id, course.id, other_course.id
        outsider_id = outsider.id
        outsider_token = AccessToken(
            user_id=outsider.id, label="synthetic", expires_at=utc_now() + timedelta(hours=1),
            token_digest=digest_access_token("synthetic-unscoped", FIXTURE_PEPPER),
        )
        db.add_all([
            Enrollment(user_id=student.id, course_id=course.id, cohort_code="A"),
            Enrollment(user_id=student.id, course_id=other_course.id),
            Enrollment(user_id=outsider.id, course_id=course.id),
            UserRole(user_id=student.id, role_id=student_role.id, scope_type="course",
                     scope_id=course.id),
            UserRole(user_id=outsider.id, role_id=student_role.id, scope_type="course",
                     scope_id=other_course.id),
            UserRole(user_id=teacher.id, role_id=teacher_role.id, scope_type="course",
                     scope_id=course.id),
            TeacherProgressCohortGrant(teacher_id=teacher.id, course_id=course.id, cohort_code="A"),
            StudentRosterEntry(course_id=course.id, student_number="TEST0001", full_name="示例甲"),
            StudentRosterEntry(course_id=other_course.id, student_number="TEST0001",
                               full_name="示例甲"),
            StudentRosterEntry(course_id=course.id, student_number="TEST0002", full_name="示例乙"),
            StudentRosterEntry(course_id=course.id, student_number="TEST0004", full_name="示例丁"),
            EmailVerificationCode(
                email="new@example.invalid", purpose="register", delivery_status="sent",
                code_digest=auth.digest_verification_code("new@example.invalid", "123456",
                                                          pepper=FIXTURE_PEPPER),
                expires_at=utc_now() + timedelta(minutes=15),
            ),
            PilotConsentEvent(user_id=student.id, consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                              policy_sha256=FIXTURE_CONSENT_POLICY_SHA256, decision="granted"),
            PilotConsentEvent(user_id=outsider.id, consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                              policy_sha256=FIXTURE_CONSENT_POLICY_SHA256, decision="granted"),
            outsider_token,
            AccessToken(user_id=student.id, label="synthetic",
                        expires_at=utc_now() + timedelta(hours=1),
                        token_digest=digest_access_token("synthetic-student", FIXTURE_PEPPER)),
            AccessToken(user_id=teacher.id, label="synthetic",
                        expires_at=utc_now() + timedelta(hours=1),
                        token_digest=digest_access_token("synthetic-teacher", FIXTURE_PEPPER)),
            LearningEvent(user_id=student.id, event_type=EVENT_TYPE,
                          payload={"course_id": course.id, "bank_sha256": BANK_SHA256,
                                   "snapshot": {"question_ids": [bank.questions[0].id],
                                                "responses": {bank.questions[0].id: {
                                                    "answer": "PRIVATE_ANSWER", "checked": True,
                                                }}}}),
        ])
        db.flush()
        outsider_token_id = outsider_token.id
        teacher_id = teacher.id
        teacher_token_id = db.scalar(select(AccessToken.id).where(
            AccessToken.user_id == teacher_id,
        ))
    notice = tmp_path / "synthetic-notice.md"
    notice.write_text(FIXTURE_CONSENT_DOCUMENT, encoding="utf-8")
    settings = pg["settings"].model_copy(update={
        "pilot_consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
        "pilot_consent_document_file": notice,
        "pilot_consent_policy_sha256": FIXTURE_CONSENT_POLICY_SHA256,
        "teacher_final_progress_policy_sha256": FIXTURE_CONSENT_POLICY_SHA256,
        "teacher_final_progress_enabled": True,
        "student_roster_required": True,
        "school_final_bank_enabled": True,
        "school_final_course_id": course_id,
        "school_final_bank_sha256": BANK_SHA256,
        "auth_token_pepper": SecretStr(FIXTURE_PEPPER),
    })
    identity = Database(pg["admin"].engine.url.set(username="os_agent_identity"))
    provision = Database(pg["admin"].engine.url.set(username="os_agent_provision"))
    try:
        with pg["runtime"].engine.connect() as conn:
            assert not conn.scalar(text(
                "SELECT has_table_privilege(current_user, 'student_roster_entries', 'SELECT')"
            ))
        with pg["runtime"].session_factory() as db:
            assert IdentityDatabaseApi(db).teacher_roster_identities(
                user_id=teacher_id, access_token_id=teacher_token_id, course_id=course_id,
                student_ids=[student_id], cohort_code="B",
            ) == {}
            with pytest.raises(ProgrammingError, match="permission denied"):
                db.execute(text(
                    "SELECT * FROM identity_api.teacher_roster_identities("
                    "NULL::text,NULL::text,NULL::text,NULL::text[],NULL::text,NULL::text)"
                ))
        with identity.engine.connect() as conn:
            assert not conn.scalar(text(
                "SELECT has_table_privilege(current_user, 'student_roster_entries', 'SELECT')"
            ))
        with identity.session_factory.begin() as db:
            adapter = IdentityDatabaseApi(db)
            assert adapter.student_roster_course_active(course_id=course_id)
            assert not adapter.student_roster_course_active(
                course_id="00000000-0000-0000-0000-000000000001"
            )
            assert adapter.bind_student_roster(
                user_id=outsider_id, access_token_id=outsider_token_id, course_id=course_id,
                student_number="TEST0004", full_name="示例丁",
                consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
            ) == "not_matched"
        audit_command = [*pg["grant_command"][:-1], str(
            Path(__file__).resolve().parents[2] / "infra/postgres/privilege-audit.sql"
        )]
        audit = subprocess.run(audit_command, capture_output=True, text=True, check=False)
        assert audit.returncode == 0, audit.stderr[-2000:]
        backup_role = pg["admin"].engine.url.set(username="os_agent_backup")
        dump = subprocess.run(
            ["pg_dump", "-h", str(backup_role.query["host"]),
             "-p", str(backup_role.query["port"]), "-U", "os_agent_backup",
             "-d", str(backup_role.database), "-t", "public.teacher_progress_cohort_grants"],
            capture_output=True, text=True, check=True, timeout=10,
        )
        assert "COPY public.teacher_progress_cohort_grants" in dump.stdout
        with provision.session_factory.begin() as db:
            dry_run = import_roster(db, course_id=course_id, rows=[("TEST0003", "示例丙")])
            assert dry_run["new"] == 1 and dry_run["applied"] is False
            imported = import_roster(db, course_id=course_id,
                                     rows=[("TEST0003", "示例丙")], apply=True)
            assert imported["new"] == 1 and imported["applied"] is True
        with TestClient(create_identity_app(settings=settings, database=identity)) as client:
            client.headers["Authorization"] = "Bearer synthetic-student"
            response = client.post("/api/v1/auth/student-roster", json={
                "student_number": "TEST0001", "full_name": "示例甲",
            })
            assert response.status_code == 200, response.text
            with pg["admin"].session_factory() as db:
                other = db.scalar(select(StudentRosterEntry).where(
                    StudentRosterEntry.course_id == other_course_id,
                    StudentRosterEntry.student_number == "TEST0001",
                ))
                assert other is not None and other.bound_user_id is None
            registration = {
                "email": "new@example.invalid", "email_code": "123456", "password": "DemoPass2026!",
                "course_code": "SYNTHETIC-ROSTER", "student_number": "TEST0002",
                "full_name": "示例错",
                "consent_version": TEACHER_PROGRESS_CONSENT_VERSION,
                "policy_sha256": FIXTURE_CONSENT_POLICY_SHA256, "accepted": True,
            }
            wrong = client.post("/api/v1/auth/register", json=registration)
            assert wrong.status_code == 400, wrong.text
            with pg["admin"].session_factory() as db:
                assert db.scalar(select(User.id).where(User.email == "new@example.invalid")) is None
                assert db.scalar(select(EmailVerificationCode.used_at).where(
                    EmailVerificationCode.email == "new@example.invalid"
                )) is None
            right = client.post(
                "/api/v1/auth/register", json={**registration, "full_name": "示例乙",
                                                "course_code": "SYNTHETIC-OTHER"}
            )
            assert right.status_code == 200, right.text
            with pg["admin"].session_factory() as db:
                registered_user = db.scalar(select(User.id).where(
                    User.email == "new@example.invalid"
                ))
                assert list(db.scalars(select(Enrollment.course_id).where(
                    Enrollment.user_id == registered_user
                ))) == [course_id]
        with TestClient(create_runtime_app(settings=settings, database=pg["runtime"])) as client:
            client.headers["Authorization"] = "Bearer synthetic-teacher"
            response = client.get("/api/v1/teacher/final-progress", params={"course_id": course_id})
            assert response.status_code == 200, response.text
            row = next(
                row for row in response.json()["students"] if row["student_number"] == "TEST0001"
            )
            assert row["full_name"] == "示例甲" and row["student_number"] == "TEST0001"
            assert row["summary"]["answered_questions"] == 1
            assert "PRIVATE_ANSWER" not in response.text and student_id not in response.text
            assert client.get("/api/v1/teacher/final-progress", params={
                "course_id": course_id, "cohort_code": "B",
            }).status_code == 403
            original = teacher_progress._beginner_progress

            def change_after_identity_check(change, *args, **kwargs):
                with pg["admin"].session_factory.begin() as db:
                    if change == "cohort":
                        db.scalar(select(Enrollment).where(
                            Enrollment.user_id == student_id, Enrollment.course_id == course_id,
                        )).cohort_code = "B"
                    else:
                        db.add(PilotConsentEvent(
                            user_id=student_id, decision="withdrawn",
                            consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                            policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
                        ))
                return original(*args, **kwargs)

            for change in ("cohort", "withdrawal"):
                monkeypatch.setattr(teacher_progress, "_beginner_progress",
                                    partial(change_after_identity_check, change))
                with pg["admin"].session_factory.begin() as db:
                    db.scalar(select(Enrollment).where(
                        Enrollment.user_id == student_id, Enrollment.course_id == course_id,
                    )).cohort_code = "A"
                concurrent = client.get("/api/v1/teacher/final-progress",
                                        params={"course_id": course_id})
                assert concurrent.status_code == 200, concurrent.text
                assert "TEST0001" not in concurrent.text and "示例甲" not in concurrent.text
    finally:
        identity.engine.dispose()
        provision.engine.dispose()


def test_pg_concurrent_registration_cannot_claim_one_roster_entry_twice(pg):
    emails = ("race-a@example.invalid", "race-b@example.invalid")
    with pg["admin"].session_factory.begin() as db:
        course = Course(code="SYNTHETIC-RACE", title="并发测试")
        db.add(course)
        db.flush()
        course_id = course.id
        db.add(StudentRosterEntry(course_id=course.id, student_number="TEST0006",
                                  full_name="示例己"))
        for email in emails:
            db.add(EmailVerificationCode(
                email=email, purpose="register", delivery_status="sent",
                code_digest=auth.digest_verification_code(email, "123456", pepper=FIXTURE_PEPPER),
                expires_at=utc_now() + timedelta(minutes=15),
            ))
    password_hash = auth.hash_password("DemoPass2026!")
    identity = Database(pg["admin"].engine.url.set(username="os_agent_identity"))
    barrier = Barrier(2)

    def register(email: str) -> str:
        with identity.session_factory.begin() as db:
            barrier.wait(timeout=10)
            result = IdentityDatabaseApi(db).register_student_matched(
                email=email,
                code_digest=auth.digest_verification_code(email, "123456", pepper=FIXTURE_PEPPER),
                password_hash=password_hash, course_code="SYNTHETIC-RACE",
                token_digest=hashlib.sha256(email.encode()).hexdigest(), token_ttl_hours=1,
                request_id="synthetic-race", student_number="TEST0006", full_name="示例己",
                course_id=course_id,
                consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
                policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
            )
            return str(result["result_code"])

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(register, emails))
        assert sorted(results) == ["ok", "student_roster_not_matched"]
        with pg["admin"].session_factory() as db:
            created = list(db.scalars(select(User.id).where(User.email.in_(emails))))
            assert len(created) == 1
            code_rows = list(db.scalars(select(EmailVerificationCode).where(
                EmailVerificationCode.email.in_(emails)
            )))
            assert sum(row.used_at is not None for row in code_rows) == 1
    finally:
        identity.engine.dispose()
