from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_content_review_qa_authorization import _bind_test_qa_ledger
from test_learning_record_qa_api import _draft_review_binding
from test_qa_api import ScriptedGateway, _candidate, _response, _track_pool

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
    LayeredContent,
    Question,
    UserRole,
)

VALID_REQUEST_ID = "record-course-qa:00000000-0000-4000-8000-000000000801"
HIT_EXPLANATION = "PCB-COURSE-UNIQUE-MARKER-7b21"
OTHER_EXPLANATION = "SWITCH-COURSE-UNIQUE-MARKER-3e08"
OUT_OF_SCOPE_EXPLANATION = "OUTSCOPE-COURSE-UNIQUE-MARKER-1a44"
UNIQUE_STEM = "LEAK-STEM-COURSE-UNIQUE-9c55"
COURSE_QUESTION = "什么是进程状态?"


def _post(
    client: TestClient,
    seeded_ids: dict[str, str],
    *,
    question: str = COURSE_QUESTION,
    request_id: str | None = VALID_REQUEST_ID,
    extra: dict[str, object] | None = None,
) -> object:
    headers = {"Idempotency-Key": request_id} if request_id is not None else {}
    body: dict[str, object] = {
        "course_id": seeded_ids["course_id"],
        "question": question,
    }
    if extra:
        body.update(extra)
    return client.post(
        "/api/v1/learning/record/course-qa",
        headers=headers,
        json=body,
    )


def _count_interactions(database: Database) -> int:
    with database.session_factory() as session:
        return int(session.scalar(select(func.count(AiInteraction.id))) or 0)


def test_record_course_qa_preview_is_read_only_before_interaction(
    client: TestClient, database: Database, seeded_ids: dict[str, str]
) -> None:
    user_id, _ = _draft_review_binding(database, seeded_ids)
    with database.session_factory.begin() as session:
        from os_agent_system.modules.content.models import Role

        role = Role(code="content_previewer", name="preview")
        session.add(role)
        session.flush()
        session.add(
            UserRole(
                user_id=user_id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=seeded_ids["content_version_id"],
            )
        )
    client.app.state.model_gateway = ScriptedGateway([_response()])
    response = _post(client, seeded_ids, question="请比较进程与线程")
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "teacher_review_read_only"
    )
    assert _count_interactions(database) == 0


@pytest.mark.parametrize("mode", ["revoked", "expired"])
def test_record_course_qa_review_authorization_change_fails_finish_and_replay(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_course_explanations(database, seeded_ids)
    user_id, binding_id = _draft_review_binding(database, seeded_ids)
    from datetime import UTC, datetime, timedelta

    with database.session_factory.begin() as session:
        authorization = ContentReviewQaAuthorization(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            content_version_id=seeded_ids["content_version_id"],
            intended_delta_sha256="b" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            status="active",
        )
        session.add(authorization)
        session.flush()
        authorization_id = authorization.id
    _bind_test_qa_ledger(
        database,
        tmp_path,
        monkeypatch,
        authorization_id=authorization_id,
        allowed_tables={"ai_interactions": 4, "ai_citations": 20},
        allowed_event_types=["qa_interaction_generated"],
    )
    gateway = ScriptedGateway([_response()])

    def invalidate() -> None:
        with database.session_factory.begin() as session:
            authorization = session.get(ContentReviewQaAuthorization, authorization_id)
            assert authorization is not None
            if mode == "revoked":
                authorization.status = "revoked"
            else:
                authorization.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    gateway.on_generate = invalidate
    client.app.state.model_gateway = gateway
    response = _post(client, seeded_ids)
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "content_generation_changed"
    )
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert (
            interaction.processing_status == "retryable_failed"
            and interaction.structured_output is None
        )
    replay = _post(client, seeded_ids, question="请比较进程与线程")
    assert (
        replay.status_code == 409
        and replay.json()["detail"]["code"] == "content_generation_changed"
    )


def _seed_course_explanations(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        points = {point.source_id: point for point in session.scalars(select(KnowledgePoint))}
        points["KP-01-001"].name = "进程状态"
        points["KP-01-002"].name = "上下文切换"
        points["KP-99-001"].name = "进程状态"
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        assert question is not None
        question.prompt = UNIQUE_STEM
        session.add_all(
            [
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-01-001",
                    knowledge_point_id=points["KP-01-001"].id,
                    beginner_explanation=HIT_EXPLANATION,
                    reinforcement_explanation="进程状态描述进程当前处于什么运行情形。",
                    exam_extension="考试扩展不应进入档案课程答疑。",
                    review_status="approved",
                ),
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-01-002",
                    knowledge_point_id=points["KP-01-002"].id,
                    beginner_explanation=OTHER_EXPLANATION,
                    review_status="approved",
                ),
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-99-001",
                    knowledge_point_id=points["KP-99-001"].id,
                    beginner_explanation=OUT_OF_SCOPE_EXPLANATION,
                    review_status="approved",
                ),
            ]
        )


