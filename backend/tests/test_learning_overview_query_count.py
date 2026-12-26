from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Role,
    StageBlueprint,
    UserRole,
)


def _add_overview_course(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    index: int,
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
        course = Course(
            code=f"OS-OVERVIEW-{index}",
            title=f"概览批量课程 {index}",
        )
        version = ContentVersion(
            label=f"overview-v{index}",
            workbook_sha256=f"{index:064x}",
            assets_sha256=f"{index + 10:064x}",
            source_workbook=f"/fixture/overview-{index}.xlsx",
            source_assets=f"/fixture/overview-{index}",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([course, version])
        session.flush()
        course.current_content_version_id = version.id
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id="KP-01-001",
            chapter_order=1,
            chapter="进程管理",
            learning_unit="进程基础",
            node_type="knowledge_point",
            name="进程",
            review_status="approved",
        )
        stage = LearningStage(
            content_version_id=version.id,
            source_id="STG-01-1",
            stage_order=1,
            chapter_order=1,
            chapter="进程管理",
            difficulty_level="基础",
            objective="掌握进程管理基础",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add_all([point, stage])
        session.flush()
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=version.id,
                    status="active",
                ),
                Enrollment(user_id=student_id, course_id=course.id),
                UserRole(
                    user_id=student_id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                LearningStageKnowledgePoint(
                    content_version_id=version.id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=version.id,
                    source_id="TB-01-1",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def _replace_seeded_course_with_review_draft(
    database: Database,
    seeded_ids: dict[str, str],
) -> tuple[str, str, str]:
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        student_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        active_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None
        assert student_id is not None
        assert active_binding is not None
        version = ContentVersion(
            label="review-draft-b",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/review-draft-b.xlsx",
            source_assets="/fixture/review-draft-b",
            status="staging",
            validation_status="ready",
            validation_report={},
            teacher_approved=False,
        )
        session.add(version)
        session.flush()
        active_binding.status = "retired"
        draft_binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=version.id,
            status="draft",
        )
        session.add(draft_binding)
        session.flush()
        return student_id, version.id, draft_binding.id


@pytest.mark.parametrize("course_count", [1, 2, 3])
def test_learning_overview_batches_selects_across_visible_courses(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    course_count: int,
) -> None:
    for index in range(2, course_count + 1):
        _add_overview_course(database, seeded_ids, index=index)

    select_count = 0

    def _count_selects(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal select_count
        if statement.lstrip().upper().startswith("SELECT"):
            select_count += 1

    event.listen(database.engine, "before_cursor_execute", _count_selects)
    try:
        response = client.get("/api/v1/learning/overview")
    finally:
        event.remove(database.engine, "before_cursor_execute", _count_selects)

    assert response.status_code == 200
    assert len(response.json()) == course_count
    assert all(item["available_paths"] == ["beginner"] for item in response.json())
    # Five batched learning-product reads; still constant for 1, 2, or 3 courses.
    assert select_count == 21
    assert select_count <= 21, f"overview SELECTs must be request-batched, got {select_count}"


def test_learning_overview_keeps_course_current_review_scope_exact(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_overview_course(database, seeded_ids, index=2)
    student_id, draft_version_id, draft_binding_id = _replace_seeded_course_with_review_draft(
        database,
        seeded_ids,
    )

    ordinary = client.get("/api/v1/learning/overview")
    assert ordinary.status_code == 200
    ordinary_by_code = {item["course_code"]: item for item in ordinary.json()}
    assert set(ordinary_by_code) == {"OS-TEST", "OS-OVERVIEW-2"}
    assert ordinary_by_code["OS-TEST"] == {
        "course_id": seeded_ids["course_id"],
        "course_code": "OS-TEST",
        "course_title": "操作系统",
        "content_version_id": "",
        "content_version_label": "",
        "teacher_review_status": None,
        "exam_408_teacher_review_status": None,
        "access_mode": "preview",
        "learning_access_mode": "content_under_review",
        "available_paths": [],
        "selected_learning_goal": "beginner",
        "continue_target": None,
        "chapters": [],
        "stages": [],
        "next_action": None,
    }
    assert ordinary_by_code["OS-OVERVIEW-2"]["learning_access_mode"] == "public"

    with database.session_factory.begin() as session:
        session.add(
            ContentReviewQaAuthorization(
                user_id=student_id,
                course_id=seeded_ids["course_id"],
                course_path_binding_id=draft_binding_id,
                content_version_id=draft_version_id,
                intended_delta_sha256="e" * 64,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
                status="active",
            )
        )

    review_qa = client.get("/api/v1/learning/overview")
    assert review_qa.status_code == 200
    review_qa_by_code = {item["course_code"]: item for item in review_qa.json()}
    assert review_qa_by_code["OS-TEST"]["content_version_id"] == draft_version_id
    assert review_qa_by_code["OS-TEST"]["access_mode"] == "preview"
    assert review_qa_by_code["OS-OVERVIEW-2"]["content_version_label"] == "overview-v2"

    with database.session_factory.begin() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == draft_binding_id
            )
        )
        assert authorization is not None
        authorization.status = "revoked"
        preview_role = Role(code="content_previewer", name="内容预览者")
        session.add(preview_role)
        session.flush()
        session.add(
            UserRole(
                user_id=student_id,
                role_id=preview_role.id,
                scope_type="content_version",
                scope_id=draft_version_id,
            )
        )

    preview = client.get("/api/v1/learning/overview")
    assert preview.status_code == 200
    preview_by_code = {item["course_code"]: item for item in preview.json()}
    assert preview_by_code["OS-TEST"]["content_version_id"] == draft_version_id
    assert preview_by_code["OS-OVERVIEW-2"]["content_version_label"] == "overview-v2"
    read_only = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": draft_version_id,
            "stage_source_id": "STG-01-1",
        },
    )
    assert read_only.status_code == 409
    assert read_only.json()["detail"]["code"] == "teacher_review_read_only"
