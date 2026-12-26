from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal, RoleAssignment
from os_agent_system.modules.content.models import (
    Question,
    QuestionGovernance,
    StageBlueprint,
    User,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.api import (
    _can_reveal_stage_question_answer,
    _lock_and_revalidate_learning_authority,
    _student_attempt_response,
)
from os_agent_system.modules.learning.models import MasteryState, StageAttempt
from os_agent_system.modules.learning.schemas import AttemptRead, MasteryRead
from os_agent_system.modules.pilot.models import PilotConsentEvent


def test_runtime_revalidation_refreshes_token_and_user_before_consent() -> None:
    principal = Principal(
        user_id="11111111-1111-4111-8111-111111111111",
        access_token_id="22222222-2222-4222-8222-222222222222",
        roles=frozenset({"student"}),
        role_assignments=(RoleAssignment("student", "system", None),),
    )
    user = User(id=principal.user_id, status="active")
    token = AccessToken(
        id=principal.access_token_id,
        user_id=principal.user_id,
        token_digest="f" * 64,
        status="active",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    consent = PilotConsentEvent(
        user_id=principal.user_id,
        consent_version="pilot-consent-v1",
        policy_sha256="a" * 64,
        decision="granted",
        adult_confirmed=False,
    )
    db = MagicMock()
    db.bind = None
    db.get.side_effect = [token, user]
    db.scalar.side_effect = [None, consent]

    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        consent_version="pilot-consent-v1",
        policy_sha256="a" * 64,
    )

    assert db.get.call_args_list[0].args == (AccessToken, token.id)
    assert db.get.call_args_list[0].kwargs == {"populate_existing": True}
    assert db.get.call_args_list[1].args == (User, user.id)
    assert db.get.call_args_list[1].kwargs == {"populate_existing": True}


def _create_stage_attempt(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> tuple[str, dict[str, object]]:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    assembly = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert assembly.status_code == 200
    return session_id, assembly.json()


def test_diagnostic_answer_material_waits_for_the_whole_paper() -> None:
    stage_attempt = StageAttempt(
        path_type="final_review",
        blueprint_source_id="FINAL-REVIEW-V3",
    )
    assert not _can_reveal_stage_question_answer(stage_attempt, submitted=False)
    assert not _can_reveal_stage_question_answer(stage_attempt, submitted=True)

    stage_attempt.completed_at = datetime.now(UTC)
    assert _can_reveal_stage_question_answer(stage_attempt, submitted=True)


def test_diagnostic_single_submission_hides_correctness_score_and_mastery() -> None:
    result = AttemptRead(
        id="answer-1",
        client_event_id="test:answer-1",
        question_source_id="Q-1",
        correct=True,
        score=1.0,
        confidence=None,
        scoring_method="server_normalized_exact",
        scoring_version="normalized-exact-v1",
        review_status="not_required",
        mastery=[MasteryRead(
            knowledge_point_source_id="KP-1",
            mastery=0.9,
            evidence_count=1,
            algorithm_version="test-v1",
            updated_at=datetime.now(UTC),
        )],
    )
    stage_attempt = StageAttempt(
        path_type="final_review",
        blueprint_source_id="FINAL-REVIEW-V3",
    )
    redacted = _student_attempt_response(result, stage_attempt)
    assert redacted.correct is None
    assert redacted.score is None
    assert redacted.mastery == []
    assert result.correct is True  # Stored authoritative score is untouched.

    stage_attempt.completed_at = datetime.now(UTC)
    assert _student_attempt_response(result, stage_attempt) == result
    stage_attempt.completed_at = None
    stage_attempt.blueprint_source_id = "FINAL-REVIEW-CHAPTER-V3"
    assert _student_attempt_response(result, stage_attempt) == result

    stage_attempt.completed_at = None
    stage_attempt.blueprint_source_id = "FINAL-REVIEW-CHAPTER-V3"
    assert _can_reveal_stage_question_answer(stage_attempt, submitted=True)


def _set_fixture_answers(database: Database) -> None:
    with database.session_factory.begin() as session:
        for question_source_id, answer in (("Q-0001", "A"), ("Q-0002", "C")):
            question = session.scalar(
                select(Question).where(Question.source_id == question_source_id)
            )
            assert question is not None
            question.standard_answer = answer


def test_learning_revalidation_refreshes_stale_token_identity(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    del seeded_ids
    with database.session_factory() as request_session:
        token = request_session.scalar(select(AccessToken))
        assert token is not None
        user = request_session.get(User, token.user_id)
        assert user is not None
        principal = Principal(
            user_id=user.id,
            access_token_id=token.id,
            roles=frozenset({"student"}),
            role_assignments=(
                RoleAssignment("student", "system", None),
            ),
        )
        request_session.commit()

        with database.session_factory.begin() as operator_session:
            current = operator_session.get(AccessToken, token.id)
            assert current is not None
            current.status = "revoked"
            current.revoked_at = datetime.now(UTC)

        assert token.status == "active"
        with pytest.raises(HTTPException) as denied:
            _lock_and_revalidate_learning_authority(
                request_session,
                principal=principal,
                consent_version="pilot-consent-v1",
                policy_sha256="f" * 64,
            )

        assert denied.value.status_code == 401
        assert denied.value.detail == {"code": "invalid_access_token"}
        assert token.status == "revoked"


def test_attempt_contract_rejects_client_supplied_scoring_authority(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _set_fixture_answers(database)
    session_id, stage_attempt = _create_stage_attempt(client, seeded_ids)
    question_source_id = stage_attempt["question_source_ids"][0]

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:untrusted-score",
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": "A",
            "correct": True,
            "score": 1.0,
            "scoring_method": "client_claim",
            "scoring_version": "client-v1",
        },
    )

    assert response.status_code == 422
    rejected_fields = {item["loc"][-1] for item in response.json()["detail"]}
    assert {"correct", "score", "scoring_method", "scoring_version"} <= rejected_fields


def test_attempt_is_bound_to_server_issued_stage_question_and_scored_server_side(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _set_fixture_answers(database)
    session_id, stage_attempt = _create_stage_attempt(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    answer = "A" if question_source_id == "Q-0001" else "C"

    accepted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:server-score",
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": answer,
        },
    )
    rejected = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:wrong-stage-question",
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "question_source_id": (
                "Q-0002" if question_source_id == "Q-0001" else "Q-0001"
            ),
            "response": answer,
        },
    )

    assert accepted.status_code == 201
    assert accepted.json()["correct"] is True
    assert accepted.json()["score"] == 1.0
    assert accepted.json()["scoring_method"] == "server_normalized_exact"
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "question_not_assigned"


