from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_lesson_checkpoints import _payload

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    Role,
    TeachingContentBlock,
    UserRole,
)
from os_agent_system.modules.learning.models import LearningEvent


def test_feedback_is_versioned_idempotent_and_teachers_cannot_fake_corrections(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {**context, "client_event_id": f"feedback:{uuid4()}",
            "category": "unclear", "message": "请说明资源管理与应用业务的分工。",
            "block_source_id": "CP-1"}
    posted = client.post("/api/v1/learning/content-feedback", json=body)
    assert posted.status_code == 200, posted.text
    assert posted.json()["content_version_id"] == context["content_version_id"]
    assert client.post("/api/v1/learning/content-feedback", json=body).json() == posted.json()
    assert client.post("/api/v1/learning/content-feedback", json={
        **body, "message": "changed"}).status_code == 409
    assert client.get("/api/v1/teacher/content-feedback", params={
        "course_id": context["course_id"]}).status_code == 403
    assert len(client.get("/api/v1/learning/content-feedback", params=context).json()["items"]) == 1
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        teacher = Role(code="teacher", name="教师")
        db.add(teacher)
        db.flush()
        assert user_id
        db.add(UserRole(user_id=user_id, role_id=teacher.id,
                        scope_type="course", scope_id=str(context["course_id"])))
    listing = client.get("/api/v1/teacher/content-feedback", params={
        "course_id": context["course_id"]})
    assert listing.status_code == 200, listing.text
    endpoint = f"/api/v1/teacher/content-feedback/{posted.json()['id']}/resolve"
    decision = {"client_event_id": f"feedback-resolve:{uuid4()}", "action": "corrected",
                "note": "已修正", "corrected_content_version_id": context["content_version_id"]}
    assert client.post(endpoint, params={"course_id": context["course_id"]},
                       json=decision).status_code == 409
    decision = {**decision, "action": "correction_planned", "note": "将补充更清楚的分工图。",
                "corrected_content_version_id": None}
    resolved = client.post(endpoint, params={"course_id": context["course_id"]}, json=decision)
    assert resolved.status_code == 200, resolved.text
    assert client.post(endpoint, params={"course_id": context["course_id"]},
                       json=decision).json() == resolved.json()
    own = client.get("/api/v1/learning/content-feedback", params=context)
    assert own.json()["items"][0]["status"] == "correction_planned"
    assert client.get("/api/v1/teacher/content-feedback", params={
        "course_id": str(uuid4())}).status_code == 403
    with database.session_factory() as db:
        assert len(list(db.scalars(select(LearningEvent)))) == 2


def test_feedback_location_and_current_generation_are_authorized(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {**context, "client_event_id": f"feedback:{uuid4()}",
            "category": "answer", "message": "一个具体问题", "block_source_id": "other-point"}
    assert client.post("/api/v1/learning/content-feedback", json=body).status_code == 404
    assert client.post("/api/v1/learning/content-feedback", json={
        **body, "content_version_id": str(uuid4())}).status_code == 409
    client.headers.pop("Authorization")
    assert client.post("/api/v1/learning/content-feedback", json=body).status_code == 401


def test_correction_needs_active_matching_publication_and_actual_location_change(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    posted = client.post("/api/v1/learning/content-feedback", json={
        **context, "client_event_id": f"feedback:{uuid4()}", "category": "unclear",
        "message": "这处没有讲清责任分工。", "block_source_id": "CP-1"})
    assert posted.status_code == 200
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        assert user_id
        teacher = Role(code="teacher", name="教师")
        db.add(teacher)
        db.flush()
        db.add(UserRole(user_id=user_id, role_id=teacher.id,
            scope_type="course", scope_id=seeded_ids["course_id"]))
        version = ContentVersion(label="correction-v2", workbook_sha256="c"*64,
            assets_sha256="d"*64, source_workbook="/fixture/new.xlsx", source_assets="/fixture/new",
            status="published", validation_status="ready", validation_report={},
            teacher_approved=True, published_at=datetime.now(UTC))
        db.add(version)
        db.flush()
        binding = CoursePathContentBinding(course_id=seeded_ids["course_id"],
            content_version_id=version.id, path_type="exam_408", status="retired")
        db.add(binding)
        db.flush()
        version_id, binding_id = version.id, binding.id
    endpoint = f"/api/v1/teacher/content-feedback/{posted.json()['id']}/resolve"
    decision = {"client_event_id": f"feedback-resolve:{uuid4()}", "action": "corrected",
        "note": "已补清责任分工。", "corrected_content_version_id": version_id}
    params = {"course_id": seeded_ids["course_id"]}
    assert client.post(endpoint, params=params, json=decision).status_code == 409
    with database.session_factory.begin() as db:
        old = db.get(CoursePathContentBinding, str(context["course_path_binding_id"]))
        binding = db.get(CoursePathContentBinding, binding_id)
        course = db.get(Course, seeded_ids["course_id"])
        assert old and binding and course
        old.status = "retired"
        db.flush()
        binding.path_type = "course_current"
        binding.status = "active"
        course.current_content_version_id = version_id
    assert client.post(endpoint, params=params, json=decision).status_code == 409
    with database.session_factory.begin() as db:
        point = KnowledgePoint(content_version_id=version_id, source_id="KP-01-001",
            chapter="基础", node_type="knowledge_point", name="资源管理", review_status="approved")
        db.add(point)
        db.flush()
        old_block = db.scalar(select(TeachingContentBlock).where(
            TeachingContentBlock.content_version_id == seeded_ids["content_version_id"],
            TeachingContentBlock.source_id == "CP-1"))
        assert old_block
        block = TeachingContentBlock(content_version_id=version_id, knowledge_point_id=point.id,
            source_id="CP-1", block_order=1, block_type="example", payload=old_block.payload,
            source_reference="fixture", review_status="approved")
        db.add(block)
        db.flush()
        block_id = block.id
    unchanged = client.post(endpoint, params=params, json=decision)
    assert unchanged.status_code == 409
    assert unchanged.json()["detail"]["code"] == "feedback_correction_location_unchanged"
    with database.session_factory.begin() as db:
        block = db.get(TeachingContentBlock, block_id)
        assert block
        block.text = "系统协调资源，应用处理自己的业务内容。"
    accepted = client.post(endpoint, params=params, json=decision)
    assert accepted.status_code == 200, accepted.text
    with database.session_factory.begin() as db:
        binding = db.get(CoursePathContentBinding, binding_id)
        assert binding
        binding.status = "retired"
    # Already accepted writes replay faithfully even after another generation change.
    assert client.post(endpoint, params=params, json=decision).json() == accepted.json()
