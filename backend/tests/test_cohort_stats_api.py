from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_learning_workflow_api import _teacher_headers

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    User,
)


def _enrollment_count(database: Database) -> int:
    with database.session_factory() as session:
        return session.scalar(select(func.count()).select_from(Enrollment)) or 0


def test_teacher_cohort_stats_returns_counts_only(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        seeded_enrollment = session.scalar(
            select(Enrollment).where(Enrollment.course_id == seeded_ids["course_id"])
        )
        assert seeded_enrollment is not None
        seeded_enrollment.cohort_code = "pilot-01"
        extra = User(display_name="同班学生")
        unassigned = User(display_name="未分班学生")
        inactive = User(display_name="停用选课学生")
        other_course = Course(code="OS-OTHER", title="另一门课")
        session.add_all([extra, unassigned, inactive, other_course])
        session.flush()
        other_student = User(display_name="外课学生")
        session.add(other_student)
        session.flush()
        session.add_all(
            [
                Enrollment(
                    user_id=extra.id,
                    course_id=seeded_ids["course_id"],
                    cohort_code="pilot-01",
                ),
                Enrollment(
                    user_id=unassigned.id,
                    course_id=seeded_ids["course_id"],
                    cohort_code="  ",
                ),
                Enrollment(
                    user_id=inactive.id,
                    course_id=seeded_ids["course_id"],
                    cohort_code="pilot-01",
                    status="inactive",
                ),
                Enrollment(
                    user_id=other_student.id,
                    course_id=other_course.id,
                    cohort_code="pilot-01",
                ),
            ]
        )
        extra_user_id = extra.id

    before = _enrollment_count(database)
    response = client.get(
        "/api/v1/teacher/cohort-stats",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    after = _enrollment_count(database)
    payload = response.json()
    serialized = str(payload)

    assert response.status_code == 200
    assert after == before
    assert payload["course_id"] == seeded_ids["course_id"]
    assert payload["total_active_enrollments"] == 3
    assert payload["cohorts"] == [
        {"cohort_code": "pilot-01", "enrolled_count": 2},
        {"cohort_code": None, "enrolled_count": 1},
    ]
    assert extra_user_id not in serialized
    assert "同班学生" not in serialized
    assert "未分班学生" not in serialized


def test_teacher_cohort_stats_rejects_other_course_and_students(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        other_course = Course(code="OS-HIDDEN", title="隐藏课程")
        session.add(other_course)
        session.flush()
        other_course_id = other_course.id

    forbidden = client.get(
        "/api/v1/teacher/cohort-stats",
        params={"course_id": other_course_id},
        headers=headers,
    )
    student = client.get(
        "/api/v1/teacher/cohort-stats",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "role_scope_required"
    assert student.status_code == 403


def test_teacher_cohort_stats_excludes_review_qa_users_after_revocation_or_expiry(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert version is not None and binding is not None
        qa_users = [
            User(display_name="验收账号-有效"),
            User(display_name="验收账号-撤销"),
            User(display_name="验收账号-过期"),
        ]
        session.add_all(qa_users)
        session.flush()
        session.add_all(
            [
                Enrollment(
                    user_id=user.id,
                    course_id=seeded_ids["course_id"],
                    cohort_code="qa",
                )
                for user in qa_users
            ]
        )
        session.add_all(
            [
                ContentReviewQaAuthorization(
                    user_id=user.id,
                    course_id=seeded_ids["course_id"],
                    course_path_binding_id=binding.id,
                    content_version_id=version.id,
                    intended_delta_sha256=seed * 64,
                    expires_at=datetime.now(UTC)
                    + timedelta(days=-1 if status == "expired" else 1),
                    status=status,
                )
                for user, status, seed in zip(
                    qa_users,
                    ("active", "revoked", "expired"),
                    ("a", "b", "c"),
                    strict=True,
                )
            ]
        )

    response = client.get(
        "/api/v1/teacher/cohort-stats",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["total_active_enrollments"] == 1
    assert response.json()["cohorts"] == [{"cohort_code": None, "enrolled_count": 1}]
