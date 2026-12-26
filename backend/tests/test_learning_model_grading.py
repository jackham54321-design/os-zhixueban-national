from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_qa_api import _track_pool

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    Question,
    QuestionGovernance,
    Rubric,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryInheritanceRecheckAssignment,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    MasteryState,
    QuestionAttempt,
    WrongBookEntry,
)


def _assign_current_student_recheck(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(AccessToken.user_id).where(AccessToken.label == "pytest")
        )
        assert student_id is not None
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
        review = MasteryInheritanceReview(
            review_key="rubric-grading-recheck",
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=seeded_ids["content_version_id"],
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-01-001",
            reason_code="test_rubric_recheck",
            rule_version="test-v1",
            status="acknowledged",
        )
        session.add(review)
        session.flush()
        disposition = MasteryInheritanceReviewDisposition(
            review_id=review.id,
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            client_event_id="rubric-grading-recheck-plan",
            action="student_recheck",
        )
        session.add(disposition)
        session.flush()
        assignment_run = MasteryInheritanceRecheckAssignmentRun(
            review_disposition_id=disposition.id,
            course_id=seeded_ids["course_id"],
            course_path_binding_id=binding_id,
            target_content_version_id=seeded_ids["content_version_id"],
            target_knowledge_point_source_id="KP-01-001",
            stage_source_id="STG-01-1",
            client_event_id="rubric-grading-recheck-run",
            due_at=datetime.now(UTC) + timedelta(days=7),
            status="assigned",
            eligible_learner_count=1,
            assigned_learner_count=1,
        )
        session.add(assignment_run)
        session.flush()
        session.add(
            MasteryInheritanceRecheckAssignment(
                assignment_run_id=assignment_run.id,
                user_id=student_id,
                course_id=seeded_ids["course_id"],
                course_path_binding_id=binding_id,
                target_content_version_id=seeded_ids["content_version_id"],
                target_knowledge_point_source_id="KP-01-001",
                stage_source_id="STG-01-1",
                status="assigned",
            )
        )


@dataclass
class FakeModelGateway:
    response_text: str
    requests: list[ModelRequest] = field(default_factory=list)
    on_generate: Callable[[], None] | None = None

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self.on_generate is not None:
            self.on_generate()
        return ModelResponse(
            text=self.response_text,
            citations=(),
            no_hit=False,
            provider="qwen",
            model_name="qwen3.8-flash",
            thinking_enabled=True,
            usage={"total_tokens": 42},
            finish_reason="stop",
            request_id="chatcmpl-grading-test",
        )


def _prepare_rubric_question(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-0001")
        )
        governance = session.scalar(
            select(QuestionGovernance).where(
                QuestionGovernance.question_id == question.id
            )
        )
        assert question is not None and governance is not None
        question.question_type = "简答题"
        question.prompt = "说明进程与程序的主要区别。"
        question.standard_answer = "进程是程序的一次动态执行过程，具有独立状态。"
        governance.auto_score_eligibility = "rubric_assisted"
        session.add(
            Rubric(
                content_version_id=seeded_ids["content_version_id"],
                source_id="RUB-Q-0001",
                question_id=question.id,
                total_points=10,
                scoring_points={"dynamic_execution": 6, "state": 4},
                key_terms=["动态执行", "状态"],
                unacceptable_errors=["把进程等同于静态程序"],
                auto_scoring_advice="按得分点给出 0 到 1 的归一化分数。",
                review_status="approved",
            )
        )
        other = session.scalar(
            select(Question).where(Question.source_id == "Q-0002")
        )
        assert other is not None
        other_governance = session.scalar(
            select(QuestionGovernance).where(
                QuestionGovernance.question_id == other.id
            )
        )
        assert other_governance is not None
        other_governance.default_pool_eligible = False


