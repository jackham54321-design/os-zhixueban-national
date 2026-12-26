from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import Request

from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal, RoleAssignment, digest_access_token
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    RemediationRoute,
    Role,
    StageBlueprint,
    User,
    UserRole,
)
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningSession,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    QuestionAttempt,
    StageAttempt,
)
from os_agent_system.modules.learning.schemas import AttemptCreate
from os_agent_system.modules.pilot.models import PilotConsentEvent


def _create_session(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> str:
    response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _assemble(client: TestClient, session_id: str) -> dict[str, object]:
    response = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert response.status_code == 200
    return response.json()


def _retire_current_binding(database: Database, seeded_ids: dict[str, str]) -> None:
    with database.session_factory.begin() as session:
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding is not None
        binding.status = "retired"


def _create_failed_stage_evaluation(
    client: TestClient,
    seeded_ids: dict[str, str],
    *,
    event_prefix: str,
) -> tuple[str, str, dict[str, object]]:
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    question_source_id = str(assembly["question_source_ids"][0])
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": f"{event_prefix}:attempt",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": "错误答案",
        },
    )
    assert attempted.status_code == 201
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": assembly["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    return session_id, str(assembly["stage_attempt_id"]), evaluated.json()


def test_ordinary_workflow_lock_order_uses_shared_session_context(
    client: TestClient,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps: list[str] = []
    original_identity = learning_api._lock_and_revalidate_learning_authority
    original_create_course = learning_api._require_course_current_write_authority
    original_course = learning_api._require_non_exam_session_generation_authority
    original_session = learning_api._reload_locked_learning_session
    original_evidence = learning_api._lock_learning_evidence_scope

    def record_identity(*args: object, **kwargs: object) -> None:
        steps.append("identity")
        original_identity(*args, **kwargs)

    def record_course(*args: object, **kwargs: object) -> None:
        steps.append("course_current")
        original_course(*args, **kwargs)

    def record_create_course(*args: object, **kwargs: object) -> CoursePathContentBinding:
        steps.append("course_current")
        return original_create_course(*args, **kwargs)

    def record_session(*args: object, **kwargs: object) -> LearningSession | None:
        steps.append("session")
        return original_session(*args, **kwargs)

    def record_evidence(*args: object, **kwargs: object) -> None:
        steps.append("evidence")
        original_evidence(*args, **kwargs)

    monkeypatch.setattr(
        learning_api,
        "_lock_and_revalidate_learning_authority",
        record_identity,
    )
    monkeypatch.setattr(
        learning_api,
        "_require_non_exam_session_generation_authority",
        record_course,
    )
    monkeypatch.setattr(
        learning_api,
        "_require_course_current_write_authority",
        record_create_course,
    )
    monkeypatch.setattr(
        learning_api,
        "_reload_locked_learning_session",
        record_session,
    )
    monkeypatch.setattr(
        learning_api,
        "_lock_learning_evidence_scope",
        record_evidence,
    )

    session_id = _create_session(client, seeded_ids)
    assert steps == ["identity", "course_current", "evidence"]

    steps.clear()
    assembly = _assemble(client, session_id)
    assert steps == ["identity", "course_current", "session", "evidence"]

    steps.clear()
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "lock-order-attempt",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": assembly["question_source_ids"][0],
            "response": "错误答案",
        },
    )
    assert attempted.status_code == 201
    assert steps == ["identity", "course_current", "session", "evidence"]

    steps.clear()
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": assembly["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert steps == ["identity", "course_current", "session", "evidence"]

    steps.clear()
    completed = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/"
        f"{assembly['stage_attempt_id']}/complete",
        json={"client_event_id": "lock-order-remediation"},
    )
    assert completed.status_code == 200
    assert steps == ["identity", "course_current", "session", "evidence"]


