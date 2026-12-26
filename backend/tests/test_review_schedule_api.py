from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_api import _assemble_stage, _secure_attempt_payload
from test_learning_record_api import _fixture_user_id
from test_learning_workflow_api import (
    _add_course_reusing_current_content_version,
    _teacher_headers,
)

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    Role,
    UserRole,
)
from os_agent_system.modules.learning.models import LearningSession, ReviewSchedule
from os_agent_system.modules.learning.review_schedules import (
    load_due_review_schedules_for_courses,
)

_QUESTION_POINTS = {"Q-0001": "KP-01-001", "Q-0002": "KP-01-002", "Q-9999": "KP-99-001"}


def _schedule_count(database: Database) -> int:
    with database.session_factory() as session:
        return session.scalar(select(func.count()).select_from(ReviewSchedule)) or 0


def _start_stage(client: TestClient, seeded_ids: dict[str, str]) -> tuple[str, dict[str, object]]:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "stage_source_id": "STG-01-1",
            "current_chapter": "进程管理",
        },
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    return session_id, _assemble_stage(client, session_id)


def test_authoritative_correct_attempt_schedules_review_once(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.name = "进程状态"

    session_id, stage_attempt = _start_stage(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    point_source_id = _QUESTION_POINTS[question_source_id]
    payload = _secure_attempt_payload(
        stage_attempt,
        client_event_id="review-schedule:correct-1",
    )
    first = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=payload,
    )
    replay = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=payload,
    )
    due_now = client.get(
        "/api/v1/learning/review-schedules",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert first.status_code == 201
    assert first.json()["correct"] is True
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]
    assert due_now.status_code == 200
    assert due_now.json() == {"items": [], "algorithm_version": "review-ladder-v1"}
    with database.session_factory() as session:
        rows = list(session.scalars(select(ReviewSchedule)))
        learning_session = session.get(LearningSession, session_id)
        assert learning_session is not None
        assert len(rows) == 1
        row = rows[0]
        assert row.course_id == seeded_ids["course_id"]
        assert row.content_version_id == seeded_ids["content_version_id"]
        assert row.course_path_binding_id == learning_session.course_path_binding_id
        assert row.knowledge_point_source_id == point_source_id
        assert row.interval_days == 1
        assert row.status == "scheduled"
        assert row.algorithm_version == "review-ladder-v1"
        assert row.due_at is not None


def test_wrong_answer_does_not_create_review_schedule(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt = _start_stage(client, seeded_ids)
    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="review-schedule:wrong-1",
            response="Z",
        ),
    )

    assert response.status_code == 201
    assert response.json()["correct"] is False
    assert _schedule_count(database) == 0