def test_stage_evaluation_uses_persisted_attempts_and_blueprint_thresholds(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _set_fixture_answers(database)
    session_id, stage_attempt = _create_stage_attempt(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    answer = "A" if question_source_id == "Q-0001" else "C"
    recorded = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:evaluation",
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": answer,
        },
    )
    assert recorded.status_code == 201

    evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
        },
    )
    untrusted = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "pass_line": 0.0,
            "evidence": [{"score": 1.0, "knowledge_point_source_ids": ["fake"]}],
        },
    )

    assert evaluation.status_code == 200
    assert evaluation.json()["score"] == 1.0
    assert evaluation.json()["passed"] is True
    assert evaluation.json()["retests_remaining"] == 0
    assert untrusted.status_code == 422


def test_real_workbook_yes_marker_is_treated_as_auto_score_eligible(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _set_fixture_answers(database)
    with database.session_factory.begin() as session:
        governance = session.scalar(select(QuestionGovernance))
        assert governance is not None
        governance.auto_score_eligibility = "是"
    session_id, stage_attempt = _create_stage_attempt(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:real-workbook-marker",
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": "A" if question_source_id == "Q-0001" else "C",
        },
    )

    assert response.status_code == 201
    assert response.json()["scoring_method"] == "server_normalized_exact"