def test_generation_drift_blocks_stage_assembly_without_new_attempt(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id = _create_session(client, seeded_ids)
    _retire_current_binding(database, seeded_ids)
    with database.session_factory() as session:
        before = list(session.scalars(select(StageAttempt.id)))

    response = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert list(session.scalars(select(StageAttempt.id))) == before


def test_generation_drift_blocks_question_attempt_without_write(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    _retire_current_binding(database, seeded_ids)
    with database.session_factory() as session:
        before = list(session.scalars(select(QuestionAttempt.id)))

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "generation-drift:attempt",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": assembly["question_source_ids"][0],
            "response": "错误答案",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert list(session.scalars(select(QuestionAttempt.id))) == before


def test_generation_drift_blocks_evaluation_without_event(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    _retire_current_binding(database, seeded_ids)
    with database.session_factory() as session:
        before = list(session.scalars(select(LearningEvent.id)))

    response = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": assembly["stage_attempt_id"]},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert list(session.scalars(select(LearningEvent.id))) == before


def test_generation_drift_blocks_remediation_completion_without_event(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt_id, _ = _create_failed_stage_evaluation(
        client,
        seeded_ids,
        event_prefix="generation-drift:remediation",
    )
    _retire_current_binding(database, seeded_ids)
    with database.session_factory() as session:
        before = list(
            session.scalars(
                select(LearningEvent.id).where(
                    LearningEvent.event_type == "remediation_completed"
                )
            )
        )

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/{stage_attempt_id}/complete",
        json={"client_event_id": "generation-drift:remediation-complete"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert list(
            session.scalars(
                select(LearningEvent.id).where(
                    LearningEvent.event_type == "remediation_completed"
                )
            )
        ) == before


def _teacher_headers(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> dict[str, str]:
    token = "osa_teacher_workflow_0123456789abcdef0123456789"
    pepper = client.app.state.settings.resolved_auth_token_pepper
    assert pepper
    with database.session_factory.begin() as session:
        teacher = User(display_name="课程教师")
        role = Role(code="teacher", name="教师")
        session.add_all([teacher, role])
        session.flush()
        session.add(
            UserRole(
                user_id=teacher.id,
                role_id=role.id,
                scope_type="course",
                scope_id=seeded_ids["course_id"],
            )
        )
        session.add(
            AccessToken(
                user_id=teacher.id,
                label="pytest-teacher-workflow",
                token_digest=digest_access_token(token, pepper),
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return {"Authorization": f"Bearer {token}"}


def _add_course_reusing_current_content_version(
    database: Database,
    seeded_ids: dict[str, str],
) -> str:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        assert student_id is not None
        assert student_role is not None
        course = Course(code="OS-TEST-SHARED", title="操作系统共享内容课程")
        session.add(course)
        session.flush()
        course.current_content_version_id = seeded_ids["content_version_id"]
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=seeded_ids["content_version_id"],
                    status="active",
                ),
                Enrollment(user_id=student_id, course_id=course.id),
                UserRole(
                    user_id=student_id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
            ]
        )
        return course.id


def _add_second_final_review_anchor(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-99-001",
            )
        )
        assert point is not None
        point.chapter_order = 2
        point.chapter = "内存管理"
        stage = LearningStage(
            content_version_id=seeded_ids["content_version_id"],
            source_id="STG-01-2",
            stage_order=2,
            chapter_order=2,
            chapter="内存管理",
            difficulty_level="基础",
            objective="掌握内存管理基础",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=seeded_ids["content_version_id"],
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="TB-01-2",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def test_student_overview_discovers_authorized_course_content_and_stage(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    assert response.json() == [
        {
            "next_action": {
                "kind": "start_first",
                "title": "开始第一课",
                "reason": "先学会区分电脑哪些事由操作系统负责，哪些由应用负责。",
                "target_url": (
                    f"/learn/points/KP-01-001?courseId={seeded_ids['course_id']}"
                    "&stageId=STG-01-1&pathType=beginner"
                ),
            },
            "course_id": seeded_ids["course_id"],
            "course_code": "OS-TEST",
            "course_title": "操作系统",
            "content_version_id": seeded_ids["content_version_id"],
            "content_version_label": "test-v1",
            "teacher_review_status": "approved",
            "exam_408_teacher_review_status": None,
            "learning_access_mode": "public",
            "access_mode": "published",
            "available_paths": ["beginner"],
            "selected_learning_goal": "beginner",
            "continue_target": None,
            "chapters": [
                {
                    "chapter_order": 1,
                    "chapter": "进程管理",
                    "stage_source_ids": ["STG-01-1"],
                    "knowledge_point_count": 2,
                }
            ],
            "stages": [
                {
                    "source_id": "STG-01-1",
                    "stage_order": 1,
                    "chapter_order": 1,
                    "chapter": "进程管理",
                    "difficulty_level": "基础",
                    "objective": "掌握进程管理基础",
                    "question_count": 1,
                    "retest_opportunities": 2,
                    "attempts_used": 0,
                    "latest_passed": None,
                    "retests_remaining": 2,
                }
            ],
        }
    ]


def test_student_overview_uses_each_authorized_courses_own_current_version(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        assert student_id is not None
        assert student_role is not None
        second_course = Course(code="OS-TEST-SECOND", title="操作系统进阶")
        unavailable_course = Course(
            code="OS-TEST-NOT-READY",
            title="尚未发布的操作系统课程",
        )
        second_version = ContentVersion(
            label="test-v2",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/content-v2.xlsx",
            source_assets="/fixture/assets-v2",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([second_course, unavailable_course, second_version])
        session.flush()
        second_course.current_content_version_id = second_version.id
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=second_course.id,
                    path_type="course_current",
                    content_version_id=second_version.id,
                    status="active",
                ),
                Enrollment(user_id=student_id, course_id=second_course.id),
                Enrollment(user_id=student_id, course_id=unavailable_course.id),
                UserRole(
                    user_id=student_id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=second_course.id,
                ),
                UserRole(
                    user_id=student_id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=unavailable_course.id,
                ),
            ]
        )
        point = KnowledgePoint(
            content_version_id=second_version.id,
            source_id="KP-02-001",
            chapter_order=2,
            chapter="内存管理",
            learning_unit="内存基础",
            node_type="knowledge_point",
            name="内存分区",
            review_status="approved",
        )
        stage = LearningStage(
            content_version_id=second_version.id,
            source_id="STG-01-1",
            stage_order=1,
            chapter_order=2,
            chapter="内存管理",
            difficulty_level="基础",
            objective="掌握内存管理基础",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add_all([point, stage])
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=second_version.id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=second_version.id,
                    source_id="TB-02-1",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=0,
                    parameter_status="approved",
                ),
            ]
        )

    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    overview_by_course = {item["course_code"]: item for item in response.json()}
    assert "OS-TEST-NOT-READY" not in overview_by_course
    assert overview_by_course["OS-TEST"]["content_version_id"] == seeded_ids[
        "content_version_id"
    ]
    assert overview_by_course["OS-TEST-SECOND"]["content_version_id"] == second_version.id
    assert overview_by_course["OS-TEST-SECOND"]["content_version_label"] == "test-v2"
    assert overview_by_course["OS-TEST-SECOND"]["chapters"] == [
        {
            "chapter_order": 2,
            "chapter": "内存管理",
            "stage_source_ids": ["STG-01-1"],
            "knowledge_point_count": 1,
        }
    ]
    assert overview_by_course["OS-TEST-SECOND"]["stages"][0]["objective"] == (
        "掌握内存管理基础"
    )


def test_shared_content_version_keeps_stage_attempt_budgets_per_course(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    shared_course_id = _add_course_reusing_current_content_version(
        database,
        seeded_ids,
    )
    first_session = _create_session(client, seeded_ids)
    first_assembly = _assemble(client, first_session)

    second_session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": shared_course_id,
            "content_version_id": seeded_ids["content_version_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert second_session_response.status_code == 201
    second_assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": second_session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert second_assembly.status_code == 200
    assert first_assembly["attempt_number"] == 1
    assert second_assembly.json()["attempt_number"] == 1
    assert second_assembly.json()["stage_attempt_id"] != first_assembly["stage_attempt_id"]
    with database.session_factory() as session:
        first_attempt = session.get(
            StageAttempt,
            first_assembly["stage_attempt_id"],
        )
        second_attempt = session.get(
            StageAttempt,
            second_assembly.json()["stage_attempt_id"],
        )
        assert first_attempt is not None
        assert second_attempt is not None
        assert first_attempt.course_id == seeded_ids["course_id"]
        assert second_attempt.course_id == shared_course_id


def test_shared_content_version_stage_roadmap_ignores_other_course_attempts(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    shared_course_id = _add_course_reusing_current_content_version(
        database,
        seeded_ids,
    )
    _assemble(client, _create_session(client, seeded_ids))

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": shared_course_id},
    )

    assert response.status_code == 200
    assert response.json()["stage"]["attempts_used"] == 0
    assert response.json()["stage"]["retests_remaining"] == 2


def test_shared_content_version_does_not_exclude_other_courses_correct_answer(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    shared_course_id = _add_course_reusing_current_content_version(
        database,
        seeded_ids,
    )
    first_session_id = _create_session(client, seeded_ids)
    first_assembly = _assemble(client, first_session_id)
    question_source_id = str(first_assembly["question_source_ids"][0])
    correct_response = {"Q-0001": "A", "Q-0002": "C"}[question_source_id]
    first_answer = client.post(
        f"/api/v1/learning/sessions/{first_session_id}/attempts",
        json={
            "client_event_id": "shared-version:first-course-correct",
            "stage_attempt_id": first_assembly["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": correct_response,
        },
    )
    assert first_answer.status_code == 201
    assert first_answer.json()["correct"] is True

    second_session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": shared_course_id,
            "content_version_id": seeded_ids["content_version_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert second_session.status_code == 201
    second_assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": second_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert second_assembly.status_code == 200
    assert second_assembly.json()["excluded_source_ids"] == []


def test_shared_content_version_keeps_final_review_diagnoses_per_course(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _add_second_final_review_anchor(database, seeded_ids)
    shared_course_id = _add_course_reusing_current_content_version(
        database,
        seeded_ids,
    )
    monkeypatch.setattr(
        learning_api,
        "assemble_balanced_final_review_questions",
        lambda *args, **kwargs: ["Q-0001"],
    )

    first_session = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )
    assert first_session.status_code == 201
    first_assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": first_session.json()["id"],
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )
    assert first_assembly.status_code == 200

    second_session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": shared_course_id,
            "content_version_id": seeded_ids["content_version_id"],
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )
    assert second_session.status_code == 201
    second_assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": second_session.json()["id"],
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )

    assert second_assembly.status_code == 200
    assert first_assembly.json()["attempt_number"] == 1
    assert second_assembly.json()["attempt_number"] == 1


def test_exact_preview_binding_allows_navigation_but_not_learning_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert version is not None
        assert user_id is not None
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding is not None
        version.status = "staging"
        version.teacher_approved = False
        binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="course_current",
                content_version_id=version.id,
                status="draft",
            )
        )

    ordinary = client.get("/api/v1/learning/overview")
    assert ordinary.status_code == 200
    assert len(ordinary.json()) == 1
    waiting = ordinary.json()[0]
    assert waiting["learning_access_mode"] == "content_under_review"
    assert waiting["content_version_id"] == ""
    assert waiting["available_paths"] == waiting["chapters"] == waiting["stages"] == []

    with database.session_factory.begin() as session:
        preview_role = Role(code="content_previewer", name="内容预览者")
        session.add(preview_role)
        session.flush()
        session.add(
            UserRole(
                user_id=user_id,
                role_id=preview_role.id,
                scope_type="content_version",
                scope_id=seeded_ids["content_version_id"],
            )
        )

    roadmap = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert roadmap.status_code == 200

    learning_session = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert learning_session.status_code == 409
    assert learning_session.json()["detail"]["code"] == "teacher_review_read_only"
    with database.session_factory() as session:
        assert session.scalar(
            select(LearningSession.id).where(
                LearningSession.user_id == user_id,
                LearningSession.course_id == seeded_ids["course_id"],
            )
        ) is None


def test_position_generation_identity_never_reuses_a1_path_after_a2(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    def active_binding_id() -> str:
        with database.session_factory() as session:
            binding_id = session.scalar(
                select(CoursePathContentBinding.id).where(
                    CoursePathContentBinding.course_id == seeded_ids["course_id"],
                    CoursePathContentBinding.path_type == "course_current",
                    CoursePathContentBinding.status == "active",
                )
            )
        assert binding_id is not None
        return binding_id

    a1 = active_binding_id()
    first = client.put(
        "/api/v1/learning/position",
        json={
            **seeded_ids,
            "course_path_binding_id": a1,
            "path_type": "beginner",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "position:a1",
        },
    )
    assert first.status_code == 200
    with database.session_factory.begin() as session:
        first_binding = session.get(CoursePathContentBinding, a1)
        assert first_binding is not None
        first_binding.status = "retired"
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        bridge = ContentVersion(
            label="position-bridge", workbook_sha256="9" * 64,
            assets_sha256="8" * 64, source_workbook="/fixture/b.xlsx",
            source_assets="/fixture/b", status="published", validation_status="ready",
            teacher_approved=True,
        )
        session.add(bridge)
        session.flush()
        course = session.get(Course, seeded_ids["course_id"])
        assert course is not None
        course.current_content_version_id = bridge.id
        bridge_binding = CoursePathContentBinding(
            course_id=course.id, path_type="course_current", content_version_id=bridge.id,
            status="active",
        )
        session.add(bridge_binding)
        session.flush()
        bridge_binding.status = "retired"
        course.current_content_version_id = version.id
        session.add(CoursePathContentBinding(
            course_id=course.id, path_type="course_current", content_version_id=version.id,
            status="active",
        ))
    a2 = active_binding_id()
    second = client.put(
        "/api/v1/learning/position",
        json={
            **seeded_ids, "course_path_binding_id": a2, "path_type": "beginner",
            "stage_source_id": "STG-01-1", "knowledge_point_source_id": "KP-01-002",
            "client_event_id": "position:a2",
        },
    )
    assert second.status_code == 200
    assert second.json()["path_id"] != first.json()["path_id"]
    assert "course_path_binding_id" not in second.json()
    stale = client.put(
        "/api/v1/learning/position",
        json={
            **seeded_ids, "course_path_binding_id": a1, "path_type": "beginner",
            "stage_source_id": "STG-01-1", "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "position:a1-stale",
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "content_generation_changed"


def test_stage_attempt_view_releases_answer_material_only_after_submission(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    question_source_id = str(assembly["question_source_ids"][0])
    assets_root = tmp_path / "assets"
    figure = assets_root / "figures" / "assigned.png"
    figure.parent.mkdir(parents=True)
    figure.write_bytes(b"\x89PNG\r\n\x1a\nassigned")
    supplemental = assets_root / "figures" / "assigned-answer.png"
    supplemental.write_bytes(b"\x89PNG\r\n\x1a\nsupplemental-answer")
    answer_figure = assets_root / "figures" / "answer-only.png"
    answer_figure.write_bytes(b"\x89PNG\r\n\x1a\nanswer-only")
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"must-not-be-served")
    client.app.state.settings.content_assets = assets_root
    with database.session_factory.begin() as session:
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        assert content_version is not None
        content_version.assets_sha256 = sha256_asset_tree(assets_root)[0]
    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == question_source_id)
        )
        assert question is not None
        question.explanation = "先判定进程状态，再逐项排除不符合条件的选项。"
        session.add_all(
            [
                ContentAsset(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="AST-SAFE",
                    asset_scope="question",
                    question_source_id=question_source_id,
                    asset_type="image",
                    primary_relative_path="figures/assigned.png",
                    supplemental_relative_path="figures/assigned-answer.png",
                    hash_manifest=json.dumps(
                        {
                            "primary": hashlib.sha256(
                                figure.read_bytes()
                            ).hexdigest(),
                            "supplemental": hashlib.sha256(
                                supplemental.read_bytes()
                            ).hexdigest(),
                        }
                    ),
                    review_status="approved",
                ),
                ContentAsset(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="AST-ANSWER",
                    asset_scope="question",
                    question_source_id=question_source_id,
                    asset_type="王道解析图表",
                    primary_relative_path="figures/answer-only.png",
                    hash_manifest=hashlib.sha256(
                        answer_figure.read_bytes()
                    ).hexdigest(),
                    review_status="approved",
                ),
                ContentAsset(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="AST-TRAVERSAL",
                    asset_scope="question",
                    question_source_id=question_source_id,
                    asset_type="image",
                    primary_relative_path="../outside.png",
                    hash_manifest=hashlib.sha256(
                        outside.read_bytes()
                    ).hexdigest(),
                    review_status="approved",
                ),
                ContentAsset(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="AST-PENDING",
                    asset_scope="question",
                    question_source_id=question_source_id,
                    asset_type="image",
                    primary_relative_path="figures/assigned.png",
                    hash_manifest=hashlib.sha256(
                        figure.read_bytes()
                    ).hexdigest(),
                    review_status="pending",
                ),
            ]
        )

    response = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["stage_attempt_id"] == assembly["stage_attempt_id"]
    assert payload["question_count"] == 1
    assert payload["questions"][0]["source_id"] in {"Q-0001", "Q-0002"}
    assert payload["questions"][0]["prompt"] in {"Q-0001", "Q-0002"}
    assert payload["questions"][0]["response"] is None
    assert payload["questions"][0]["assets"] == [
        {
            "source_id": "AST-SAFE",
            "asset_type": "image",
            "variants": ["primary"],
        }
    ]
    assert payload["questions"][0]["standard_answer"] is None
    assert payload["questions"][0]["explanation"] is None
    assert str(assets_root) not in response.text

    asset = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-SAFE/primary"
    )
    traversal = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-TRAVERSAL/primary"
    )
    hidden_supplemental = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-SAFE/supplemental"
    )
    hidden_answer = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-ANSWER/primary"
    )
    hidden_pending = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-PENDING/primary"
    )
    assert asset.status_code == 200
    assert asset.content == b"\x89PNG\r\n\x1a\nassigned"
    assert asset.headers["cache-control"] == "private, max-age=300"
    assert traversal.status_code == 404
    assert hidden_supplemental.status_code == 404
    assert hidden_answer.status_code == 404
    assert hidden_pending.status_code == 404

    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "workflow:asset-answer-release",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": "A",
        },
    )
    assert attempted.status_code == 201

    submitted_detail = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}"
    )
    assert submitted_detail.status_code == 200
    assert submitted_detail.json()["questions"][0]["standard_answer"] in {"A", "C"}
    assert submitted_detail.json()["questions"][0]["explanation"] == (
        "先判定进程状态，再逐项排除不符合条件的选项。"
    )
    assert submitted_detail.json()["questions"][0]["assets"] == [
        {
            "source_id": "AST-ANSWER",
            "asset_type": "王道解析图表",
            "variants": ["primary"],
        },
        {
            "source_id": "AST-SAFE",
            "asset_type": "image",
            "variants": ["primary", "supplemental"],
        },
    ]
    released_supplemental = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-SAFE/supplemental"
    )
    released_answer = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{assembly['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-ANSWER/primary"
    )
    assert released_supplemental.status_code == 200
    assert released_answer.status_code == 200


def test_wrong_book_shows_only_the_student_own_recorded_wrong_answer(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id = _create_session(client, seeded_ids)
    assembled = _assemble(client, session_id)
    source_id = str(assembled["question_source_ids"][0])
    with database.session_factory.begin() as session:
        question = session.scalar(select(Question).where(Question.source_id == source_id))
        assert question is not None
        question.explanation = "先判断每个选项对应的进程状态。"
    empty = client.get(
        "/api/v1/learning/wrong-book", params={"course_id": seeded_ids["course_id"]}
    )
    assert empty.status_code == 200
    assert empty.json()["items"] == []

    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "wrong-book:owned-wrong-answer",
            "stage_attempt_id": assembled["stage_attempt_id"],
            "question_source_id": source_id,
            "response": "definitely-wrong",
        },
    )
    assert attempted.status_code == 201
    assert attempted.json()["correct"] is False
    listed = client.get(
        "/api/v1/learning/wrong-book", params={"course_id": seeded_ids["course_id"]}
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    item = listed.json()["items"][0]
    assert item["question_source_id"] == source_id
    assert item["response"] == "definitely-wrong"
    assert item["explanation"] == "先判断每个选项对应的进程状态。"
    assert item["content_version_is_current"] is True
    assert item["target_url"] == (
        f"/learn/points/{item['knowledge_point_source_ids'][0]}?"
        f"courseId={seeded_ids['course_id']}&stageId=STG-01-1&pathType=beginner"
    )
    destination = client.get(
        f"/api/v1/learning/knowledge-points/{item['knowledge_point_source_ids'][0]}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
            "path_type": "beginner",
        },
    )
    assert destination.status_code == 200

    other_token = "osa_wrong_book_isolation_0123456789abcdef"
    with database.session_factory.begin() as session:
        other = User(display_name="错题隔离学生")
        session.add(other)
        session.flush()
        role_id = session.scalar(select(Role.id).where(Role.code == "student"))
        session.add_all([
            UserRole(
                user_id=other.id,
                role_id=role_id,
                scope_type="course",
                scope_id=seeded_ids["course_id"],
            ),
            Enrollment(user_id=other.id, course_id=seeded_ids["course_id"]),
            PilotConsentEvent(
                user_id=other.id,
                consent_version="pilot-consent-v1",
                policy_sha256=client.app.state.settings.pilot_consent_policy_sha256,
                decision="granted",
                adult_confirmed=True,
            ),
            AccessToken(
                user_id=other.id,
                label="pytest-wrong-book-other",
                token_digest=digest_access_token(
                    other_token, client.app.state.settings.resolved_auth_token_pepper
                ),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            ),
        ])
    other_response = client.get(
        "/api/v1/learning/wrong-book",
        params={"course_id": seeded_ids["course_id"]},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert other_response.status_code == 200
    assert other_response.json()["items"] == []


def test_stage_assembly_excludes_questions_pending_review(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        pending = session.scalar(
            select(Question).where(Question.source_id == "Q-0001")
        )
        assert pending is not None
        pending.review_status = "pending"

    assembly = _assemble(client, _create_session(client, seeded_ids))

    assert assembly["question_source_ids"] == ["Q-0002"]


def test_failed_stage_requires_acknowledged_remediation_before_retest(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        stage = session.scalar(
            select(LearningStage).where(LearningStage.source_id == "STG-01-1")
        )
        points = list(
            session.scalars(
                select(KnowledgePoint)
                .where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
                .order_by(KnowledgePoint.source_id)
            )
        )
        assert stage is not None and len(points) == 2
        session.add_all(
            [
                RemediationRoute(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id=f"REM-01-00{index}",
                    knowledge_point_id=point.id,
                    stage_id=stage.id,
                    trigger_condition="阶段未通过",
                    weakness_description="进程基础概念薄弱",
                    steps="复习进程定义并比较程序与进程。",
                    completion_standard="能够准确说明两者差异。",
                    retest_strategy="完成补弱后重新组卷。",
                    rule_status="approved",
                )
                for index, point in enumerate(points, start=1)
            ]
        )
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    question_id = str(assembly["question_source_ids"][0])
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "workflow:wrong-1",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": question_id,
            "response": "错误答案",
        },
    )
    assert attempted.status_code == 201
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": assembly["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is False
    assert evaluated.json()["retests_remaining"] == 2
    evidence = evaluated.json()["weakness_evidence"]
    assert 1 <= len(evidence) <= 3
    assert [item["knowledge_point_source_id"] for item in evidence] == (
        evaluated.json()["weak_knowledge_point_source_ids"]
    )
    assert all(item["evidence_count"] >= 1 for item in evidence)

    replayed_evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": assembly["stage_attempt_id"],
        },
    )
    assert replayed_evaluation.status_code == 200
    assert replayed_evaluation.json() == evaluated.json()
    with database.session_factory() as session:
        evaluated_events = list(
            session.scalars(
                select(LearningEvent).where(
                    LearningEvent.event_type == "stage_evaluated"
                )
            )
        )
    assert len(evaluated_events) == 1
    assert evaluated_events[0].payload["weakness_evidence"] == evidence

    plan = client.get(
        f"/api/v1/learning/sessions/{session_id}/remediation/"
        f"{assembly['stage_attempt_id']}"
    )
    assert plan.status_code == 200
    assert plan.json()["acknowledged"] is False
    assert plan.json()["routes"][0]["source_id"] in {"REM-01-001", "REM-01-002"}
    assert "进程基础概念薄弱" in plan.json()["routes"][0]["weakness_description"]
    assert plan.json()["routes"][0]["evidence"] == evidence[0]

    blocked = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "remediation_completion_required"

    completed = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/"
        f"{assembly['stage_attempt_id']}/complete",
        json={"client_event_id": "workflow:remediation-1"},
    )
    replayed = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/"
        f"{assembly['stage_attempt_id']}/complete",
        json={"client_event_id": "workflow:remediation-1"},
    )
    assert completed.status_code == 200
    assert replayed.status_code == 200
    assert replayed.json() == completed.json()

    allowed = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert allowed.status_code == 200
    with database.session_factory() as session:
        events = list(
            session.scalars(
                select(LearningEvent).where(
                    LearningEvent.event_type == "remediation_completed"
                )
            )
        )
    assert len(events) == 1


