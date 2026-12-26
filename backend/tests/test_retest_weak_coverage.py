from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_learning_workflow_api import _create_failed_stage_evaluation

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    KnowledgePoint,
    KnowledgeRelation,
    LearningStage,
    Question,
    QuestionGovernance,
    RemediationRoute,
)
from os_agent_system.modules.learning.domain import (
    InsufficientKnowledgeCoverage,
    QuestionCandidate,
    assemble_blueprint_questions,
)
from os_agent_system.modules.learning.models import StageAttempt


def test_required_weakness_precedes_prerequisites_and_question_type_quota() -> None:
    candidates = [
        QuestionCandidate("BANKER", "简答题", "应用", ("WEAK",)),
        QuestionCandidate("DEADLOCK", "选择题", "基础", ("PRE-1",)),
        QuestionCandidate("PROCESS", "选择题", "基础", ("PRE-2",)),
    ]
    selected = assemble_blueprint_questions(
        candidates, 2, set(), 864607820,
        type_targets={"choice": 2},
        preferred_knowledge_point_source_ids={"WEAK", "PRE-1", "PRE-2"},
        required_knowledge_point_source_ids={"WEAK"},
    )
    assert selected[0] == "BANKER"
    assert len(selected) == 2


def test_each_required_weak_point_is_covered_before_optional_review() -> None:
    candidates = [
        QuestionCandidate("W1", "判断题", "基础", ("KP-1",)),
        QuestionCandidate("W2", "简答题", "应用", ("KP-2",)),
        QuestionCandidate("PRE", "选择题", "基础", ("PRE",)),
    ]
    assert set(assemble_blueprint_questions(
        candidates, 2, set(), 5,
        type_targets={"choice": 2},
        preferred_knowledge_point_source_ids={"KP-1", "KP-2", "PRE"},
        required_knowledge_point_source_ids={"KP-1", "KP-2"},
    )) == {"W1", "W2"}


@pytest.mark.parametrize("unavailable", ["excluded", "asset"])
def test_coverage_never_reintroduces_excluded_or_unready_questions(unavailable: str) -> None:
    candidates = [
        QuestionCandidate("WEAK", "选择题", "基础", ("KP-W",), asset_ready=unavailable != "asset"),
        QuestionCandidate("OTHER", "选择题", "基础", ("KP-O",)),
    ]
    with pytest.raises(InsufficientKnowledgeCoverage) as raised:
        assemble_blueprint_questions(
            candidates, 1, {"WEAK"} if unavailable == "excluded" else set(), 1,
            required_knowledge_point_source_ids={"KP-W"},
        )
    assert raised.value.missing_source_ids == ("KP-W",)


def test_duplicate_groups_are_preserved_when_coverage_cannot_be_satisfied() -> None:
    candidates = [
        QuestionCandidate("W1", "选择题", "基础", ("KP-1",), duplicate_group="SAME"),
        QuestionCandidate("W2", "选择题", "基础", ("KP-2",), duplicate_group="SAME"),
        QuestionCandidate("OTHER", "选择题", "基础", ("KP-O",)),
    ]
    with pytest.raises(InsufficientKnowledgeCoverage):
        assemble_blueprint_questions(
            candidates, 2, set(), 1,
            required_knowledge_point_source_ids={"KP-1", "KP-2"},
        )


def test_too_few_slots_do_not_silently_drop_a_required_weak_point() -> None:
    candidates = [
        QuestionCandidate("W1", "选择题", "基础", ("KP-1",)),
        QuestionCandidate("W2", "选择题", "基础", ("KP-2",)),
    ]
    with pytest.raises(InsufficientKnowledgeCoverage):
        assemble_blueprint_questions(
            candidates, 1, set(), 1,
            required_knowledge_point_source_ids={"KP-1", "KP-2"},
        )


@pytest.mark.parametrize("weak_available", [True, False])
def test_http_retest_covers_prior_weakness_or_creates_no_attempt(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    weak_available: bool,
) -> None:
    with database.session_factory.begin() as db:
        stage = db.scalar(select(LearningStage).where(LearningStage.source_id == "STG-01-1"))
        assert stage is not None
        points = list(db.scalars(select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == seeded_ids["content_version_id"])))
        for point in points:
            db.add(RemediationRoute(
                content_version_id=seeded_ids["content_version_id"],
                source_id="REM-" + point.source_id,
                knowledge_point_id=point.id, stage_id=stage.id, trigger_condition="failed",
                weakness_description="observed wrong answer", steps="review",
                completion_standard="answer a new check", retest_strategy="retest",
                rule_status="approved",
            ))
    session_id, first_id, evaluated = _create_failed_stage_evaluation(
        client, seeded_ids, event_prefix="weak-coverage")
    weak_ids = set(evaluated["weak_knowledge_point_source_ids"])
    assert len(weak_ids) == 1
    with database.session_factory.begin() as db:
        first = db.get(StageAttempt, first_id)
        assert first is not None
        first_questions = list(first.question_source_ids)
        weak = next(p for p in points if p.source_id in weak_ids)
        prerequisite = next(p for p in points if p.source_id not in weak_ids)
        db.add(KnowledgeRelation(
            content_version_id=seeded_ids["content_version_id"], source_id="COVERAGE-PRE",
            from_knowledge_point_id=prerequisite.id, to_knowledge_point_id=weak.id,
            relation_type="formal", review_status="approved", confidence=1,
        ))
        if not weak_available:
            for governance in db.scalars(select(QuestionGovernance).join(Question).where(
                Question.source_id.in_(first_questions),
                Question.content_version_id == seeded_ids["content_version_id"],
            )):
                governance.default_pool_eligible = False
    completed = client.post(
        f"/api/v1/learning/sessions/{session_id}/remediation/{first_id}/complete",
        json={"client_event_id": "weak-coverage-complete"},
    )
    assert completed.status_code == 200
    response = client.post("/api/v1/stages/assemble", json={
        "session_id": session_id, "stage_source_id": "STG-01-1"})
    with database.session_factory() as db:
        count = db.scalar(select(func.count()).select_from(StageAttempt))
        old = db.get(StageAttempt, first_id)
        assert old is not None and old.passed is False
        assert set(old.weak_knowledge_point_source_ids) == weak_ids
    if weak_available:
        assert response.status_code == 200
        assert response.json()["question_source_ids"] == first_questions
        assert count == 2
    else:
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "retest_weak_point_coverage_missing"
        assert set(response.json()["detail"]["missing_knowledge_point_source_ids"]) == weak_ids
        assert count == 1
