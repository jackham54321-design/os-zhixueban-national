from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    KnowledgeRelation,
    LearningStage,
    RemediationRoute,
    StageBlueprint,
)
from os_agent_system.modules.learning.models import LearningEvent, QuestionAttempt, StageAttempt


@pytest.fixture
def remediation_case(client, database, seeded_ids):
    with database.session_factory.begin() as db:
        stage = db.scalar(select(LearningStage).where(LearningStage.source_id == "STG-01-1"))
        blueprint = db.scalar(select(StageBlueprint).where(StageBlueprint.stage_id == stage.id))
        blueprint.question_count = 2
        points = {p.source_id: p for p in db.scalars(select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == seeded_ids["content_version_id"]
        ))}
        for source_id in ("KP-01-001", "KP-01-002"):
            db.add(RemediationRoute(
                content_version_id=seeded_ids["content_version_id"], source_id="REM-" + source_id,
                knowledge_point_id=points[source_id].id, stage_id=stage.id,
                trigger_condition="failed stage", weakness_description="existing route",
                steps="existing reviewed steps", completion_standard="existing standard",
                retest_strategy="existing retest", rule_status="approved",
            ))
        relation = KnowledgeRelation(
            content_version_id=seeded_ids["content_version_id"], source_id="FIXTURE-PREREQUISITE",
            from_knowledge_point_id=points["KP-01-002"].id,
            to_knowledge_point_id=points["KP-01-001"].id,
            relation_type="formal", review_status="approved", confidence=1,
        )
        db.add(relation)
        db.flush()
        relation_id = relation.id

    def run(*, prerequisite_correct=False):
        created = client.post("/api/v1/learning/sessions", json={
            **seeded_ids, "stage_source_id": "STG-01-1",
        })
        assert created.status_code == 201
        session_id = created.json()["id"]
        assembly = client.post("/api/v1/stages/assemble", json={
            "session_id": session_id, "stage_source_id": "STG-01-1",
        })
        assert assembly.status_code == 200
        attempt_id = assembly.json()["stage_attempt_id"]
        assert set(assembly.json()["question_source_ids"]) == {"Q-0001", "Q-0002"}
        for question_id in assembly.json()["question_source_ids"]:
            attempted = client.post(f"/api/v1/learning/sessions/{session_id}/attempts", json={
                "client_event_id": "graph-remediation:" + question_id,
                "stage_attempt_id": attempt_id, "question_source_id": question_id,
                "response": "C" if prerequisite_correct and question_id == "Q-0002" else "B",
            })
            assert attempted.status_code == 201
        evaluated = client.post("/api/v1/stages/evaluate", json={
            "session_id": session_id, "stage_attempt_id": attempt_id,
        })
        assert evaluated.status_code == 200 and evaluated.json()["passed"] is False
        return (f"/api/v1/learning/sessions/{session_id}/remediation/{attempt_id}",
                attempt_id, evaluated.json())

    return run, relation_id


def route_ids(response):
    assert response.status_code == 200, response.text
    return [r["knowledge_point_source_id"] for r in response.json()["routes"]]


def state_snapshot(database):
    with database.session_factory() as db:
        return json.dumps({model.__tablename__: [
            {column.name: str(getattr(row, column.name)) for column in model.__table__.columns}
            for row in db.scalars(select(model).order_by(model.id))
        ] for model in (StageAttempt, QuestionAttempt, LearningEvent)}, sort_keys=True)


def test_remediation_http_reorders_routes_without_changing_scores_evidence_or_attempts(
    remediation_case, client, database
):
    run, _ = remediation_case
    url, _, evaluation = run()
    before = state_snapshot(database)
    response = client.get(url)
    assert route_ids(response) == ["KP-01-002", "KP-01-001"]
    assert response.json()["weak_knowledge_point_source_ids"] == ["KP-01-001", "KP-01-002"]
    evidence = {e["knowledge_point_source_id"]: e for e in evaluation["weakness_evidence"]}
    for route in response.json()["routes"]:
        assert route["evidence"] == evidence[route["knowledge_point_source_id"]]
        assert route["steps"] == "existing reviewed steps"
    assert state_snapshot(database) == before
    assert client.get(url).json() == response.json()


@pytest.mark.parametrize("kind", ["前置于", "学习先于"])
def test_existing_approved_prerequisite_kinds_can_order_evidenced_routes(
    remediation_case, client, database, kind
):
    run, relation_id = remediation_case
    url, _, _ = run()
    with database.session_factory.begin() as db:
        db.get(KnowledgeRelation, relation_id).relation_type = kind
    assert route_ids(client.get(url)) == ["KP-01-002", "KP-01-001"]


@pytest.mark.parametrize("change", ["pending", "excluded", "recommended", "易混淆", "包含"])
def test_nonapproved_or_nonprerequisite_relation_does_not_override_evidence_priority(
    remediation_case, client, database, change
):
    run, relation_id = remediation_case
    url, _, _ = run()
    with database.session_factory.begin() as db:
        relation = db.get(KnowledgeRelation, relation_id)
        if change in {"pending", "excluded"}:
            relation.review_status = change
        else:
            relation.relation_type = change
    assert route_ids(client.get(url)) == ["KP-01-001", "KP-01-002"]


def test_correct_prerequisite_is_not_recommended_as_weak(remediation_case, client):
    run, _ = remediation_case
    url, _, _ = run(prerequisite_correct=True)
    assert route_ids(client.get(url)) == ["KP-01-001"]


def test_legacy_without_structured_error_evidence_keeps_original_route_order(
    remediation_case, client, database
):
    run, _ = remediation_case
    url, attempt_id, _ = run()
    with database.session_factory.begin() as db:
        db.get(StageAttempt, attempt_id).evaluation_version = "stage-eval-v1"
    response = client.get(url)
    assert route_ids(response) == ["KP-01-001", "KP-01-002"]
    assert all(r["evidence"] is None for r in response.json()["routes"])


def test_cyclic_fixture_keeps_all_original_routes(remediation_case, client, database):
    run, relation_id = remediation_case
    url, _, _ = run()
    with database.session_factory.begin() as db:
        original = db.get(KnowledgeRelation, relation_id)
        db.add(KnowledgeRelation(
            content_version_id=original.content_version_id, source_id="FIXTURE-CYCLE",
            from_knowledge_point_id=original.to_knowledge_point_id,
            to_knowledge_point_id=original.from_knowledge_point_id,
            relation_type="formal", review_status="approved", confidence=1,
        ))
    assert route_ids(client.get(url)) == ["KP-01-001", "KP-01-002"]


def test_missing_evidence_fails_before_any_graph_order_is_returned(
    remediation_case, client, database
):
    run, _ = remediation_case
    url, attempt_id, _ = run()
    with database.session_factory.begin() as db:
        event = db.scalar(select(LearningEvent).where(
            LearningEvent.event_type == "stage_evaluated",
            LearningEvent.payload["stage_attempt_id"].as_string() == attempt_id,
        ))
        event.payload = {k: v for k, v in event.payload.items() if k != "weakness_evidence"}
    response = client.get(url)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "stage_evaluation_evidence_invalid"
