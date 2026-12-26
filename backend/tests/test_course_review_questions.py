from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    CoursePathContentBinding,
    Enrollment,
    Question,
    Role,
    UserRole,
)


def test_only_exact_readonly_reviewer_receives_course_answers(
    client: TestClient, database: Database, seeded_ids: dict[str, str]
) -> None:
    params = {"course_id": seeded_ids["course_id"], "stage_source_id": "STG-01-1"}
    url = "/api/v1/learning/knowledge-points/KP-01-001"
    with database.session_factory.begin() as db:
        questions = list(db.scalars(select(Question)))
        for question in questions:
            question.source_type = "原创初学者练习"
            question.explanation = "先判断资源由谁管理，再结合题意作答。"
            # The historical workbook stores some choice options as one JSON string.
            question.options = "A.处理器 B.内存 C.设备 D.文件"  # type: ignore[assignment]
    public = client.get(url, params=params)
    assert public.status_code == 200
    assert public.json()["review_course_questions"] == []

    with database.session_factory.begin() as db:
        version = db.get(ContentVersion, seeded_ids["content_version_id"])
        active = db.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"],
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
        ))
        enrollment = db.scalar(select(Enrollment).where(
            Enrollment.course_id == seeded_ids["course_id"]
        ))
        assert version is not None and active is not None and enrollment is not None
        version.status, version.teacher_approved = "staging", False
        active.status = "retired"
        preview_role = Role(code="content_previewer", name="内容预览者")
        draft = CoursePathContentBinding(
            course_id=seeded_ids["course_id"], content_version_id=version.id,
            path_type="course_current", status="draft",
        )
        db.add_all([preview_role, draft])
        db.flush()
        assignment = UserRole(user_id=enrollment.user_id, role_id=preview_role.id,
                              scope_type="content_version", scope_id=version.id)
        db.add(assignment)
        db.flush()
        assignment_id, draft_id, user_id = assignment.id, draft.id, enrollment.user_id
    preview = client.get(url, params=params)
    assert preview.status_code == 200
    questions = preview.json()["review_course_questions"]
    assert questions
    assert all(question["standard_answer"] for question in questions)
    assert all(question["explanation"] for question in questions)
    assert all(question["option_text"] == "A.处理器 B.内存 C.设备 D.文件" for question in questions)

    with database.session_factory.begin() as db:
        assignment = db.get(UserRole, assignment_id)
        assert assignment is not None
        assignment.scope_id = "revoked-preview-scope"
        db.add(ContentReviewQaAuthorization(
            user_id=user_id, course_id=seeded_ids["course_id"],
            course_path_binding_id=draft_id,
            content_version_id=seeded_ids["content_version_id"],
            intended_delta_sha256="a" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1), status="active",
        ))
    qa = client.get(url, params=params)
    assert qa.status_code == 200
    assert qa.json()["access_mode"] == "review_qa"
    assert qa.json()["review_course_questions"] == []