def test_record_course_qa_answers_from_selected_approved_points(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    normal_privacy_consent: None,
) -> None:
    _seed_course_explanations(database, seeded_ids)
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    "answered",
                    answer="进程状态描述进程当前处于什么运行情形。",
                )
            )
        ]
    )
    client.app.state.model_gateway = gateway

    get_before = _count_interactions(database)
    get_record = client.get(
        "/api/v1/learning/record",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert get_record.status_code == 200
    assert _count_interactions(database) == get_before

    response = _post(client, seeded_ids)
    replay = _post(client, seeded_ids)

    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "answered"
    assert body["citations"]
    assert replay.json() == body
    assert len(gateway.requests) == 1
    assert gateway.requests[0].purpose == "course_qa"
    prompt = gateway.requests[0].input_text
    assert HIT_EXPLANATION in prompt
    assert OTHER_EXPLANATION not in prompt
    assert OUT_OF_SCOPE_EXPLANATION not in prompt
    assert UNIQUE_STEM not in prompt
    assert "考试扩展不应进入档案课程答疑" not in prompt
    assert "下一步任务" not in prompt
    with database.session_factory() as session:
        rows = list(session.scalars(select(AiInteraction)))
    assert len(rows) == 1
    assert rows[0].purpose == "learning_record_course_qa"
    assert rows[0].client_request_id == VALID_REQUEST_ID


def test_record_course_qa_no_hit_does_not_call_model(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_course_explanations(database, seeded_ids)
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        question="斐波那契数列的第10项是多少?",
        request_id="record-course-qa:00000000-0000-4000-8000-000000000802",
    )

    assert response.status_code == 200
    assert response.json()["result"] == "blocked"
    assert gateway.requests == []
    assert _count_interactions(database) == 1


def test_record_course_qa_releases_database_before_gateway(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_course_explanations(database, seeded_ids)
    tracker = _track_pool(database)
    gateway = ScriptedGateway([_response()])

    def assert_connection_released() -> None:
        assert tracker.active == 0

    gateway.on_generate = assert_connection_released
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids)

    assert response.status_code == 200
    assert tracker.active == 0
    assert tracker.peak >= 1


def test_record_course_qa_revalidates_content_version_after_gateway_returns(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_course_explanations(database, seeded_ids)
    gateway = ScriptedGateway([_response()])

    def replace_current_generation() -> None:
        with database.session_factory.begin() as session:
            original = session.get(ContentVersion, seeded_ids["content_version_id"])
            course = session.get(Course, seeded_ids["course_id"])
            first = session.scalar(
                select(CoursePathContentBinding).where(
                    CoursePathContentBinding.course_id == seeded_ids["course_id"],
                    CoursePathContentBinding.path_type == "course_current",
                    CoursePathContentBinding.status == "active",
                )
            )
            assert original is not None and course is not None and first is not None
            first.status = "retired"
            replacement = ContentVersion(
                label="test-v2-during-record-course-qa",
                workbook_sha256="3" * 64,
                assets_sha256="4" * 64,
                source_workbook="/fixture/course-content-v2.xlsx",
                source_assets="/fixture/course-assets-v2",
                status="published",
                validation_status="ready",
                validation_report={},
                teacher_approved=True,
            )
            session.add(replacement)
            session.flush()
            course.current_content_version_id = replacement.id
            session.add(
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=replacement.id,
                    status="active",
                )
            )
            session.flush()
            second = session.scalar(
                select(CoursePathContentBinding).where(
                    CoursePathContentBinding.course_id == course.id,
                    CoursePathContentBinding.path_type == "course_current",
                    CoursePathContentBinding.status == "active",
                )
            )
            assert second is not None
            second.status = "retired"
            course.current_content_version_id = original.id
            session.add(
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=original.id,
                    status="active",
                )
            )

    gateway.on_generate = replace_current_generation
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.processing_status == "retryable_failed"
        assert interaction.error_code == "content_generation_changed"
        assert interaction.structured_output is None
        assert not list(
            session.scalars(
                select(AiInteraction.id).where(
                    AiInteraction.id == interaction.id,
                    AiInteraction.processing_status == "completed",
                )
            )
        )
    replay = _post(client, seeded_ids)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "content_generation_changed"


def test_record_course_qa_blocks_progress_questions_without_model(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_course_explanations(database, seeded_ids)
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        question="下一步该做什么?",
        request_id="record-course-qa:00000000-0000-4000-8000-000000000803",
    )

    assert response.status_code == 200
    assert response.json()["result"] == "blocked"
    assert "学习情况" in (response.json()["boundary_message"] or "")
    assert gateway.requests == []


def test_record_course_qa_rejects_client_content_version(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        extra={"content_version_id": seeded_ids["content_version_id"]},
    )

    assert response.status_code == 422
    assert gateway.requests == []


def test_record_course_qa_rejects_progress_idempotency_prefix(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        request_id="record-qa:00000000-0000-4000-8000-000000000801",
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "client_request_id_invalid"
    assert gateway.requests == []


def test_record_progress_qa_endpoint_is_unchanged(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response(_candidate("blocked", answer=None))])
    client.app.state.model_gateway = gateway

    response = client.post(
        "/api/v1/learning/record/qa",
        headers={"Idempotency-Key": "record-qa:00000000-0000-4000-8000-000000000701"},
        json={
            "course_id": seeded_ids["course_id"],
            "question": COURSE_QUESTION,
        },
    )

    assert response.status_code == 200
    assert "/api/v1/learning/record/course-qa" not in str(gateway.requests)


def test_record_course_qa_wrong_course_scope_fails_before_model(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    with database.session_factory.begin() as session:
        assignment = session.scalar(select(UserRole))
        assert assignment is not None
        assignment.scope_id = "00000000-0000-4000-8000-000000000999"

    response = _post(client, seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_scope_required"
    assert gateway.requests == []


def test_disabled_gateway_does_not_create_record_course_qa_interaction(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    client.app.state.model_gateway = DisabledModelGateway()
    before = _count_interactions(database)

    response = _post(client, seeded_ids)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "qa_service_unavailable"
    assert _count_interactions(database) == before