def _attempt_rubric_assembly(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> tuple[str, int, dict[str, object]]:
    created = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    return session_id, assembled.status_code, assembled.json()




def test_rubric_assisted_attempt_is_auto_accepted_and_applies_mastery(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    gateway = FakeModelGateway(
        '{"score":0.8,"review_required":false,"feedback_codes":["mostly_correct"]}'
    )
    client.app.state.model_gateway = gateway
    session_id, status_code, payload = _attempt_rubric_assembly(client, seeded_ids)

    assert status_code == 200
    assert payload["question_source_ids"] == ["Q-0001"]
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-auto-accept-1",
            "stage_attempt_id": payload["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert attempted.status_code == 201
    body = attempted.json()
    assert body["review_status"] == "auto_accepted"
    assert body["score"] == 0.8
    assert body["correct"] is True
    assert len(body["mastery"]) == 1
    assert body["mastery"][0]["evidence_count"] == 1
    assert len(gateway.requests) == 1
    assert gateway.requests[0].purpose == "short_answer_grading"

    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": payload["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is True

    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        attempt = session.scalar(select(QuestionAttempt))
        learning_session = session.get(LearningSession, session_id)
        mastery = session.scalar(select(MasteryState))
        wrong_entry = session.scalar(select(WrongBookEntry))
    assert interaction is not None
    assert learning_session is not None
    assert interaction.course_id == seeded_ids["course_id"]
    assert interaction.course_path_binding_id == learning_session.course_path_binding_id
    assert interaction.path_type == "beginner"
    assert interaction.input_hash == attempt.scoring_evidence["input_hash"]
    assert interaction.output_text is None
    assert interaction.structured_output == {
        "score": 0.8,
        "review_required": False,
        "feedback_codes": ["mostly_correct"],
    }
    assert interaction.review_status == "auto_accepted"
    assert attempt is not None
    assert attempt.score == 0.8
    assert attempt.correct is True
    assert attempt.review_status == "auto_accepted"
    assert attempt.scoring_method == "model_auto_accepted"
    assert mastery is not None
    assert mastery.evidence_count == 1
    assert wrong_entry is None


def test_rubric_grading_releases_database_before_model_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    tracker = _track_pool(database)
    gateway = FakeModelGateway(
        '{"score":0.8,"review_required":false,"feedback_codes":[]}'
    )

    def assert_connection_released() -> None:
        assert tracker.active == 0

    gateway.on_generate = assert_connection_released
    client.app.state.model_gateway = gateway
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200

    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-connection-release-1",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )

    assert attempted.status_code == 201
    assert tracker.active == 0
    assert tracker.peak >= 1


def test_rubric_grading_revalidates_question_after_model_call(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    gateway = FakeModelGateway(
        '{"score":0.8,"review_required":false,"feedback_codes":[]}'
    )

    def withdraw_question_approval() -> None:
        with database.session_factory.begin() as session:
            question = session.scalar(
                select(Question).where(Question.source_id == "Q-0001")
            )
            assert question is not None
            question.review_status = "pending"

    gateway.on_generate = withdraw_question_approval
    client.app.state.model_gateway = gateway
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200

    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-question-revalidation-1",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )

    assert attempted.status_code == 409
    assert attempted.json()["detail"]["code"] == "question_not_approved"
    with database.session_factory() as session:
        assert session.scalar(select(QuestionAttempt)) is None
        interaction = session.scalar(select(AiInteraction))
        assert interaction.processing_status == "completed"
        assert interaction.review_status == "pending"
        assert interaction.structured_output["score"] == 0.8
        assert session.scalar(select(MasteryState)) is None


def test_rubric_grade_applies_mastery_and_recheck_without_teacher_confirmation(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    _assign_current_student_recheck(database, seeded_ids)
    client.app.state.model_gateway = FakeModelGateway(
        '{"score":0.8,"review_required":false,"feedback_codes":["mostly_correct"]}'
    )
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-auto-accept-2",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert attempted.status_code == 201
    attempt_id = attempted.json()["id"]
    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "completed"
        assert assignment.completion_attempt_id == attempt_id

    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": assembly["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is True

    with database.session_factory() as session:
        interaction = session.scalar(select(AiInteraction))
        attempt = session.get(QuestionAttempt, attempt_id)
    assert interaction is not None
    assert interaction.review_status == "auto_accepted"
    assert attempt is not None
    assert attempt.review_status == "auto_accepted"


def test_invalid_model_grade_fails_closed_without_creating_learning_evidence(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    client.app.state.model_gateway = FakeModelGateway("not-json")
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200

    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-invalid-model-1",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序的一次执行。",
        },
    )

    assert attempted.status_code == 502
    assert attempted.json()["detail"]["code"] == "model_grading_unavailable"
    with database.session_factory() as session:
        assert session.scalar(select(QuestionAttempt)) is None
        interaction = session.scalar(select(AiInteraction))
        assert interaction.processing_status == "failed"
        assert interaction.error_code == "model_grading_unavailable"
        assert interaction.structured_output is None
        assert session.scalar(select(MasteryState)) is None


def test_auto_accepted_model_grading_cannot_be_forged_through_client_payload(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    gateway = FakeModelGateway(
        '{"score":1.0,"review_required":false,"feedback_codes":[]}'
    )
    client.app.state.model_gateway = gateway
    session_id, status_code, payload = _attempt_rubric_assembly(client, seeded_ids)

    assert status_code == 200
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "rubric-client-forge-1",
            "stage_attempt_id": payload["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "错误回答",
            "correct": True,
            "score": 1.0,
            "review_status": "teacher_approved",
        },
    )
    assert attempted.status_code == 422
    assert gateway.requests == []
    with database.session_factory() as session:
        assert session.scalar(select(QuestionAttempt)) is None
        assert session.scalar(select(AiInteraction)) is None
