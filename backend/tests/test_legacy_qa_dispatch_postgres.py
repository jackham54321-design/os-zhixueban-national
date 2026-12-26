"""Race checks for old QA, using a socket-only synthetic PostgreSQL fixture."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_course_agent_postgres import native as native
from test_exam_training_postgres_integration import pg as pg
from test_qa_api import _response
from test_school_final_production_postgres import school as school
from test_stage_assembly_idempotency_postgres import scope as scope

from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning.models import LearningEvent, LearningSession, StageAttempt
from os_agent_system.modules.qa.schemas import QaCommand, QaPreviousTurn
from os_agent_system.modules.qa.service import QaService, QaServiceError


class SyntheticGateway:
    def generate(self, request: ModelRequest) -> ModelResponse:
        assert request.before_dispatch is not None and request.on_dispatch is not None
        request.before_dispatch()
        request.on_dispatch()
        return _response()


class PausedGateway:
    def __init__(self, *, before_gate: bool) -> None:
        self.before_gate = before_gate
        self.ready = Event()
        self.continue_send = Event()
        self.sent = Event()
        self.continue_response = Event()

    def generate(self, request: ModelRequest) -> ModelResponse:
        assert request.before_dispatch is not None and request.on_dispatch is not None
        if self.before_gate:
            self.ready.set()
            assert self.continue_send.wait(10)
        request.before_dispatch()
        if not self.before_gate:
            self.ready.set()
            assert self.continue_send.wait(10)
        request.on_dispatch()
        self.sent.set()
        assert self.continue_response.wait(10)
        return _response()


@pytest.fixture
def legacy(native):
    agent, actor, page, _gateway, actors = native
    with actors["pg"]["admin"].session_factory.begin() as session:
        stage = session.scalar(select(LearningStage).where(
            LearningStage.content_version_id == page.content_version_id,
            LearningStage.source_id == "STG-01-1",
        ))
        assert stage is not None
        point = KnowledgePoint(
            content_version_id=page.content_version_id,
            source_id="KP-LEGACY-SYNTHETIC",
            chapter_order=1,
            chapter="进程管理",
            learning_unit="测试",
            node_type="knowledge_point",
            name="进程控制块",
            review_status="approved",
        )
        session.add(point)
        session.flush()
        session.add(LearningStageKnowledgePoint(
            content_version_id=page.content_version_id,
            stage_id=stage.id, knowledge_point_id=point.id, position=1,
        ))
    service = QaService(
        session_factory=actors["pg"]["runtime"].session_factory,
        gateway=SyntheticGateway(),
        settings=agent.settings,
    )

    def command(request_id: str, previous: tuple[QaPreviousTurn, ...] = ()) -> QaCommand:
        return QaCommand(
            user_id=actor.user_id,
            access_token_id=actor.access_token_id,
            client_request_id=request_id,
            course_id=page.course_id,
            content_version_id=page.content_version_id,
            stage_source_id="STG-01-1",
            point_source_id="KP-LEGACY-SYNTHETIC",
            question="为什么操作系统需要进程控制块?",
            path_type="beginner",
            course_path_binding_id=actors["binding_id"],
            previous_turns=previous,
        )

    first_id = "qa:" + str(uuid4())
    service.answer(command(first_id))
    with actors["pg"]["runtime"].session_factory() as session:
        from os_agent_system.modules.ai.models import AiInteraction

        source = session.scalar(select(AiInteraction).where(
            AiInteraction.user_id == actor.user_id, AiInteraction.client_request_id == first_id
        ))
        assert source is not None
        source_id = source.id
    followup = command(
        "qa:" + str(uuid4()), (QaPreviousTurn(first_id, "为什么操作系统需要进程控制块?"),)
    )
    return service, actor, page, actors, source_id, followup


@pytest.mark.parametrize("mutation", ["forget", "withdraw"])
@pytest.mark.parametrize("before_gate", [True, False])
@pytest.mark.parametrize("eligibility", ["allowed", "not_allowed", "global_disabled"])
def test_legacy_send_orders_with_forget_and_withdrawal(
    legacy, school, mutation, before_gate, eligibility,
):
    service, actor, page, _actors, source_id, followup = legacy
    if eligibility == "not_allowed":
        service._settings.global_qa_allowed_user_ids = []
    elif eligibility == "global_disabled":
        service._settings.global_qa_enabled = False
    gateway = PausedGateway(before_gate=before_gate)
    service._gateway = gateway
    client = school["client"]
    client.app.state.settings = service._settings

    def mutate():
        if mutation == "withdraw":
            response = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
            assert response.status_code == 201
        else:
            service.forget_memory(
                user_id=actor.user_id,
                access_token_id=actor.access_token_id,
                course_id=page.course_id,
                content_version_id=page.content_version_id,
                path_type="beginner",
                interaction_id=source_id,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(service.answer, followup)
        try:
            assert gateway.ready.wait(5)
            changed = pool.submit(mutate)
            if before_gate:
                changed.result(timeout=5)
                gateway.continue_send.set()
                with pytest.raises(QaServiceError):
                    pending.result(timeout=10)
                assert not gateway.sent.is_set()
            else:
                with pytest.raises(TimeoutError):
                    changed.result(timeout=0.2)
                gateway.continue_send.set()
                assert gateway.sent.wait(5)
                changed.result(timeout=5)
                assert not pending.done()
                gateway.continue_response.set()
                with pytest.raises(QaServiceError):
                    pending.result(timeout=10)
        finally:
            gateway.continue_send.set()
            gateway.continue_response.set()


def test_school_isolation_cannot_be_bypassed_by_unpinned_final_receipt(scope):
    client, actor, page = scope["client"], scope["actor"], scope["page"]
    with scope["actors"]["pg"]["admin"].session_factory.begin() as session:
        learning = LearningSession(
            user_id=actor.user_id,
            course_id=page.course_id,
            content_version_id=page.content_version_id,
            course_path_binding_id=page.course_path_binding_id,
            stage_source_id=None,
        )
        session.add(learning)
        session.flush()
        attempt = StageAttempt(
            session_id=learning.id,
            user_id=actor.user_id,
            course_id=page.course_id,
            content_version_id=page.content_version_id,
            course_path_binding_id=page.course_path_binding_id,
            path_type="final_review",
            stage_source_id="FINAL-REVIEW",
            blueprint_source_id="FINAL-REVIEW",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-RECOVERY-ID"],
        )
        session.add(attempt)
        session.flush()
        session.add(LearningEvent(
            user_id=actor.user_id,
            session_id=learning.id,
            event_type="stage_assembly_request",
            client_event_id="stage-assembly:" + str(uuid4()),
            payload={"stage_attempt_id": attempt.id},
        ))
        session_id, attempt_id = learning.id, attempt.id
    client.app.state.settings.school_final_course_id = page.course_id
    result = client.post(f"/api/v1/learning/sessions/{session_id}/attempts", json={
        "client_event_id": "final-isolation:" + str(uuid4()),
        "stage_attempt_id": attempt_id,
        "question_source_id": "Q-RECOVERY-ID",
        "response": "A",
    })
    assert result.status_code == 409
    assert result.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    evaluate = client.post("/api/v1/stages/evaluate", json={
        "session_id": session_id, "stage_attempt_id": attempt_id,
    })
    assert evaluate.status_code == 409
    assert evaluate.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    with scope["actors"]["pg"]["admin"].session_factory.begin() as session:
        beginner = StageAttempt(
            session_id=session_id,
            user_id=actor.user_id,
            course_id=page.course_id,
            content_version_id=page.content_version_id,
            course_path_binding_id=page.course_path_binding_id,
            path_type="beginner",
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=2,
            question_source_ids=["Q-RECOVERY-ID"],
        )
        session.add(beginner)
        session.flush()
        beginner_id = beginner.id
    allowed = client.post(f"/api/v1/learning/sessions/{session_id}/attempts", json={
        "client_event_id": "beginner-isolation:" + str(uuid4()),
        "stage_attempt_id": beginner_id,
        "question_source_id": "Q-RECOVERY-ID",
        "response": "A",
    })
    assert allowed.status_code == 201


def test_legacy_repair_rechecks_forgotten_source_before_second_send(legacy):
    service, actor, page, _actors, source_id, followup = legacy
    ready, continue_send = Event(), Event()
    dispatched: list[int] = []

    class RepairGateway:
        calls = 0

        def generate(self, request: ModelRequest) -> ModelResponse:
            self.calls += 1
            assert request.before_dispatch is not None and request.on_dispatch is not None
            if self.calls == 2:
                ready.set()
                assert continue_send.wait(10)
            request.before_dispatch()
            request.on_dispatch()
            dispatched.append(self.calls)
            return _response("not-json") if self.calls == 1 else _response()

    service._gateway = RepairGateway()
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(service.answer, followup)
        try:
            assert ready.wait(5)
            service.forget_memory(
                user_id=actor.user_id,
                access_token_id=actor.access_token_id,
                course_id=page.course_id,
                content_version_id=page.content_version_id,
                path_type="beginner",
                interaction_id=source_id,
            )
        finally:
            continue_send.set()
        with pytest.raises(QaServiceError):
            pending.result(timeout=10)
    assert dispatched == [1]


@pytest.mark.parametrize("before_gate", [True, False])
def test_legacy_send_orders_with_assembling_a_formal_test(legacy, scope, before_gate):
    service, _actor, _page, _actors, _source_id, followup = legacy
    gateway = PausedGateway(before_gate=before_gate)
    service._gateway = gateway
    client = scope["client"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(service.answer, followup)
        try:
            assert gateway.ready.wait(5)
            assembly = pool.submit(client.post, "/api/v1/stages/assemble", json=scope["request"])
            if before_gate:
                assert assembly.result(timeout=5).status_code == 200
                gateway.continue_send.set()
                with pytest.raises(QaServiceError) as error:
                    pending.result(timeout=10)
                assert error.value.code == "qa_assessment_in_progress"
                assert not gateway.sent.is_set()
            else:
                with pytest.raises(TimeoutError):
                    assembly.result(timeout=0.2)
                gateway.continue_send.set()
                assert gateway.sent.wait(5)
                assert assembly.result(timeout=5).status_code == 200
                assert not pending.done()
                gateway.continue_response.set()
                with pytest.raises(QaServiceError) as error:
                    pending.result(timeout=10)
                assert error.value.code == "qa_assessment_in_progress"
        finally:
            gateway.continue_send.set()
            gateway.continue_response.set()