def test_stage_eval_v1_replay_without_structured_evidence_remains_readable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt_id, _ = _create_failed_stage_evaluation(
        client,
        seeded_ids,
        event_prefix="legacy-evaluation",
    )
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, stage_attempt_id)
        assert stage_attempt is not None
        stage_attempt.evaluation_version = "stage-eval-v1"

    replayed = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt_id,
        },
    )

    assert replayed.status_code == 200
    assert replayed.json()["evaluation_version"] == "stage-eval-v1"
    assert replayed.json()["weakness_evidence"] == []


def test_stage_eval_v2_replay_fails_closed_when_evidence_snapshot_is_missing(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt_id, _ = _create_failed_stage_evaluation(
        client,
        seeded_ids,
        event_prefix="missing-evidence",
    )
    with database.session_factory.begin() as session:
        evaluated_event = session.scalar(
            select(LearningEvent).where(
                LearningEvent.session_id == session_id,
                LearningEvent.event_type == "stage_evaluated",
            )
        )
        assert evaluated_event is not None
        payload = dict(evaluated_event.payload)
        payload.pop("weakness_evidence")
        evaluated_event.payload = payload

    replayed = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt_id,
        },
    )

    assert replayed.status_code == 409
    assert replayed.json()["detail"]["code"] == "stage_evaluation_evidence_invalid"


