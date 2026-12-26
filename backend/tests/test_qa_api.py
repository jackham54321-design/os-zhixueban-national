from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FIXTURE_PEPPER
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from test_content_review_qa_authorization import _bind_test_qa_ledger

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiCitation, AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    LearningStage,
    Question,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent
from os_agent_system.modules.qa.service import normalize_question

VALID_REQUEST_ID = "qa:00000000-0000-4000-8000-000000000501"
DEFAULT_QUESTION = "为什么操作系统需要进程控制块?"


class ScriptedGateway:
    """Offline provider double used to prove the HTTP contract without network I/O."""

    def __init__(self, responses: list[ModelResponse | Exception]) -> None:
        self.responses = list(responses)
        self.requests: list[ModelRequest] = []
        self.on_generate: Callable[[], None] | None = None

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if request.on_dispatch is not None:
            request.on_dispatch()
        if self.on_generate is not None:
            self.on_generate()
        outcome = self.responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@dataclass
class PoolTracker:
    active: int = 0
    peak: int = 0

    def checkout(self, *args: object) -> None:
        del args
        self.active += 1
        self.peak = max(self.peak, self.active)

    def checkin(self, *args: object) -> None:
        del args
        self.active -= 1


def _track_pool(database: Database) -> PoolTracker:
    tracker = PoolTracker()
    event.listen(database.engine, "checkout", tracker.checkout)
    event.listen(database.engine, "checkin", tracker.checkin)
    return tracker


def _candidate(
    result: str = "answered",
    *,
    answer: str | None = "操作系统用进程控制块保存管理进程所需的信息。",
) -> str:
    payload: dict[str, object] = {
        "schema_version": "qa-answer-v1",
        "result": result,
        "answer": None,
        "boundary_message": None,
        "clarification_prompt": None,
        "redirect_evidence_id": None,
        "citation_ids": [],
    }
    if result == "answered":
        payload["answer"] = answer
        payload["citation_ids"] = ["E01"]
    elif result == "partial":
        payload["answer"] = "进程控制块保存进程管理信息。"
        payload["boundary_message"] = "当前课程资料不能确认具体实现细节。"
        payload["citation_ids"] = ["E01"]
    elif result == "needs_clarification":
        payload["clarification_prompt"] = "你想问进程还是线程?"
    elif result == "redirected":
        payload["redirect_evidence_id"] = "E02"
    elif result == "blocked":
        payload["boundary_message"] = "不能提供仍在正式测试池中的答案。"
    return json.dumps(payload, ensure_ascii=False)


def _response(
    text: str | None = None,
    *,
    request_id: str = "provider-request-api-1",
) -> ModelResponse:
    return ModelResponse(
        text=text if text is not None else _candidate(),
        citations=(),
        no_hit=False,
        provider="fixture-provider",
        model_name="fixture-model",
        finish_reason="stop",
        request_id=request_id,
    )


def _post(
    client: TestClient,
    seeded_ids: dict[str, str],
    *,
    point_source_id: str = "KP-01-001",
    stage_source_id: str = "STG-01-1",
    question: str = DEFAULT_QUESTION,
    request_id: str | None = VALID_REQUEST_ID,
    previous_turns: list[dict[str, str]] | None = None,
    path_type: str | None = None,
    binding_id: str | None = None,
) -> object:
    headers = {"Idempotency-Key": request_id} if request_id is not None else {}
    return client.post(
        f"/api/v1/learning/knowledge-points/{point_source_id}/qa",
        headers=headers,
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "stage_source_id": stage_source_id,
            "question": question,
            **({"path_type": path_type} if path_type is not None else {}),
            **({"course_path_binding_id": binding_id or seeded_ids.get("exam_binding_id")}
               if path_type == "exam_408" or binding_id is not None else {}),
            **(
                {"previous_turns": previous_turns}
                if previous_turns is not None
                else {}
            ),
        },
    )


def _count_interactions(database: Database) -> int:
    with database.session_factory() as session:
        return int(session.scalar(select(func.count(AiInteraction.id))) or 0)


