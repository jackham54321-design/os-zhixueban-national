from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from test_learning_model_grading import (
    FakeModelGateway,
    _attempt_rubric_assembly,
    _prepare_rubric_question,
)

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import Question
from os_agent_system.modules.learning.models import MasteryState, QuestionAttempt


def _fixture(client, database, seeded_ids):
    _prepare_rubric_question(database, seeded_ids)
    session_id, code, assembled = _attempt_rubric_assembly(client, seeded_ids)
    assert code == 200
    return f"/api/v1/learning/sessions/{session_id}/attempts", {
        "client_event_id": "formal-retry",
        "stage_attempt_id": assembled["stage_attempt_id"],
        "question_source_id": "Q-0001",
        "response": "进程是动态执行过程。",
    }


def test_overlapping_logical_submit_calls_provider_once_and_replays(client, database, seeded_ids):
    endpoint, body = _fixture(client, database, seeded_ids)
    gateway = FakeModelGateway('{"score":0.8,"review_required":false,"feedback_codes":[]}')
    client.app.state.model_gateway = gateway
    overlap = []
    gateway.on_generate = lambda: overlap.append(client.post(endpoint, json=body))
    result = client.post(endpoint, json=body)
    assert result.status_code == 201
    assert overlap[0].status_code == 409
    assert overlap[0].json()["detail"]["code"] == "model_grading_in_progress"
    replay = client.post(endpoint, json=body)
    assert replay.status_code == 201 and replay.json()["id"] == result.json()["id"]
    assert len(gateway.requests) == 1
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 1
        assert db.scalar(select(AiInteraction)).attempt_count == 1


def test_completed_provider_result_survives_authority_failure_and_is_reused(
    client, database, seeded_ids
):
    endpoint, body = _fixture(client, database, seeded_ids)
    gateway = FakeModelGateway('{"score":0.8,"review_required":false,"feedback_codes":[]}')
    client.app.state.model_gateway = gateway

    def revoke_approval():
        with database.session_factory.begin() as db:
            db.scalar(
                select(Question).where(Question.source_id == "Q-0001")
            ).review_status = "pending"

    gateway.on_generate = revoke_approval
    blocked = client.post(endpoint, json=body)
    assert blocked.status_code == 409
    with database.session_factory.begin() as db:
        assert db.scalar(select(QuestionAttempt)) is None
        assert db.scalar(select(AiInteraction)).review_status == "pending"
        db.scalar(select(Question).where(Question.source_id == "Q-0001")).review_status = "approved"
    result = client.post(endpoint, json=body)
    assert result.status_code == 201
    assert len(gateway.requests) == 1
    with database.session_factory() as db:
        assert db.scalar(select(MasteryState)).evidence_count == 1


def test_failed_model_can_retry_without_creating_prior_grade_evidence(client, database, seeded_ids):
    endpoint, body = _fixture(client, database, seeded_ids)
    failed = FakeModelGateway("not-json")
    client.app.state.model_gateway = failed
    assert client.post(endpoint, json=body).status_code == 502
    with database.session_factory() as db:
        assert db.scalar(select(QuestionAttempt)) is None
        assert db.scalar(select(AiInteraction)).processing_status == "failed"
    passed = FakeModelGateway('{"score":0.8,"review_required":false,"feedback_codes":[]}')
    client.app.state.model_gateway = passed
    assert client.post(endpoint, json=body).status_code == 201
    with database.session_factory() as db:
        assert db.scalar(select(AiInteraction)).attempt_count == 2
        assert db.scalar(select(MasteryState)).evidence_count == 1


def test_stale_claim_retries_and_changed_payload_cannot_reuse_request_id(
    client, database, seeded_ids
):
    endpoint, body = _fixture(client, database, seeded_ids)
    client.app.state.model_gateway = FakeModelGateway("not-json")
    assert client.post(endpoint, json=body).status_code == 502
    with database.session_factory.begin() as db:
        claim = db.scalar(select(AiInteraction))
        claim.processing_status = "processing"
        claim.processing_started_at = datetime.now(UTC) - timedelta(hours=1)
    gateway = FakeModelGateway('{"score":0.8,"review_required":false,"feedback_codes":[]}')
    client.app.state.model_gateway = gateway
    changed = client.post(endpoint, json={**body, "response": "a different answer"})
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "client_event_id_conflict"
    assert gateway.requests == []
    assert client.post(endpoint, json=body).status_code == 201
    assert len(gateway.requests) == 1