def test_stage_eval_v2_replay_fails_closed_when_evidence_snapshot_is_malformed(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt_id, _ = _create_failed_stage_evaluation(
        client,
        seeded_ids,
        event_prefix="malformed-evidence",
    )
    with database.session_factory.begin() as session:
        evaluated_event = session.scalar(
            select(LearningEvent).where(
                LearningEvent.session_id == session_id,
                LearningEvent.event_type == "stage_evaluated",
            )
        )
        assert evaluated_event is not None
        payload = dict(evaluated_event.payload)
        payload["weakness_evidence"] = [
            {
                "knowledge_point_source_id": "KP-01-001",
                "weighted_average_score": 2,
                "evidence_count": 0,
                "below_weakness_line_count": 0,
            }
        ]
        evaluated_event.payload = payload

    replayed = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt_id,
        },
    )

    assert replayed.status_code == 409
    assert replayed.json()["detail"]["code"] == "stage_evaluation_evidence_invalid"


def test_teacher_approved_weak_point_retest_uses_safe_small_question_count(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    policy = (
        "薄弱点小题量重测 (教师批准2026-07-30): "
        "题量=min(阶段题量,6,2x薄弱点数,安全题池上限), 下限2题."
    )
    with database.session_factory.begin() as session:
        stage = session.scalar(
            select(LearningStage).where(LearningStage.source_id == "STG-01-1")
        )
        blueprint = session.scalar(
            select(StageBlueprint).where(StageBlueprint.source_id == "TB-01-1")
        )
        points = list(
            session.scalars(
                select(KnowledgePoint)
                .where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
                .order_by(KnowledgePoint.source_id)
            )
        )
        existing_questions = list(
            session.scalars(
                select(Question)
                .where(Question.source_id.in_(("Q-0001", "Q-0002")))
                .order_by(Question.source_id)
            )
        )
        assert stage is not None and blueprint is not None
        assert len(points) == len(existing_questions) == 2
        blueprint.question_count = 4
        blueprint.retest_policy = policy
        blueprint.available_question_count = 8
        session.add_all(
            [
                QuestionKnowledgePoint(
                    question_id=existing_questions[0].id,
                    knowledge_point_id=points[1].id,
                    is_primary=False,
                    weight=1.0,
                ),
                QuestionKnowledgePoint(
                    question_id=existing_questions[1].id,
                    knowledge_point_id=points[0].id,
                    is_primary=False,
                    weight=1.0,
                ),
            ]
        )
        for number in range(3, 9):
            question = Question(
                content_version_id=seeded_ids["content_version_id"],
                source_id=f"Q-{number:04d}",
                source_type="fixture",
                chapter="进程管理",
                question_type="single_choice",
                prompt=f"Q-{number:04d}",
                standard_answer="A",
                review_status="approved",
            )
            session.add(question)
            session.flush()
            session.add(
                QuestionGovernance(
                    content_version_id=seeded_ids["content_version_id"],
                    question_id=question.id,
                    standardized_type="single_choice",
                    auto_score_eligibility="eligible",
                    source_governance_status="approved",
                    default_pool_eligible=True,
                )
            )
            session.add_all(
                [
                    QuestionKnowledgePoint(
                        question_id=question.id,
                        knowledge_point_id=point.id,
                        is_primary=index == 0,
                        weight=1.0,
                    )
                    for index, point in enumerate(points)
                ]
            )
        session.add_all(
            [
                RemediationRoute(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id=f"REM-SMALL-{index}",
                    knowledge_point_id=point.id,
                    stage_id=stage.id,
                    trigger_condition="阶段未通过",
                    weakness_description="薄弱点",
                    steps="完成针对性复习。",
                    completion_standard="完成复习。",
                    retest_strategy="薄弱点小题量重测。",
                    rule_status="approved",
                )
                for index, point in enumerate(points, start=1)
            ]
        )

    session_id = _create_session(client, seeded_ids)
    first = _assemble(client, session_id)
    assert first["question_count"] == 4
    for index, question_source_id in enumerate(first["question_source_ids"], start=1):
        attempted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": f"small-retest:wrong-{index}",
                "stage_attempt_id": first["stage_attempt_id"],
                "question_source_id": question_source_id,
                "response": "错误答案",
            },
        )
        assert attempted.status_code == 201
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": first["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is False
    assert set(evaluated.json()["weak_knowledge_point_source_ids"]) == {
        "KP-01-001",
        "KP-01-002",
    }
    completed = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/"
        f"{first['stage_attempt_id']}/complete",
        json={"client_event_id": "small-retest:remediation"},
    )
    assert completed.status_code == 200

    retest = _assemble(client, session_id)

    assert retest["attempt_number"] == 2
    assert retest["question_count"] == 3
    assert len(retest["question_source_ids"]) == 3


