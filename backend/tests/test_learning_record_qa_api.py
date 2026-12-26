from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_content_review_qa_authorization import _bind_test_qa_ledger
from test_learning_record_api import _fixture_user_id, _seed_stage_attempts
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
    Question,
    Role,
    UserRole,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    ReviewSchedule,
    StageAttempt,
    WrongBookEntry,
)

VALID_REQUEST_ID = "record-qa:00000000-0000-4000-8000-000000000701"
UNIQUE_EXPLANATION = "PCB-ARCHIVE-UNIQUE-MARKER-9f3a"
UNIQUE_STEM = "LEAK-STEM-UNIQUE-MARKER-4c21"
UNIQUE_REASON = "LEAK-REASON-UNIQUE-MARKER-8d07"
PROGRESS_QUESTION = "下一步该做什么?"


def _post(
    client: TestClient,
    seeded_ids: dict[str, str],
    *,
    question: str = PROGRESS_QUESTION,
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
    return client.post("/api/v1/learning/record/qa", headers=headers, json=body)


def _count_interactions(database: Database) -> int:
    with database.session_factory() as session:
        return int(session.scalar(select(func.count(AiInteraction.id))) or 0)


def _draft_review_binding(database: Database, seeded_ids: dict[str, str]) -> tuple[str, str]:
    with database.session_factory.begin() as session:
        user_id = _fixture_user_id(database, seeded_ids["course_id"])
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        active = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert version is not None and active is not None
        active.status = "retired"
        version.status, version.teacher_approved = "staging", False
        draft = CoursePathContentBinding(
            course_id=active.course_id,
            path_type="course_current",
            content_version_id=version.id,
            status="draft",
        )
        session.add(draft)
        session.flush()
        return user_id, draft.id


@pytest.mark.parametrize("approved", [False, True])
def test_record_qa_preview_is_read_only_before_interaction(
    client: TestClient, database: Database, seeded_ids: dict[str, str], approved: bool,
) -> None:
    user_id, _ = _draft_review_binding(database, seeded_ids)
    with database.session_factory.begin() as session:
        if approved:
            version = session.get(ContentVersion, seeded_ids["content_version_id"])
            version.status = "approved"
            version.teacher_approved = True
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
    overview = client.get(
        "/api/v1/learning/overview", params={"course_id": seeded_ids["course_id"]},
    )
    assert overview.status_code == 200
    course = next(row for row in overview.json() if row["course_id"] == seeded_ids["course_id"])
    assert course["learning_access_mode"] == "teacher_review_online"
    response = _post(client, seeded_ids)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "teacher_review_read_only"
    assert _count_interactions(database) == 0


@pytest.mark.parametrize("mode", ["revoked", "expired"])
def test_record_qa_review_authorization_change_fails_finish_and_replay(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, binding_id = _draft_review_binding(database, seeded_ids)
    with database.session_factory.begin() as session:
        authorization = ContentReviewQaAuthorization(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            content_version_id=seeded_ids["content_version_id"],
            intended_delta_sha256="a" * 64,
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
    replay = _post(client, seeded_ids)
    assert (
        replay.status_code == 409
        and replay.json()["detail"]["code"] == "content_generation_changed"
    )


def _seed_wrong_book_and_markers(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.beginner_explanation = UNIQUE_EXPLANATION
        point.name = "进程状态"
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        assert question is not None
        question.prompt = UNIQUE_STEM
        learning_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id="STG-01-1",
        )
        session.add(learning_session)
        session.flush()
        stage_attempt = StageAttempt(
            session_id=learning_session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-0001"],
            score=None,
            core_score=None,
            passed=None,
        )
        session.add(stage_attempt)
        session.flush()
        attempt = QuestionAttempt(
            session_id=learning_session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            stage_attempt_id=stage_attempt.id,
            stage_source_id="STG-01-1",
            question_source_id="Q-0001",
            knowledge_point_source_ids=["KP-01-001"],
            response="B",
            correct=False,
            score=0.0,
            scoring_method="fixture",
            scoring_version="fixture-v1",
            scoring_evidence={},
            client_event_id="record-qa:wrong-1",
            result_snapshot={},
        )
        session.add(attempt)
        session.flush()
        session.add(
            WrongBookEntry(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                course_path_binding_id=binding_id,
                question_source_id="Q-0001",
                knowledge_point_source_ids=["KP-01-001"],
                last_attempt_id=attempt.id,
                last_error_reason=UNIQUE_REASON,
                status="open",
            )
        )
        session.add(
            ReviewSchedule(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                course_path_binding_id=binding_id,
                knowledge_point_source_id="KP-01-001",
                due_at=datetime.now(UTC) - timedelta(hours=1),
                interval_days=1,
                status="scheduled",
                algorithm_version="review-ladder-v1",
            )
        )


def test_record_progress_question_answers_from_learning_ledger(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    normal_privacy_consent: None,
) -> None:
    _seed_wrong_book_and_markers(database, seeded_ids)
    gateway = ScriptedGateway(
        [
            _response(
                _candidate(
                    "answered",
                    answer="下一步先继续未完成的第 1 阶段。",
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
    assert body["answer"] == "下一步先继续未完成的第 1 阶段。"
    assert body["citations"]
    assert body["content_version_id"] == seeded_ids["content_version_id"]
    assert replay.status_code == 200
    assert replay.json() == body
    assert len(gateway.requests) == 1
    prompt = gateway.requests[0].input_text
    assert gateway.requests[0].purpose == "course_qa"
    assert "继续第 1 阶段" in prompt
    assert "1 道未解决错题" in prompt
    assert "复习进程状态" in prompt
    assert UNIQUE_EXPLANATION not in prompt
    assert UNIQUE_STEM not in prompt
    assert UNIQUE_REASON not in prompt
    assert "beginner_explanation" not in prompt
    with database.session_factory() as session:
        rows = list(session.scalars(select(AiInteraction)))
    assert len(rows) == 1
    assert rows[0].purpose == "learning_record_qa"
    assert rows[0].knowledge_point_source_id is None
    assert rows[0].client_request_id == VALID_REQUEST_ID


def test_record_qa_releases_database_before_gateway(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_stage_attempts(database, seeded_ids, (None,))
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


def test_record_qa_a2_prompt_excludes_a1_attempts_after_generation_round_trip(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_stage_attempts(database, seeded_ids, (False,))
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        original = session.get(ContentVersion, seeded_ids["content_version_id"])
        a1 = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None and original is not None and a1 is not None
        legacy_session = LearningSession(
            user_id=user_id,
            course_id=course.id,
            content_version_id=original.id,
            course_path_binding_id=a1.id,
            stage_source_id="STG-01-1",
        )
        session.add(legacy_session)
        session.flush()
        legacy_stage = StageAttempt(
            session_id=legacy_session.id,
            user_id=user_id,
            course_id=course.id,
            content_version_id=original.id,
            course_path_binding_id=a1.id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=2,
            random_seed=99,
            question_source_ids=["Q-0001"],
            score=1.0,
            core_score=1.0,
            passed=True,
        )
        session.add(legacy_stage)
        session.flush()
        legacy_attempt = QuestionAttempt(
            session_id=legacy_session.id,
            user_id=user_id,
            course_id=course.id,
            content_version_id=original.id,
            stage_attempt_id=legacy_stage.id,
            stage_source_id=legacy_stage.stage_source_id,
            question_source_id="Q-0001",
            knowledge_point_source_ids=["KP-01-001"],
            response="B",
            correct=False,
            score=0.0,
            scoring_method="fixture",
            scoring_version="fixture-v1",
            scoring_evidence={},
            client_event_id="record-qa:a1-derived",
            result_snapshot={},
        )
        session.add(legacy_attempt)
        session.flush()
        session.add(
            MasteryState(
                user_id=user_id,
                course_id=course.id,
                content_version_id=original.id,
                course_path_binding_id=a1.id,
                knowledge_point_source_id="KP-01-001",
                mastery=0.1,
                evidence_count=1,
            )
        )
        session.add(
            WrongBookEntry(
                user_id=user_id,
                course_id=course.id,
                content_version_id=original.id,
                course_path_binding_id=a1.id,
                question_source_id="Q-0001",
                knowledge_point_source_ids=["KP-01-001"],
                last_attempt_id=legacy_attempt.id,
                last_error_reason="A1-DERIVED-MARKER",
                status="open",
            )
        )
        session.add(
            ReviewSchedule(
                user_id=user_id,
                course_id=course.id,
                content_version_id=original.id,
                course_path_binding_id=a1.id,
                knowledge_point_source_id="KP-01-001",
                due_at=datetime.now(UTC) - timedelta(hours=1),
                interval_days=1,
                status="scheduled",
                algorithm_version="review-ladder-v1",
            )
        )
        a1.status = "retired"
        bridge = ContentVersion(
            label="record-qa-b1",
            workbook_sha256="1" * 64,
            assets_sha256="2" * 64,
            source_workbook="/fixture/record-qa-b1.xlsx",
            source_assets="/fixture/record-qa-b1-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(bridge)
        session.flush()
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
        course.current_content_version_id = original.id
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=original.id,
                status="active",
            )
        )
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        request_id="record-qa:00000000-0000-4000-8000-000000000799",
    )

    assert response.status_code == 200
    assert len(gateway.requests) == 1
    prompt = gateway.requests[0].input_text
    assert "你还没有开始这个阶段" in prompt
    assert "继续第 1 阶段" not in prompt
    assert "0.4" not in prompt
    assert "1.0" not in prompt
    assert "0.1" not in prompt
    assert "A1-DERIVED-MARKER" not in prompt


def test_record_qa_revalidates_content_version_after_gateway_returns(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_stage_attempts(database, seeded_ids, (None,))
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
                label="test-b1-during-record-qa",
                workbook_sha256="1" * 64,
                assets_sha256="2" * 64,
                source_workbook="/fixture/record-content-v2.xlsx",
                source_assets="/fixture/record-assets-v2",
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


def test_record_qa_rejects_knowledge_point_idempotency_prefix(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000701",
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "client_request_id_invalid"
    assert gateway.requests == []


def test_record_qa_rejects_client_supplied_content_version(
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


def test_record_qa_wrong_course_scope_fails_before_model(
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


def test_disabled_gateway_does_not_create_record_qa_interaction(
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


def test_knowledge_point_qa_endpoint_is_unchanged(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = client.post(
        "/api/v1/learning/knowledge-points/KP-01-001/qa",
        headers={"Idempotency-Key": "qa:00000000-0000-4000-8000-000000000501"},
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "stage_source_id": "STG-01-1",
            "question": "为什么需要进程控制块?",
        },
    )

    assert response.status_code == 200
    assert response.json()["result"] == "answered"