def test_point_qa_preview_is_read_only_before_interaction(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        user_id = session.scalar(select(Enrollment.user_id))
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert user_id is not None and version is not None and binding is not None
        binding.status = "retired"
        version.status, version.teacher_approved = "staging", False
        draft = CoursePathContentBinding(
            course_id=seeded_ids["course_id"],
            path_type="course_current",
            content_version_id=version.id,
            status="draft",
        )
        role = Role(code="content_previewer", name="preview")
        session.add_all([draft, role])
        session.flush()
        session.add(
            UserRole(
                user_id=user_id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=version.id,
            )
        )

    client.app.state.model_gateway = ScriptedGateway([_response()])
    response = _post(client, seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "teacher_review_read_only"
    assert _count_interactions(database) == 0


def _point_review_qa_binding(
    database: Database,
    seeded_ids: dict[str, str],
) -> tuple[str, str, str]:
    with database.session_factory.begin() as session:
        user_id = session.scalar(select(Enrollment.user_id))
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        active = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert user_id is not None and version is not None and active is not None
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
        authorization = ContentReviewQaAuthorization(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            course_path_binding_id=draft.id,
            content_version_id=version.id,
            intended_delta_sha256="a" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            status="active",
        )
        session.add(authorization)
        session.flush()
        return user_id, draft.id, authorization.id


@pytest.mark.parametrize("mode", ["revoked", "expired"])
def test_point_qa_review_authorization_change_fails_finish_and_replay(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, authorization_id = _point_review_qa_binding(database, seeded_ids)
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
    request_id = "qa:00000000-0000-4000-8000-000000000991"
    response = _post(client, seeded_ids, request_id=request_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.processing_status == "retryable_failed"
        assert interaction.structured_output is None
        assert interaction.output_text is None
        assert not list(session.scalars(select(AiCitation)))
    replay = _post(client, seeded_ids, request_id=request_id)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "content_generation_changed"


def test_point_qa_a1_b1_a2_finish_and_replay_fail_closed(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])

    def replace_generation_twice() -> None:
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
            bridge = ContentVersion(
                label="point-qa-b1",
                workbook_sha256="b" * 64,
                assets_sha256="c" * 64,
                source_workbook="/fixture/point-qa-b1.xlsx",
                source_assets="/fixture/point-qa-b1-assets",
                status="published",
                validation_status="ready",
                validation_report={},
                teacher_approved=True,
            )
            session.add(bridge)
            session.flush()
            course.current_content_version_id = bridge.id
            middle = CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=bridge.id,
                status="active",
            )
            session.add(middle)
            session.flush()
            middle.status = "retired"
            course.current_content_version_id = original.id
            session.add(
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=original.id,
                    status="active",
                )
            )

    gateway.on_generate = replace_generation_twice
    client.app.state.model_gateway = gateway
    request_id = "qa:00000000-0000-4000-8000-000000000992"
    response = _post(client, seeded_ids, request_id=request_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.processing_status == "retryable_failed"
        assert interaction.structured_output is None
        assert interaction.output_text is None
        assert not list(session.scalars(select(AiCitation)))
    replay = _post(client, seeded_ids, request_id=request_id)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "content_generation_changed"


def _digest(payload: str) -> str:
    return hmac.new(
        FIXTURE_PEPPER.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


@pytest.mark.parametrize(
    ("result", "point_source_id"),
    [
        ("answered", "KP-01-001"),
        ("partial", "KP-01-001"),
        ("needs_clarification", "KP-01-001"),
        ("redirected", "KP-01-002"),
        ("blocked", "KP-01-001"),
    ],
)
def test_all_five_business_results_use_http_200(
    client: TestClient,
    seeded_ids: dict[str, str],
    result: str,
    point_source_id: str,
) -> None:
    gateway = ScriptedGateway([_response(_candidate(result))])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        point_source_id=point_source_id,
    )

    assert response.status_code == 200
    assert response.json()["result"] == result
    assert response.headers["X-Request-ID"]
    assert len(gateway.requests) == 1


def test_qa_request_releases_database_connection_before_gateway_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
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


def test_qa_revalidates_content_version_after_gateway_returns(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])

    def replace_current_version() -> None:
        with database.session_factory.begin() as session:
            replacement = ContentVersion(
                label="test-v2-during-qa",
                workbook_sha256="e" * 64,
                assets_sha256="f" * 64,
                source_workbook="/fixture/content-v2-during-qa.xlsx",
                source_assets="/fixture/assets-v2-during-qa",
                status="published",
                validation_status="ready",
                validation_report={},
                teacher_approved=True,
            )
            session.add(replacement)
            session.flush()
            course = session.get(Course, seeded_ids["course_id"])
            assert course is not None
            course.current_content_version_id = replacement.id

    gateway.on_generate = replace_current_version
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


def test_missing_authentication_fails_before_model_call(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    client.headers.pop("Authorization")

    response = _post(client, seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"
    assert response.headers["X-Request-ID"]
    assert gateway.requests == []


def test_withdrawn_consent_fails_before_model_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    with database.session_factory.begin() as session:
        consent = session.scalar(select(PilotConsentEvent))
        assert consent is not None
        consent.decision = "withdrawn"

    response = _post(client, seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "pilot_consent_required"
    assert gateway.requests == []


def test_inactive_enrollment_fails_before_model_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    with database.session_factory.begin() as session:
        enrollment = session.scalar(select(Enrollment))
        assert enrollment is not None
        enrollment.status = "inactive"

    response = _post(client, seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "active_enrollment_required"
    assert gateway.requests == []


def test_wrong_role_scope_fails_before_model_call(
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


def test_point_outside_stage_returns_404_without_model_call(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids, point_source_id="KP-99-001")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "point_not_in_stage"
    assert gateway.requests == []


def test_changed_content_version_returns_409_without_model_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "superseded"

    response = _post(client, seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    assert gateway.requests == []


def test_still_published_but_noncurrent_content_version_is_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    with database.session_factory.begin() as session:
        replacement = ContentVersion(
            label="test-v2-current",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/content-v2.xlsx",
            source_assets="/fixture/assets-v2",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(replacement)
        session.flush()
        course = session.get(Course, seeded_ids["course_id"])
        assert course is not None
        course.current_content_version_id = replacement.id

    response = _post(client, seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    assert gateway.requests == []


def test_exam_408_qa_uses_active_path_binding_and_preserves_redirect_path(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response(_candidate("redirected"))])
    client.app.state.model_gateway = gateway
    exam_stage_source_id = "WD408-STG-01-01"
    client.app.state.settings.exam_408_stage_source_ids = [exam_stage_source_id]
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.validation_report = {
            **(version.validation_report or {}),
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "process_threads_pilot",
                "rights_status": "owned",
            },
        }
        stage = session.scalar(
            select(LearningStage).where(LearningStage.source_id == "STG-01-1")
        )
        assert stage is not None
        stage.source_id = exam_stage_source_id
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-0001")
        )
        assert question is not None
        question.audience = "408考研"
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="exam_408",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )
        session.flush()
        seeded_ids["exam_binding_id"] = session.scalar(select(CoursePathContentBinding.id).where(
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        ))

    response = _post(
        client,
        seeded_ids,
        point_source_id="KP-01-002",
        stage_source_id=exam_stage_source_id,
        path_type="exam_408",
    )

    assert response.status_code == 200
    assert response.json()["result"] == "redirected"
    assert "pathType=exam_408" in response.json()["redirect_target"]["url"]
    assert len(gateway.requests) == 1


def _exam_qa_generation(database: Database, seeded_ids: dict[str, str]) -> str:
    from test_exam_408_api import _activate_exam_408_binding

    _activate_exam_408_binding(database, seeded_ids)
    with database.session_factory.begin() as session:
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        assert question is not None
        question.audience = "408考研"
        binding_id = session.scalar(select(CoursePathContentBinding.id).where(
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        ))
        assert binding_id is not None
        seeded_ids["exam_binding_id"] = binding_id
        return binding_id


def _restore_exam_generation(database: Database, seeded_ids: dict[str, str]) -> str:
    with database.session_factory.begin() as session:
        old = session.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"],
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        ))
        assert old is not None
        old.status = "retired"
        session.flush()
        new = CoursePathContentBinding(
            course_id=old.course_id, path_type="exam_408",
            content_version_id=old.content_version_id, status="active",
        )
        session.add(new)
        session.flush()
        return new.id


@pytest.mark.parametrize("provider_fails", [False, True])
def test_exam_qa_same_version_restore_rejects_inflight_result(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
    provider_fails: bool,
) -> None:
    a1 = _exam_qa_generation(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]
    gateway = ScriptedGateway([
        ModelGatewayError("provider_unreachable") if provider_fails else _response()
    ])
    gateway.on_generate = lambda: _restore_exam_generation(database, seeded_ids)
    client.app.state.model_gateway = gateway
    response = _post(client, seeded_ids, path_type="exam_408")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.course_path_binding_id == a1
        assert interaction.processing_status == "retryable_failed"
        assert interaction.output_text is None
        assert interaction.structured_output is None
        assert session.scalar(select(func.count(AiCitation.id))) == 0


def test_exam_qa_restore_rejects_old_replay_and_context(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    a1 = _exam_qa_generation(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    assert _post(client, seeded_ids, path_type="exam_408").status_code == 200
    a2 = _restore_exam_generation(database, seeded_ids)
    assert a2 != a1
    stale_page = _post(
        client, seeded_ids, path_type="exam_408",
        request_id="qa:00000000-0000-4000-8000-000000000599",
    )
    assert stale_page.status_code == 409
    assert stale_page.json()["detail"]["code"] == "content_generation_changed"
    replay = _post(client, seeded_ids, path_type="exam_408")
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "content_generation_changed"
    followup = _post(
        client, seeded_ids, path_type="exam_408",
        binding_id=a2,
        request_id="qa:00000000-0000-4000-8000-000000000597",
        previous_turns=[{"client_request_id": VALID_REQUEST_ID, "question": DEFAULT_QUESTION}],
    )
    assert followup.status_code == 422
    assert followup.json()["detail"]["code"] == "qa_context_invalid"
    assert len(gateway.requests) == 1
    assert _count_interactions(database) == 1


@pytest.mark.parametrize("question", [" \r\n\t ", "问" * 1001])
def test_invalid_question_returns_stable_422(
    client: TestClient,
    seeded_ids: dict[str, str],
    question: str,
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids, question=question)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "qa_question_invalid"
    assert gateway.requests == []


@pytest.mark.parametrize(
    "request_id",
    [
        None,
        "not-a-qa-request",
        "qa:not-a-uuid",
        "qa:00000000-0000-0000-8000-000000000000",
    ],
)
def test_missing_or_invalid_idempotency_key_returns_stable_422(
    client: TestClient,
    seeded_ids: dict[str, str],
    request_id: str | None,
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids, request_id=request_id)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "client_request_id_invalid"
    assert gateway.requests == []


def test_same_request_while_processing_returns_409_and_retry_after(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    normalized = normalize_question(DEFAULT_QUESTION)
    fingerprint = _digest(
        "\0".join(
            (
                "qa-request-v1",
                seeded_ids["course_id"],
                seeded_ids["content_version_id"],
                "STG-01-1",
                "KP-01-001",
                normalized,
            )
        )
    )
    with database.session_factory.begin() as session:
        user_id = session.scalar(select(User.id))
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert user_id is not None
        assert binding_id is not None
        session.add(
            AiInteraction(
                user_id=user_id,
                    session_id=None,
                    content_version_id=seeded_ids["content_version_id"],
                    course_id=seeded_ids["course_id"],
                    course_path_binding_id=binding_id,
                    path_type="beginner",
                    purpose="knowledge_point_qa",
                provider="pending",
                model_name="pending",
                prompt_version="qa-answer-v1",
                input_hash=_digest("qa-question-v1\0" + normalized),
                output_text=None,
                structured_output=None,
                client_request_id=VALID_REQUEST_ID,
                request_fingerprint=fingerprint,
                knowledge_point_source_id="KP-01-001",
                processing_status="processing",
                result_type=None,
                attempt_count=1,
                processing_started_at=datetime.now(UTC),
                provider_request_ids=[],
                no_hit=False,
                review_status="not_required",
                error_code=None,
            )
        )
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "qa_request_in_progress"
    assert response.headers["Retry-After"] == "2"
    assert gateway.requests == []


def test_same_idempotency_key_with_different_question_conflicts_without_overwrite(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    first = _post(client, seeded_ids)
    conflicting = _post(client, seeded_ids, question="线程与进程有什么区别?")

    assert first.status_code == 200
    assert conflicting.status_code == 409
    assert conflicting.json()["detail"]["code"] == "client_request_id_conflict"
    assert len(gateway.requests) == 1
    assert _count_interactions(database) == 1


def test_invalid_short_conversation_returns_stable_422_without_model_call(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        previous_turns=[
            {
                "client_request_id": "qa:00000000-0000-4000-8000-000000000599",
                "question": "不存在的上一轮",
            }
        ],
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "qa_context_invalid"
    assert gateway.requests == []


def test_point_qa_a2_rejects_a1_previous_turn_without_provider_or_output(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway
    previous_request_id = "qa:00000000-0000-4000-8000-000000000598"
    first = _post(client, seeded_ids, request_id=previous_request_id)
    assert first.status_code == 200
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
        a1.status = "retired"
        bridge = ContentVersion(
            label="point-context-b1",
            workbook_sha256="1" * 64,
            assets_sha256="2" * 64,
            source_workbook="/fixture/point-context-b1.xlsx",
            source_assets="/fixture/point-context-b1-assets",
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

    response = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000597",
        previous_turns=[
            {"client_request_id": previous_request_id, "question": DEFAULT_QUESTION}
        ],
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "qa_context_invalid"
    assert len(gateway.requests) == 1
    with database.session_factory() as session:
        assert session.scalar(select(func.count(AiInteraction.id))) == 1


def test_qa_rate_limit_has_its_own_stable_429_contract(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    client.app.state.settings.api_rate_limit_per_minute = 1
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    first = _post(client, seeded_ids)
    limited = _post(
        client,
        seeded_ids,
        request_id="qa:00000000-0000-4000-8000-000000000502",
    )

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "qa_rate_limited"
    assert limited.headers["Retry-After"] == "60"
    assert limited.headers["X-Request-ID"]
    assert len(gateway.requests) == 1
    assert _count_interactions(database) == 1


def test_two_invalid_candidates_return_sanitized_502(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    first_raw = "provider candidate one is not json"
    second_raw = "provider candidate two is not json"
    gateway = ScriptedGateway([_response(first_raw), _response(second_raw)])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids)

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "qa_model_response_invalid"
    assert response.headers["X-Request-ID"]
    assert first_raw not in response.text
    assert second_raw not in response.text
    assert len(gateway.requests) == 2


@pytest.mark.parametrize(
    ("provider_code", "expected_status"),
    [("provider_unreachable", 503), ("provider_timeout", 504)],
)
def test_provider_failures_use_stable_public_error_contract(
    client: TestClient,
    seeded_ids: dict[str, str],
    provider_code: str,
    expected_status: int,
) -> None:
    gateway = ScriptedGateway([ModelGatewayError(provider_code)])
    client.app.state.model_gateway = gateway

    response = _post(client, seeded_ids)

    assert response.status_code == expected_status
    assert response.json()["detail"]["code"] == "qa_service_unavailable"
    assert response.headers["X-Request-ID"]
    assert provider_code not in response.text
    assert DEFAULT_QUESTION not in response.text


def test_disabled_gateway_fails_before_creating_interaction(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    response = _post(client, seeded_ids)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "qa_service_unavailable"
    assert _count_interactions(database) == 0


def test_failure_never_echoes_question_provider_body_path_or_credential_word(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    unsafe_candidate = _candidate(
        answer="credential data is stored at /Users/student/private/answer.txt"
    )
    gateway = ScriptedGateway([_response(unsafe_candidate)])
    client.app.state.model_gateway = gateway
    private_question = "我的私密问题不能出现在错误响应里"

    response = _post(client, seeded_ids, question=private_question)

    assert response.status_code == 502
    body = response.text.lower()
    assert private_question not in response.text
    assert "/users/" not in body
    assert "credential" not in body
    assert unsafe_candidate not in response.text