def test_teacher_course_discovery_is_scope_limited(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)

    response = client.get("/api/v1/teacher/courses", headers=headers)

    assert response.status_code == 200
    assert response.json() == [
        {
            "course_id": seeded_ids["course_id"],
            "course_code": "OS-TEST",
            "course_title": "操作系统",
            "current_content_version_label": "test-v1",
            "pending_mastery_inheritance_reviews": 0,
        }
    ]


def test_teacher_course_discovery_keeps_current_version_per_course(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        teacher = session.scalar(
            select(User).where(User.display_name == "课程教师")
        )
        teacher_role = session.scalar(select(Role).where(Role.code == "teacher"))
        assert teacher is not None
        assert teacher_role is not None
        current_version_course = Course(
            code="OS-TEACHER-V2",
            title="操作系统教师课程",
        )
        no_version_course = Course(
            code="OS-TEACHER-EMPTY",
            title="操作系统教师课程",
        )
        current_version = ContentVersion(
            label="teacher-v2",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/teacher-v2.xlsx",
            source_assets="/fixture/teacher-v2-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([current_version_course, no_version_course, current_version])
        session.flush()
        current_version_course.current_content_version_id = current_version.id
        session.add_all(
            [
                UserRole(
                    user_id=teacher.id,
                    role_id=teacher_role.id,
                    scope_type="course",
                    scope_id=current_version_course.id,
                ),
                UserRole(
                    user_id=teacher.id,
                    role_id=teacher_role.id,
                    scope_type="course",
                    scope_id=no_version_course.id,
                ),
            ]
        )

    response = client.get("/api/v1/teacher/courses", headers=headers)

    assert response.status_code == 200
    assert [
        {
            "course_code": item["course_code"],
            "course_title": item["course_title"],
            "current_content_version_label": item["current_content_version_label"],
        }
        for item in response.json()
    ] == [
        {
            "course_code": "OS-TEACHER-EMPTY",
            "course_title": "操作系统教师课程",
            "current_content_version_label": None,
        },
        {
            "course_code": "OS-TEACHER-V2",
            "course_title": "操作系统教师课程",
            "current_content_version_label": "teacher-v2",
        },
        {
            "course_code": "OS-TEST",
            "course_title": "操作系统",
            "current_content_version_label": "test-v1",
        },
    ]


def test_teacher_inbox_is_empty_without_pending_work(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)

    response = client.get("/api/v1/teacher/inbox", headers=headers)

    assert response.status_code == 200
    assert response.json() == []


def test_teacher_inbox_aggregates_pending_work_across_authorized_courses(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        teacher = session.scalar(
            select(User).where(User.display_name == "课程教师")
        )
        teacher_role = session.scalar(select(Role).where(Role.code == "teacher"))
        student = session.scalar(
            select(User).where(User.id == session.scalar(
                select(Enrollment.user_id).where(
                    Enrollment.course_id == seeded_ids["course_id"]
                )
            ))
        )
        assert teacher is not None
        assert teacher_role is not None
        assert student is not None
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.content_version_id
                == seeded_ids["content_version_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        other_course = Course(code="OS-TEACHER-IDLE", title="无待办课程")
        session.add(other_course)
        session.flush()
        session.add(
            UserRole(
                user_id=teacher.id,
                role_id=teacher_role.id,
                scope_type="course",
                scope_id=other_course.id,
            )
        )
        inheritance_review = MasteryInheritanceReview(
            review_key="inbox-aggregated-pending",
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=seeded_ids["content_version_id"],
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-01-001",
            reason_code="substantive_change",
            rule_version="mapping-v1",
            status="acknowledged",
        )
        session.add(inheritance_review)
        session.flush()
        session.add(
            MasteryInheritanceReviewDisposition(
                review_id=inheritance_review.id,
                course_id=seeded_ids["course_id"],
                course_path_binding_id=binding_id,
                client_event_id="inbox-agg-recheck",
                action="student_recheck",
            )
        )

    student_denied = client.get("/api/v1/teacher/inbox")
    assert student_denied.status_code == 403

    response = client.get("/api/v1/teacher/inbox", headers=headers)
    assert response.status_code == 200
    assert response.json() == [
        {
            "course_id": seeded_ids["course_id"],
            "course_code": "OS-TEST",
            "course_title": "操作系统",
            "current_content_version_label": "test-v1",
            "kind": "student_recheck_assignment",
            "pending_count": 1,
        }
    ]


def test_teacher_inbox_includes_ready_recheck_and_content_revision_handoffs(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.content_version_id
                == seeded_ids["content_version_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        session.add(
            MasteryInheritanceReview(
                review_key="inbox-recheck-ready",
                course_id=seeded_ids["course_id"],
                course_path_binding_id=binding_id,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=seeded_ids["content_version_id"],
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-01-001",
                reason_code="substantive_change",
                rule_version="mapping-v1",
                status="acknowledged",
            )
        )
        session.flush()
        recheck_review_id = session.scalar(
            select(MasteryInheritanceReview.id).where(
                MasteryInheritanceReview.review_key == "inbox-recheck-ready"
            )
        )
        handoff_review = MasteryInheritanceReview(
            review_key="inbox-content-revision",
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=seeded_ids["content_version_id"],
            source_knowledge_point_source_id="KP-01-002",
            target_knowledge_point_source_id="KP-01-002",
            reason_code="substantive_change",
            rule_version="mapping-v1",
            status="acknowledged",
        )
        session.add(handoff_review)
        session.flush()
        session.add_all(
            [
                MasteryInheritanceReviewDisposition(
                    review_id=recheck_review_id,
                    course_id=seeded_ids["course_id"],
                    course_path_binding_id=binding_id,
                    client_event_id="inbox-recheck-plan",
                    action="student_recheck",
                ),
                MasteryInheritanceReviewDisposition(
                    review_id=handoff_review.id,
                    course_id=seeded_ids["course_id"],
                    course_path_binding_id=binding_id,
                    client_event_id="inbox-revision-plan",
                    action="content_revision",
                ),
            ]
        )

    response = client.get("/api/v1/teacher/inbox", headers=headers)

    assert response.status_code == 200
    assert [
        {"kind": item["kind"], "pending_count": item["pending_count"]}
        for item in response.json()
        if item["kind"] in {"student_recheck_assignment", "content_revision_handoff"}
    ] == [
        {"kind": "student_recheck_assignment", "pending_count": 1},
        {"kind": "content_revision_handoff", "pending_count": 1},
    ]


def test_stage_attempt_readable_across_student_sessions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    """换会话恢复作答: assemble 409 返回的旧会话 attempt 必须可读(本人归属)。

    assemble 的 in-progress 判定按 (user, course, content_version) 全局,
    学生重新登录后前端会用新 session 收到挂在旧 session 的 attempt id;
    读取端必须与该语义一致, 否则学生被 stage_attempt_not_found 卡死。
    """
    # 复刻真实断裂形态: 首个会话未绑定 stage(如概览驱动的学习会话),
    # 重进页面后前端携带 stage_source_id 再开新会话。
    first_response = client.post(
        "/api/v1/learning/sessions", json=dict(seeded_ids)
    )
    assert first_response.status_code in (200, 201)
    first_session = first_response.json()["id"]
    assembly = _assemble(client, first_session)
    attempt_id = str(assembly["stage_attempt_id"])
    question_source_id = str(assembly["question_source_ids"][0])
    assets_root = tmp_path / "cross-session-assets"
    figure = assets_root / "figures" / "assigned.png"
    figure.parent.mkdir(parents=True)
    figure.write_bytes(b"\x89PNG\r\n\x1a\ncross-session")
    client.app.state.settings.content_assets = assets_root
    with database.session_factory.begin() as session:
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        assert content_version is not None
        content_version.assets_sha256 = sha256_asset_tree(assets_root)[0]
        session.add(
            ContentAsset(
                content_version_id=seeded_ids["content_version_id"],
                source_id="AST-CROSS-SESSION",
                asset_scope="question",
                question_source_id=question_source_id,
                asset_type="image",
                primary_relative_path="figures/assigned.png",
                hash_manifest=hashlib.sha256(figure.read_bytes()).hexdigest(),
                review_status="approved",
            )
        )

    second_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert second_response.status_code in (200, 201)
    second_session = second_response.json()["id"]
    assert second_session != first_session

    resumed = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": second_session, "stage_source_id": "STG-01-1"},
    )
    assert resumed.status_code == 409
    assert resumed.json()["detail"] == {
        "code": "stage_attempt_in_progress",
        "stage_attempt_id": attempt_id,
    }

    with database.session_factory.begin() as session:
        session.add(
            LearningStage(
                content_version_id=seeded_ids["content_version_id"],
                source_id="STG-01-OTHER",
                stage_order=99,
                chapter_order=1,
                chapter="进程管理",
                difficulty_level="基础",
                objective="另一阶段",
                pass_condition="得分达到 80%",
                failure_action="进入补弱",
                parameter_status="approved",
            )
        )
    client.app.state.settings.beginner_stage_source_ids.append("STG-01-OTHER")
    wrong_stage_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-OTHER"},
    )
    assert wrong_stage_response.status_code == 201
    wrong_stage_session = wrong_stage_response.json()["id"]
    wrong_stage_submit = client.post(
        f"/api/v1/learning/sessions/{wrong_stage_session}/attempts",
        json={
            "client_event_id": "workflow:wrong-stage-answer",
            "stage_attempt_id": attempt_id,
            "question_source_id": question_source_id,
            "response": "A",
        },
    )
    assert wrong_stage_submit.status_code == 404
    assert wrong_stage_submit.json()["detail"]["code"] == (
        "stage_attempt_not_found"
    )

    final_review_position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "final_review",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "workflow:cross-path-position",
        },
    )
    assert final_review_position.status_code == 200
    final_review_session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "learning_path_id": final_review_position.json()["path_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert final_review_session_response.status_code == 201
    cross_path_submit = client.post(
        "/api/v1/learning/sessions/"
        f"{final_review_session_response.json()['id']}/attempts",
        json={
            "client_event_id": "workflow:cross-path-answer",
            "stage_attempt_id": attempt_id,
            "question_source_id": question_source_id,
            "response": "A",
        },
    )
    assert cross_path_submit.status_code == 404
    assert cross_path_submit.json()["detail"]["code"] == (
        "stage_attempt_not_found"
    )

    response = client.get(
        f"/api/v1/learning/sessions/{second_session}/stage-attempts/{attempt_id}"
    )
    assert response.status_code == 200
    assert response.json()["stage_attempt_id"] == attempt_id

    asset = client.get(
        f"/api/v1/learning/sessions/{second_session}/stage-attempts/{attempt_id}/"
        f"questions/{question_source_id}/assets/AST-CROSS-SESSION/primary"
    )
    assert asset.status_code == 200
    assert asset.content == figure.read_bytes()

    correct_response = {"Q-0001": "A", "Q-0002": "C"}[question_source_id]
    submitted = client.post(
        f"/api/v1/learning/sessions/{second_session}/attempts",
        json={
            "client_event_id": "workflow:cross-session-answer",
            "stage_attempt_id": attempt_id,
            "question_source_id": question_source_id,
            "response": correct_response,
        },
    )
    assert submitted.status_code == 201
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": second_session,
            "stage_attempt_id": attempt_id,
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is True


@pytest.mark.parametrize("foreign_session", [False, True])
@pytest.mark.parametrize("operation", ["read", "submit", "evaluate"])
def test_authenticated_students_cannot_access_each_others_attempts(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    foreign_session: bool,
    operation: str,
) -> None:
    owner_session = _create_session(client, seeded_ids)
    assembly = _assemble(client, owner_session)
    attempt_id = str(assembly["stage_attempt_id"])
    owner_headers = dict(client.headers)
    token = "osa_other_student_isolation_0123456789abcdef"
    with database.session_factory.begin() as db:
        student = User(display_name="隔离测试学生B")
        db.add(student)
        db.flush()
        role_id = db.scalar(select(Role.id).where(Role.code == "student"))
        db.add_all([
            UserRole(user_id=student.id, role_id=role_id, scope_type="course",
                     scope_id=seeded_ids["course_id"]),
            Enrollment(user_id=student.id, course_id=seeded_ids["course_id"]),
            PilotConsentEvent(user_id=student.id, consent_version="pilot-consent-v1",
                              policy_sha256=client.app.state.settings.pilot_consent_policy_sha256,
                              decision="granted", adult_confirmed=True),
            AccessToken(user_id=student.id, label="pytest-cross-student",
                        token_digest=digest_access_token(
                            token, client.app.state.settings.resolved_auth_token_pepper),
                        expires_at=datetime.now(UTC) + timedelta(hours=1)),
        ])
    client.headers["Authorization"] = f"Bearer {token}"
    assert client.get("/api/v1/learning/overview").status_code == 200
    other_session = _create_session(client, seeded_ids)
    context = owner_session if foreign_session else other_session
    before = client.get(
        f"/api/v1/learning/sessions/{owner_session}/stage-attempts/{attempt_id}",
        headers=owner_headers,
    )
    assert before.status_code == 200
    if operation == "read":
        response = client.get(
            f"/api/v1/learning/sessions/{context}/stage-attempts/{attempt_id}")
    elif operation == "submit":
        response = client.post(f"/api/v1/learning/sessions/{context}/attempts", json={
            "client_event_id": "cross-student-must-not-write",
            "stage_attempt_id": attempt_id,
            "question_source_id": assembly["question_source_ids"][0],
            "response": "A",
        })
    else:
        response = client.post("/api/v1/stages/evaluate", json={
            "session_id": context, "stage_attempt_id": attempt_id})
    assert response.status_code in (403, 404)
    assert response.status_code != 401  # B remains authenticated: ownership, not logout.
    assert client.get("/api/v1/learning/overview").status_code == 200
    after = client.get(
        f"/api/v1/learning/sessions/{owner_session}/stage-attempts/{attempt_id}",
        headers=owner_headers,
    )
    assert after.status_code == 200
    assert after.json() == before.json()
    with database.session_factory() as db:
        assert db.scalar(select(QuestionAttempt.id).where(
            QuestionAttempt.stage_attempt_id == attempt_id)) is None


def test_assigned_asset_fails_closed_when_question_review_is_withdrawn(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    session_id = _create_session(client, seeded_ids)
    assembly = _assemble(client, session_id)
    attempt_id = str(assembly["stage_attempt_id"])
    question_source_id = str(assembly["question_source_ids"][0])
    assets_root = tmp_path / "withdrawn-review-assets"
    figure = assets_root / "figures" / "assigned.png"
    figure.parent.mkdir(parents=True)
    figure.write_bytes(b"\x89PNG\r\n\x1a\nwithdrawn")
    client.app.state.settings.content_assets = assets_root
    with database.session_factory.begin() as session:
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        question = session.scalar(
            select(Question).where(
                Question.content_version_id == seeded_ids["content_version_id"],
                Question.source_id == question_source_id,
            )
        )
        assert content_version is not None
        assert question is not None
        content_version.assets_sha256 = sha256_asset_tree(assets_root)[0]
        session.add(
            ContentAsset(
                content_version_id=seeded_ids["content_version_id"],
                source_id="AST-WITHDRAWN",
                asset_scope="question",
                question_source_id=question_source_id,
                asset_type="image",
                primary_relative_path="figures/assigned.png",
                hash_manifest=hashlib.sha256(figure.read_bytes()).hexdigest(),
                review_status="approved",
            )
        )
        question.review_status = "pending"

    asset = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/{attempt_id}/"
        f"questions/{question_source_id}/assets/AST-WITHDRAWN/primary"
    )
    assert asset.status_code == 404

    submitted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "workflow:withdrawn-question-answer",
            "stage_attempt_id": attempt_id,
            "question_source_id": question_source_id,
            "response": "A",
        },
    )
    assert submitted.status_code == 409
    assert submitted.json()["detail"]["code"] == "question_not_approved"


