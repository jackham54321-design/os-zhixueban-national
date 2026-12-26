from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qa_browser_app import (
    QA1_BROWSER_TOKEN,
    V19_APPROVAL,
    V19_WORKBOOK,
    BrowserScriptedGateway,
    create_browser_app,
)
from sqlalchemy import select

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.models import (
    LearningEvent,
    QuestionAttempt,
    StageAttempt,
)


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file() or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_real_v19_diagnosis_converges_to_three_replayable_evidence_items(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "real-v19-stage-diagnosis.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))
    monkeypatch.setattr(
        learning_api.secrets,
        "randbits",
        lambda _: 864_996_961,
    )
    application = create_browser_app()
    student_headers = {"Authorization": f"Bearer {QA1_BROWSER_TOKEN}"}

    with TestClient(application) as client:
        fixture = application.state.qa_browser_fixture
        session_response = client.post(
            "/api/v1/learning/sessions",
            headers=student_headers,
            json={
                "course_id": fixture["course_id"],
                "content_version_id": fixture["content_version_id"],
                "stage_source_id": "STG-02-1",
            },
        )
        assert session_response.status_code == 201
        session_id = session_response.json()["id"]

        assembly_response = client.post(
            "/api/v1/stages/assemble",
            headers=student_headers,
            json={
                "session_id": session_id,
                "stage_source_id": "STG-02-1",
            },
        )
        assert assembly_response.status_code == 200
        stage_attempt_id = assembly_response.json()["stage_attempt_id"]

        detail_response = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{stage_attempt_id}",
            headers=student_headers,
        )
        assert detail_response.status_code == 200
        questions = detail_response.json()["questions"]
        assert questions

        auto_scored_count = 0
        for index, question in enumerate(questions, start=1):
            attempted = client.post(
                f"/api/v1/learning/sessions/{session_id}/attempts",
                headers=student_headers,
                json={
                    "client_event_id": f"real-v19-diagnosis:{index}",
                    "stage_attempt_id": stage_attempt_id,
                    "question_source_id": question["source_id"],
                    "response": "故意错误答案",
                },
            )
            assert attempted.status_code == 201
            assert attempted.json()["review_status"] != "pending_teacher"
            if attempted.json()["review_status"] == "auto_accepted":
                auto_scored_count += 1

        evaluated = client.post(
            "/api/v1/stages/evaluate",
            headers=student_headers,
            json={
                "session_id": session_id,
                "stage_attempt_id": stage_attempt_id,
            },
        )
        assert evaluated.status_code == 200
        evaluation = evaluated.json()
        assert evaluation["evaluation_version"] == "stage-eval-v2"
        assert len(evaluation["weak_knowledge_point_source_ids"]) == 3
        assert len(evaluation["weakness_evidence"]) == 3
        assert [
            item["knowledge_point_source_id"]
            for item in evaluation["weakness_evidence"]
        ] == evaluation["weak_knowledge_point_source_ids"]

        replayed = client.post(
            "/api/v1/stages/evaluate",
            headers=student_headers,
            json={
                "session_id": session_id,
                "stage_attempt_id": stage_attempt_id,
            },
        )
        assert replayed.status_code == 200
        assert replayed.json() == evaluation

        plan_response = client.get(
            f"/api/v1/learning/sessions/{session_id}/remediation/"
            f"{stage_attempt_id}",
            headers=student_headers,
        )
        assert plan_response.status_code == 200
        plan = plan_response.json()
        assert [
            route["knowledge_point_source_id"] for route in plan["routes"]
        ] == evaluation["weak_knowledge_point_source_ids"]
        assert [route["evidence"] for route in plan["routes"]] == evaluation[
            "weakness_evidence"
        ]

    gateway = application.state.model_gateway
    assert application.state.settings.model_provider == "disabled"
    assert isinstance(gateway, BrowserScriptedGateway)
    assert gateway.request_count == auto_scored_count

    with application.state.database.session_factory() as session:
        stage_attempts = list(
            session.scalars(
                select(StageAttempt).where(StageAttempt.id == stage_attempt_id)
            )
        )
        question_attempts = list(
            session.scalars(
                select(QuestionAttempt).where(
                    QuestionAttempt.stage_attempt_id == stage_attempt_id
                )
            )
        )
        candidate_source_ids = {
            source_id
            for attempt in question_attempts
            for source_id in attempt.knowledge_point_source_ids
        }
        stage_source_ids = set(
            session.scalars(
                select(KnowledgePoint.source_id)
                .join(
                    LearningStageKnowledgePoint,
                    LearningStageKnowledgePoint.knowledge_point_id
                    == KnowledgePoint.id,
                )
                .join(
                    LearningStage,
                    LearningStage.id == LearningStageKnowledgePoint.stage_id,
                )
                .where(
                    LearningStage.content_version_id
                    == fixture["content_version_id"],
                    LearningStage.source_id == "STG-02-1",
                )
            )
        )
        evaluated_events = [
            event
            for event in session.scalars(
                select(LearningEvent).where(
                    LearningEvent.session_id == session_id,
                    LearningEvent.event_type == "stage_evaluated",
                )
            )
            if event.payload.get("stage_attempt_id") == stage_attempt_id
        ]
        interactions = list(
            session.scalars(
                select(AiInteraction).where(
                    AiInteraction.session_id == session_id,
                    AiInteraction.purpose == "short_answer_grading",
                )
            )
        )

    assert len(stage_attempts) == 1
    assert len(question_attempts) == len(questions)
    weak_source_ids = set(evaluation["weak_knowledge_point_source_ids"])
    assert weak_source_ids <= candidate_source_ids
    assert weak_source_ids <= stage_source_ids
    assert len(evaluated_events) == 1
    assert evaluated_events[0].payload["weakness_evidence"] == evaluation[
        "weakness_evidence"
    ]
    assert len(interactions) == auto_scored_count
    assert {interaction.provider for interaction in interactions} <= {
        "scripted-browser-fixture"
    }
    application.state.database.engine.dispose()