def test_idempotent_retry_returns_the_original_mastery_snapshot(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _set_fixture_answers(database)
    session_id, first_stage = _create_stage_attempt(client, seeded_ids)
    first_question_id = str(first_stage["question_source_ids"][0])
    first = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:snapshot-first",
            "stage_attempt_id": first_stage["stage_attempt_id"],
            "question_source_id": first_question_id,
            "response": "A" if first_question_id == "Q-0001" else "C",
        },
    )
    assert first.status_code == 201

    with database.session_factory.begin() as session:
        mastery = session.scalar(select(MasteryState))
        assert mastery is not None
        mastery.mastery = 0.99
        mastery.evidence_count = 9

    retried = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "security:snapshot-first",
            "stage_attempt_id": first_stage["stage_attempt_id"],
            "question_source_id": first_question_id,
            "response": "A" if first_question_id == "Q-0001" else "C",
        },
    )

    assert retried.status_code == 201
    assert retried.json() == first.json()


def test_stage_assembly_excludes_questions_marked_ineligible_for_scoring(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        ineligible = session.scalar(
            select(QuestionGovernance)
            .join(Question, Question.id == QuestionGovernance.question_id)
            .where(Question.source_id == "Q-0002")
        )
        assert ineligible is not None
        ineligible.auto_score_eligibility = "ineligible"

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert session_response.status_code == 201
    assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert assembly.status_code == 200
    assert assembly.json()["question_source_ids"] == ["Q-0001"]


def test_stage_assembly_excludes_a_question_with_an_unresolved_asset_dependency(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-0001")
        )
        assert question is not None
        question.raw_data = {"图表依赖": "缺少必要图表"}

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert assembly.status_code == 200
    assert assembly.json()["question_source_ids"] == ["Q-0002"]


def test_stage_assembly_fails_closed_when_duplicate_groups_reduce_capacity(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        questions = list(
            session.scalars(
                select(Question).where(
                    Question.source_id.in_(("Q-0001", "Q-0002"))
                )
            )
        )
        for question in questions:
            question.raw_data = {"重复组": "DUP-FIXTURE"}
        blueprint = session.scalar(select(StageBlueprint))
        assert blueprint is not None
        blueprint.question_count = 2

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert assembly.status_code == 409
    assert assembly.json()["detail"] == {
        "code": "insufficient_no_repeat_pool",
        "requested": 2,
        "available": 1,
    }


def test_active_learning_session_is_resumed_instead_of_resetting_stage_state(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    payload = {**seeded_ids, "stage_source_id": "STG-01-1"}

    first = client.post("/api/v1/learning/sessions", json=payload)
    resumed = client.post("/api/v1/learning/sessions", json=payload)

    assert first.status_code == 201
    assert resumed.status_code == 200
    assert resumed.json()["id"] == first.json()["id"]


def test_stage_retest_budget_is_enforced_across_all_attempts(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt = _create_stage_attempt(client, seeded_ids)
    for number in range(1, 4):
        question_source_id = str(stage_attempt["question_source_ids"][0])
        recorded = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": f"security:failed-attempt-{number}",
                "stage_attempt_id": stage_attempt["stage_attempt_id"],
                "question_source_id": question_source_id,
                "response": "definitely-wrong",
            },
        )
        assert recorded.status_code == 201
        evaluated = client.post(
            "/api/v1/stages/evaluate",
            json={
                "session_id": session_id,
                "stage_attempt_id": stage_attempt["stage_attempt_id"],
            },
        )
        assert evaluated.status_code == 200
        assert evaluated.json()["passed"] is False
        assert evaluated.json()["retests_remaining"] == 3 - number
        if number < 3:
            remediation = client.post(
                f"/api/v1/learning/sessions/{session_id}/remediation/"
                f"{stage_attempt['stage_attempt_id']}/complete",
                json={
                    "client_event_id": f"security:remediation-{number}",
                },
            )
            assert remediation.status_code == 200
            next_attempt = client.post(
                "/api/v1/stages/assemble",
                json={
                    "session_id": session_id,
                    "stage_source_id": "STG-01-1",
                },
            )
            assert next_attempt.status_code == 200
            assert next_attempt.json()["attempt_number"] == number + 1
            stage_attempt = next_attempt.json()

    exhausted = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert exhausted.status_code == 409
    assert (
        exhausted.json()["detail"]["code"]
        == "stage_retest_opportunities_exhausted"
    )