def test_failed_attempt_remediation_and_retest_resume_across_sessions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    first_session, attempt_id, evaluated = _create_failed_stage_evaluation(
        client,
        seeded_ids,
        event_prefix="workflow:cross-session-remediation",
    )
    assert evaluated["passed"] is False
    with database.session_factory.begin() as session:
        original = session.get(LearningSession, first_session)
        assert original is not None
        original.status = "completed"

    second_session = _create_session(client, seeded_ids)
    assert second_session != first_session
    blocked = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": second_session, "stage_source_id": "STG-01-1"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == {
        "code": "remediation_completion_required",
        "stage_attempt_id": attempt_id,
    }

    plan = client.get(
        f"/api/v1/learning/sessions/{second_session}/remediation/{attempt_id}"
    )
    assert plan.status_code == 200
    completed = client.post(
        f"/api/v1/learning/sessions/{second_session}/remediation/"
        f"{attempt_id}/complete",
        json={"client_event_id": "workflow:cross-session-remediation:complete"},
    )
    assert completed.status_code == 200

    retest = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": second_session, "stage_source_id": "STG-01-1"},
    )
    assert retest.status_code == 200
    assert retest.json()["attempt_number"] == 2


def test_concurrent_attempt_winner_rechecks_generation_after_rollback(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """The post-IntegrityError winner path cannot replay an A1 snapshot in A2."""
    session_id = _create_session(client, seeded_ids)
    assembled = _assemble(client, session_id)
    winner = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "race-winner-a1",
            "stage_attempt_id": assembled["stage_attempt_id"],
            "question_source_id": assembled["question_source_ids"][0],
            "response": "A",
        },
    )
    assert winner.status_code == 201
    with database.session_factory.begin() as session:
        learning_session = session.get(LearningSession, session_id)
        token = session.scalar(select(AccessToken).where(AccessToken.label == "pytest"))
        course = session.get(Course, seeded_ids["course_id"])
        a1 = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.status == "active",
            )
        )
        assert learning_session is not None and token is not None
        assert course is not None and a1 is not None
        bridge = ContentVersion(
            label="race-bridge-b1",
            workbook_sha256="3" * 64,
            assets_sha256="4" * 64,
            source_workbook="/fixture/race-bridge.xlsx",
            source_assets="/fixture/race-bridge-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(bridge)
        session.flush()
        a1.status = "retired"
        course.current_content_version_id = bridge.id
        b1 = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=bridge.id,
            status="active",
        )
        session.add(b1)
        session.flush()
        b1.status = "retired"
        course.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )
        user_id, access_token_id = learning_session.user_id, token.id

    payload = AttemptCreate(
        client_event_id="race-winner-a1",
        stage_attempt_id=assembled["stage_attempt_id"],
        question_source_id=assembled["question_source_ids"][0],
        response="A",
    )
    principal = Principal(
        user_id=user_id,
        access_token_id=access_token_id,
        roles=frozenset({"student"}),
        role_assignments=(RoleAssignment("student", "course", seeded_ids["course_id"]),),
    )
    request = Request(
        {"type": "http", "method": "POST", "path": "/", "app": client.app}
    )
    with database.session_factory() as session:
        session.rollback()
        with pytest.raises(Exception) as blocked:
            learning_api._resolve_concurrent_attempt_insert(
                session,
                session_id=session_id,
                stage_attempt_id=assembled["stage_attempt_id"],
                payload=payload,
                principal=principal,
                request=request,
            )
    assert getattr(blocked.value, "status_code", None) == 409
    assert getattr(blocked.value, "detail", {}) == {"code": "content_generation_changed"}