def test_due_review_read_is_course_scoped_and_zero_write(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    due_at = datetime(2026, 8, 16, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        current_binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert current_binding_id is not None
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.name = "进程状态"
        other_course = Course(code="OS-OTHER", title="另一门课")
        other_version = ContentVersion(
            label="other-v1",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/other.xlsx",
            source_assets="/fixture/other-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([other_course, other_version])
        session.flush()
        other_course.current_content_version_id = other_version.id
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        assert student_role is not None
        session.add(
            UserRole(
                user_id=user_id,
                role_id=student_role.id,
                scope_type="course",
                scope_id=other_course.id,
            )
        )
        session.add(Enrollment(user_id=user_id, course_id=other_course.id))
        other_binding = CoursePathContentBinding(
            course_id=other_course.id,
            path_type="course_current",
            content_version_id=other_version.id,
            status="active",
        )
        session.add(other_binding)
        session.flush()
        session.add_all(
            [
                ReviewSchedule(
                    user_id=user_id,
                        course_id=seeded_ids["course_id"],
                        content_version_id=seeded_ids["content_version_id"],
                        course_path_binding_id=current_binding_id,
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
                ReviewSchedule(
                    user_id=user_id,
                        course_id=other_course.id,
                        content_version_id=other_version.id,
                        course_path_binding_id=other_binding.id,
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
            ]
        )
        other_course_id = other_course.id

    before = _schedule_count(database)
    response = client.get(
        "/api/v1/learning/review-schedules",
        params={"course_id": seeded_ids["course_id"]},
    )
    foreign = client.get(
        "/api/v1/learning/review-schedules",
        params={"course_id": other_course_id},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["algorithm_version"] == "review-ladder-v1"
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["knowledge_point_source_id"] == "KP-01-001"
    assert item["title"] == "复习进程状态"
    assert "KP-" not in item["title"]
    assert item["target_url"] == (
        f"/learn/points/KP-01-001?courseId={seeded_ids['course_id']}&stageId=STG-01-1"
    )
    assert item["interval_days"] == 1
    assert item["content_version_is_current"] is True
    assert item["content_version_label"] == "test-v1"
    assert item["unavailable_reason_code"] is None
    assert foreign.status_code == 200
    assert foreign.json()["items"] == []
    assert _schedule_count(database) == before


def test_second_correct_attempt_advances_review_interval(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt = _start_stage(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    point_source_id = _QUESTION_POINTS[question_source_id]
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        learning_session = session.get(LearningSession, session_id)
        assert learning_session is not None
        session.add(
            ReviewSchedule(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                course_path_binding_id=learning_session.course_path_binding_id,
                knowledge_point_source_id=point_source_id,
                due_at=datetime.now(UTC) - timedelta(days=1),
                interval_days=1,
                status="scheduled",
                algorithm_version="review-ladder-v1",
            )
        )
    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="review-schedule:correct-advance",
        ),
    )

    assert response.status_code == 201
    assert response.json()["correct"] is True
    with database.session_factory() as session:
        rows = list(session.scalars(select(ReviewSchedule)))
        assert len(rows) == 1
        assert rows[0].interval_days == 3
        assert rows[0].due_at is not None


def test_cross_course_due_reviews_aggregate_current_versions_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    other_course_id = _add_course_reusing_current_content_version(database, seeded_ids)
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    due_at = datetime(2026, 8, 16, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.name = "进程状态"
        binding_ids = dict(
            session.execute(
                select(
                    CoursePathContentBinding.course_id,
                    CoursePathContentBinding.id,
                ).where(
                    CoursePathContentBinding.course_id.in_(
                        (seeded_ids["course_id"], other_course_id)
                    ),
                    CoursePathContentBinding.path_type == "course_current",
                    CoursePathContentBinding.status == "active",
                )
            ).tuples().all()
        )
        assert set(binding_ids) == {seeded_ids["course_id"], other_course_id}
        session.add_all(
            [
                ReviewSchedule(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=binding_ids[seeded_ids["course_id"]],
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
                ReviewSchedule(
                    user_id=user_id,
                    course_id=other_course_id,
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=binding_ids[other_course_id],
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=3,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
            ]
        )

    before = _schedule_count(database)
    teacher_denied = client.get(
        "/api/v1/learning/review-schedules",
        headers=_teacher_headers(client, database, seeded_ids),
    )
    response = client.get("/api/v1/learning/review-schedules")

    assert response.status_code == 200
    body = response.json()
    assert body["algorithm_version"] == "review-ladder-v1"
    assert [
        (item["course_id"], item["course_title"], item["interval_days"])
        for item in body["items"]
    ] == [
        (seeded_ids["course_id"], "操作系统", 1),
        (other_course_id, "操作系统共享内容课程", 3),
    ]
    assert all(item["title"] == "复习进程状态" for item in body["items"])
    assert all(item["content_version_is_current"] is True for item in body["items"])
    assert all(item["target_url"] for item in body["items"])
    assert _schedule_count(database) == before
    assert teacher_denied.status_code == 403


def test_cross_course_due_reviews_fail_closed_for_empty_generation_map(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    due_at = datetime(2026, 8, 16, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        content_version = session.get(ContentVersion, seeded_ids["content_version_id"])
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None and content_version is not None and binding_id is not None
        session.add(
            ReviewSchedule(
                user_id=user_id,
                course_id=course.id,
                content_version_id=content_version.id,
                course_path_binding_id=binding_id,
                knowledge_point_source_id="KP-01-001",
                due_at=due_at,
                interval_days=1,
                status="scheduled",
                algorithm_version="review-ladder-v1",
            )
        )

    with database.session_factory() as session:
        response = load_due_review_schedules_for_courses(
            session,
            user_id=user_id,
            courses=[course],
            content_versions={course.id: content_version},
            course_path_binding_ids={},
            stage_source_ids=("STG-01-1",),
        )

    assert len(response.items) == 1
    item = response.items[0]
    assert item.content_version_is_current is False
    assert item.target_url is None
    assert item.unavailable_reason_code == "target_version_not_current"


def test_stale_generation_due_reviews_remain_read_only_in_current_projections(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    due_at = datetime(2026, 8, 16, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.name = "进程状态"
        course = session.get(Course, seeded_ids["course_id"])
        assert course is not None
        next_version = ContentVersion(
            label="test-v2",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/content-v2.xlsx",
            source_assets="/fixture/assets-v2",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(next_version)
        session.flush()
        course.current_content_version_id = next_version.id
        previous_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == course.id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert previous_binding is not None
        previous_binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=next_version.id,
                status="active",
            )
        )
        session.add(
            ReviewSchedule(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                knowledge_point_source_id="KP-01-001",
                due_at=due_at,
                interval_days=1,
                status="scheduled",
                algorithm_version="review-ladder-v1",
            )
        )

    before = _schedule_count(database)
    scoped = client.get(
        "/api/v1/learning/review-schedules",
        params={"course_id": seeded_ids["course_id"]},
    )
    home = client.get("/api/v1/learning/review-schedules")

    assert scoped.status_code == 200
    assert home.status_code == 200
    for body in (scoped.json(), home.json()):
        assert len(body["items"]) == 1
        item = body["items"][0]
        assert item["content_version_label"] == "test-v1"
        assert item["content_version_is_current"] is False
        assert item["target_url"] is None
        assert item["unavailable_reason_code"] == "target_version_not_current"
    assert _schedule_count(database) == before


def test_shared_content_version_keeps_separate_review_schedules_per_course(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    other_course_id = _add_course_reusing_current_content_version(database, seeded_ids)
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    due_at = datetime(2026, 8, 17, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        session.add_all(
            [
                ReviewSchedule(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
                ReviewSchedule(
                    user_id=user_id,
                    course_id=other_course_id,
                    content_version_id=seeded_ids["content_version_id"],
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                ),
            ]
        )

    with database.session_factory() as session:
        rows = list(session.scalars(select(ReviewSchedule)))
        assert {(row.course_id, row.knowledge_point_source_id) for row in rows} == {
            (seeded_ids["course_id"], "KP-01-001"),
            (other_course_id, "KP-01-001"),
        }
