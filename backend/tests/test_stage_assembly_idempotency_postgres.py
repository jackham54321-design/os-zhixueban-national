"""Synthetic, least-privilege PostgreSQL checks for stage assembly replay."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import FIXTURE_PEPPER
from sqlalchemy import func, select
from test_course_agent_postgres import native as native
from test_course_agent_service import ask, key
from test_exam_training_postgres_integration import pg as pg
from test_school_final_production_postgres import school as school

from os_agent_system.core.security import digest_access_token
from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FinalReviewComposition,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    StageAttempt,
)


@pytest.fixture
def scope(native, school):
    service, actor, page, _gateway, actors = native
    client = school["client"]
    client.app.state.settings = service.settings
    old = service.answer(actor, ask(page, "synthetic question"), key())
    with actors["pg"]["admin"].session_factory.begin() as db:
        stage = db.scalar(select(LearningStage).where(
            LearningStage.content_version_id == page.content_version_id,
            LearningStage.source_id == "STG-01-1",
        ))
        point = KnowledgePoint(
            content_version_id=page.content_version_id, source_id="KP-RECOVERY-ID",
            chapter_order=1, chapter="fixture", node_type="knowledge_point",
            name="fixture point", review_status="approved",
        )
        question = Question(
            content_version_id=page.content_version_id, source_id="Q-RECOVERY-ID",
            source_type="fixture", chapter="fixture", question_type="single_choice",
            prompt="fixture", standard_answer="A", review_status="approved",
        )
        session = LearningSession(
            user_id=actor.user_id, course_id=page.course_id,
            content_version_id=page.content_version_id,
            course_path_binding_id=page.course_path_binding_id, stage_source_id="STG-01-1",
        )
        db.add_all([point, question, session])
        db.flush()
        db.add_all([
            LearningStageKnowledgePoint(
                content_version_id=page.content_version_id, stage_id=stage.id,
                knowledge_point_id=point.id, position=1,
            ),
            QuestionKnowledgePoint(question_id=question.id, knowledge_point_id=point.id),
            QuestionGovernance(
                content_version_id=page.content_version_id, question_id=question.id,
                standardized_type="single_choice", auto_score_eligibility="eligible",
                source_governance_status="approved", default_pool_eligible=True,
            ),
        ])
        session_id = session.id
    return {
        "client": client, "session_id": session_id, "actor": actor, "page": page,
        "service": service, "actors": actors, "old": old,
        "request": {"session_id": session_id, "stage_source_id": "STG-01-1",
                    "client_request_id": str(uuid4())},
    }


def test_same_request_recovers_original_even_after_completion_and_remediation(scope):
    client, payload = scope["client"], scope["request"]
    first = client.post("/api/v1/stages/assemble", json=payload)
    assert first.status_code == 200, first.json()
    attempt_id = first.json()["stage_attempt_id"]
    replay = client.post("/api/v1/stages/assemble", json=payload)
    assert replay.status_code == 409, replay.json()
    assert replay.json()["detail"] == {
        "code": "stage_request_already_assembled", "stage_attempt_id": attempt_id,
    }
    old = scope["service"].conversation(
        scope["actor"], scope["page"], scope["old"]["conversation_id"]
    )["turns"][0]
    assert old["status"] == "assessment_restricted" and old["response"] is None
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        attempt = db.get(StageAttempt, attempt_id)
        attempt.completed_at = utc_now()
        attempt.passed = False
        db.add(LearningEvent(
            session_id=scope["session_id"], user_id=scope["actor"].user_id,
            event_type="remediation_completed", payload={"stage_attempt_id": attempt_id},
        ))
    delayed = client.post("/api/v1/stages/assemble", json=payload)
    assert delayed.status_code == 409
    assert delayed.json()["detail"]["stage_attempt_id"] == attempt_id
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        count = db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        ))
        assert count == 1
    new_attempt = client.post("/api/v1/stages/assemble", json={
        **payload, "client_request_id": str(uuid4()),
    })
    assert new_attempt.status_code == 200, new_attempt.json()
    assert new_attempt.json()["attempt_number"] == 2


def test_replay_rejects_different_parameters_and_another_student(scope, school):
    client, payload = scope["client"], scope["request"]
    assert client.post("/api/v1/stages/assemble", json=payload).status_code == 200
    changed = client.post("/api/v1/stages/assemble", json={**payload, "chapter_order": 1})
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "client_event_id_conflict"
    other = client.post(
        "/api/v1/stages/assemble", json=payload,
        headers={"Authorization": "Bearer " + school["tokens"][1]},
    )
    assert other.status_code == 403


def test_remediation_conflict_remains_bound_after_learning_is_completed(scope):
    client, first = scope["client"], scope["request"]
    response = client.post("/api/v1/stages/assemble", json=first)
    assert response.status_code == 200, response.json()
    attempt_id = response.json()["stage_attempt_id"]
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        attempt = db.get(StageAttempt, attempt_id)
        attempt.completed_at = utc_now()
        attempt.passed = False
    retry = {**first, "client_request_id": str(uuid4())}
    conflict = client.post("/api/v1/stages/assemble", json=retry)
    assert conflict.status_code == 409, conflict.json()
    assert conflict.json()["detail"] == {
        "code": "remediation_completion_required", "stage_attempt_id": attempt_id,
    }
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        db.add(LearningEvent(
            session_id=scope["session_id"], user_id=scope["actor"].user_id,
            event_type="remediation_completed", payload={"stage_attempt_id": attempt_id},
        ))
    delayed = client.post("/api/v1/stages/assemble", json=retry)
    assert delayed.status_code == 409, delayed.json()
    assert delayed.json()["detail"] == {
        "code": "stage_request_already_assembled", "stage_attempt_id": attempt_id,
    }
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 1
    next_attempt = client.post("/api/v1/stages/assemble", json={
        **retry, "client_request_id": str(uuid4()),
    })
    assert next_attempt.status_code == 200, next_attempt.json()


def test_fence_before_assembly_blocks_a_late_request(scope):
    client, payload = scope["client"], scope["request"]
    first = client.post("/api/v1/stages/assemble/fence", json=payload)
    assert first.status_code == 200 and first.json() == {"status": "cancelled"}
    again = client.post("/api/v1/stages/assemble/fence", json=payload)
    assert again.status_code == 200 and again.json() == {"status": "cancelled"}
    changed = client.post("/api/v1/stages/assemble/fence", json={**payload, "chapter_order": 1})
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "client_event_id_conflict"
    late = client.post("/api/v1/stages/assemble", json=payload)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "stage_assembly_cancelled"
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 0


def test_fence_after_assembly_recovers_only_the_original_attempt(scope, school):
    client, payload = scope["client"], scope["request"]
    created = client.post("/api/v1/stages/assemble", json=payload)
    assert created.status_code == 200, created.json()
    fenced = client.post("/api/v1/stages/assemble/fence", json=payload)
    assert fenced.status_code == 200
    assert fenced.json() == {
        "status": "assembled", "stage_attempt_id": created.json()["stage_attempt_id"],
    }
    denied = client.post(
        "/api/v1/stages/assemble/fence", json=payload,
        headers={"Authorization": "Bearer " + school["tokens"][1]},
    )
    assert denied.status_code == 403


def test_concurrent_fence_and_assembly_have_one_authoritative_outcome(scope, school):
    client, payload = scope["client"], scope["request"]
    barrier = Barrier(2)

    def post(path):
        barrier.wait(timeout=10)
        return client.post(path, json=payload, headers={
            "Authorization": "Bearer " + school["tokens"][0],
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        assemble, fence = list(pool.map(post, (
            "/api/v1/stages/assemble", "/api/v1/stages/assemble/fence",
        )))
    assert fence.status_code == 200, fence.json()
    if fence.json()["status"] == "cancelled":
        assert assemble.status_code == 409, assemble.json()
        assert assemble.json()["detail"]["code"] == "stage_assembly_cancelled"
        expected_count = 0
    else:
        assert fence.json()["status"] == "assembled"
        assert assemble.status_code == 200, assemble.json()
        assert fence.json()["stage_attempt_id"] == assemble.json()["stage_attempt_id"]
        expected_count = 1
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == expected_count


def test_concurrent_evaluations_commit_one_result_and_replay_it(scope, school):
    client, payload = scope["client"], scope["request"]
    assembled = client.post("/api/v1/stages/assemble", json=payload)
    assert assembled.status_code == 200, assembled.json()
    attempt_id = assembled.json()["stage_attempt_id"]
    submitted = client.post(f"/api/v1/learning/sessions/{scope['session_id']}/attempts", json={
        "client_event_id": "concurrent-evaluation:" + str(uuid4()),
        "stage_attempt_id": attempt_id,
        "question_source_id": assembled.json()["question_source_ids"][0], "response": "A",
    })
    assert submitted.status_code == 201, submitted.json()
    barrier = Barrier(2)
    evaluation = {"session_id": scope["session_id"], "stage_attempt_id": attempt_id}

    def post(_index):
        barrier.wait(timeout=10)
        return client.post("/api/v1/stages/evaluate", json=evaluation, headers={
            "Authorization": "Bearer " + school["tokens"][0],
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(post, range(2)))
    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json() == responses[1].json()
    replay = client.post("/api/v1/stages/evaluate", json=evaluation)
    assert replay.status_code == 200 and replay.json() == responses[0].json()
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        events = list(db.scalars(select(LearningEvent).where(
            LearningEvent.user_id == scope["actor"].user_id,
            LearningEvent.event_type == "stage_evaluated",
        )))
        assert len(events) == 1 and events[0].payload["stage_attempt_id"] == attempt_id


def test_same_request_id_cannot_be_reused_in_another_session(scope):
    client, payload = scope["client"], scope["request"]
    assert client.post("/api/v1/stages/assemble", json=payload).status_code == 200
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        original = db.get(LearningSession, scope["session_id"])
        another = LearningSession(
            user_id=original.user_id, course_id=original.course_id,
            content_version_id=original.content_version_id,
            course_path_binding_id=original.course_path_binding_id,
            stage_source_id=original.stage_source_id,
        )
        db.add(another)
        db.flush()
        another_session_id = another.id
    changed = client.post("/api/v1/stages/assemble", json={
        **payload, "session_id": another_session_id,
    })
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "client_event_id_conflict"
    assert "stage_attempt_id" not in changed.json()["detail"]


@pytest.mark.parametrize("session_kind", ["same", "other_pinned", "other_unpinned"])
def test_request_for_an_existing_attempt_stays_bound_after_completion(scope, session_kind):
    client, first_payload = scope["client"], scope["request"]
    first = client.post("/api/v1/stages/assemble", json=first_payload)
    assert first.status_code == 200, first.json()
    attempt_id = first.json()["stage_attempt_id"]
    request_session = scope["session_id"]
    if session_kind != "same":
        with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
            original = db.get(LearningSession, scope["session_id"])
            other = LearningSession(
                user_id=original.user_id, course_id=original.course_id,
                content_version_id=original.content_version_id,
                course_path_binding_id=original.course_path_binding_id,
                stage_source_id=(
                    original.stage_source_id if session_kind == "other_pinned" else None
                ),
            )
            db.add(other)
            db.flush()
            request_session = other.id
    payload = {
        **first_payload, "session_id": request_session, "client_request_id": str(uuid4()),
    }
    if session_kind == "other_unpinned":
        before_binding = client.get(
            f"/api/v1/learning/sessions/{request_session}/stage-attempts/{attempt_id}"
        )
        assert before_binding.status_code == 404
    current = client.post("/api/v1/stages/assemble", json=payload)
    assert current.status_code == 409
    assert current.json()["detail"] == {
        "code": "stage_attempt_in_progress", "stage_attempt_id": attempt_id,
    }
    restored = client.get(
        f"/api/v1/learning/sessions/{request_session}/stage-attempts/{attempt_id}"
    )
    assert restored.status_code == 200, restored.json()
    submitted = client.post(f"/api/v1/learning/sessions/{request_session}/attempts", json={
        "client_event_id": "recovery-test:" + str(uuid4()),
        "stage_attempt_id": attempt_id,
        "question_source_id": first.json()["question_source_ids"][0],
        "response": "A",
    })
    assert submitted.status_code == 201, submitted.json()
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        attempt = db.get(StageAttempt, attempt_id)
        attempt.completed_at = utc_now()
        attempt.passed = False
        db.add(LearningEvent(
            session_id=scope["session_id"], user_id=scope["actor"].user_id,
            event_type="remediation_completed", payload={"stage_attempt_id": attempt_id},
        ))
    replay = client.post("/api/v1/stages/assemble", json=payload)
    assert replay.status_code == 409, replay.json()
    assert replay.json()["detail"] == {
        "code": "stage_request_already_assembled", "stage_attempt_id": attempt_id,
    }
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 1


def test_other_event_type_with_matching_id_is_not_treated_as_receipt(scope):
    payload = scope["request"]
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        db.add(LearningEvent(
            session_id=scope["session_id"], user_id=scope["actor"].user_id,
            event_type="checkpoint_attempted",
            client_event_id="stage-assembly:" + payload["client_request_id"], payload={},
        ))
    result = scope["client"].post("/api/v1/stages/assemble", json=payload)
    assert result.status_code == 409
    assert result.json()["detail"]["code"] == "client_event_id_conflict"
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 0


def test_failed_assembly_does_not_commit_request_marker(scope, monkeypatch):
    client, payload = scope["client"], scope["request"]
    with monkeypatch.context() as patch:
        patch.setattr(learning_api, "_question_candidates", lambda *_args, **_kwargs: [])
        failed = client.post("/api/v1/stages/assemble", json=payload)
    assert failed.status_code == 409, failed.json()
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        events = list(db.scalars(select(LearningEvent).where(
            LearningEvent.user_id == scope["actor"].user_id,
            LearningEvent.client_event_id == "stage-assembly:" + payload["client_request_id"],
        )))
        assert events == []
    recovered = client.post("/api/v1/stages/assemble", json=payload)
    assert recovered.status_code == 200, recovered.json()


def test_failure_after_attempt_flush_rolls_back_both_attempt_and_marker(scope, monkeypatch):
    client, payload = scope["client"], scope["request"]

    def fail_after_flush(*_args):
        raise RuntimeError("synthetic failure after attempt flush")

    with monkeypatch.context() as patch:
        patch.setattr(learning_api, "_finish_stage_assembly_request", fail_after_flush)
        with pytest.raises(RuntimeError, match="synthetic failure after attempt flush"):
            client.post("/api/v1/stages/assemble", json=payload)
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 0
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.user_id == scope["actor"].user_id,
            LearningEvent.client_event_id == "stage-assembly:" + payload["client_request_id"],
        )) == 0
    recovered = client.post("/api/v1/stages/assemble", json=payload)
    assert recovered.status_code == 200, recovered.json()


@pytest.mark.parametrize("kind", ["diagnostic", "chapter"])
@pytest.mark.parametrize("v3", [False, True])
@pytest.mark.parametrize("legacy_unpinned_owner", [False, True])
def test_final_review_paths_record_and_replay_the_same_attempt(
    scope, monkeypatch, kind, v3, legacy_unpinned_owner
):
    # Exercise the legacy final-review routes in a synthetic non-school course;
    # the school course intentionally quarantines these old question pools.
    scope["client"].app.state.settings.school_final_course_id = None
    stage_source_id = (
        FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        if kind == "diagnostic" else FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX + "1"
    )
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        session = LearningSession(
            user_id=scope["actor"].user_id, course_id=scope["page"].course_id,
            content_version_id=scope["page"].content_version_id,
            course_path_binding_id=scope["page"].course_path_binding_id,
            stage_source_id=None if legacy_unpinned_owner else stage_source_id,
        )
        db.add(session)
        db.flush()
        session_id = session.id
    source_ids = [f"Q-FINAL-FIXTURE-{index}" for index in range(20)]
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        point = db.scalar(select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == scope["page"].content_version_id,
            KnowledgePoint.source_id == "KP-RECOVERY-ID",
        ))
        for source_id in source_ids:
            question = Question(
                content_version_id=scope["page"].content_version_id, source_id=source_id,
                source_type="fixture", chapter="fixture", question_type="single_choice",
                prompt="fixture", standard_answer="A", review_status="approved",
            )
            db.add(question)
            db.flush()
            db.add_all([
                QuestionKnowledgePoint(question_id=question.id, knowledge_point_id=point.id),
                QuestionGovernance(
                    content_version_id=scope["page"].content_version_id, question_id=question.id,
                    standardized_type="single_choice", auto_score_eligibility="eligible",
                    source_governance_status="approved", default_pool_eligible=True,
                ),
            ])
    candidates = [SimpleNamespace(source_id=source_id, difficulty=("基础", "核心", "进阶")[i % 3])
                  for i, source_id in enumerate(source_ids)]
    monkeypatch.setattr(learning_api, "final_review_v3_enabled", lambda *_args, **_kwargs: v3)
    monkeypatch.setattr(learning_api, "_final_review_chapter_orders", lambda *_args, **_kwargs: [1])
    monkeypatch.setattr(
        learning_api, "_final_review_candidates_by_chapter",
        lambda *_args, **_kwargs: {1: candidates},
    )
    monkeypatch.setattr(learning_api, "question_candidate_capacity", lambda _candidates: 20)
    monkeypatch.setattr(
        learning_api, "assemble_balanced_final_review_questions",
        lambda *_args, **_kwargs: source_ids,
    )
    monkeypatch.setattr(
        learning_api, "assemble_chapter_practice_questions", lambda *_args, **_kwargs: source_ids
    )
    monkeypatch.setattr(
        learning_api, "assemble_final_review_v3_chapter_practice_questions",
        lambda *_args, **_kwargs: source_ids,
    )
    monkeypatch.setattr(
        learning_api, "_final_review_v3_chapter_practice_evidence",
        lambda *_args, **_kwargs: (set(), set(), set()),
    )
    monkeypatch.setattr(
        learning_api, "final_review_v3_chapter_band_capacities",
        lambda _candidates: {"basic": 7, "core": 7, "advanced": 6},
    )
    composition = FinalReviewComposition(
        question_source_ids=tuple(source_ids), type_group_counts={"objective": 20},
        standardized_type_counts={"single_choice": 20}, review_band_counts={"core": 20},
        estimated_minutes=20, composition_digest="a" * 64,
    )
    monkeypatch.setattr(
        learning_api, "_assemble_final_review_v3_composition",
        lambda *_args, **_kwargs: (composition, {"candidate_pool_identity": {}}),
    )
    monkeypatch.setattr(
        learning_api, "_validated_final_review_v3_snapshot",
        lambda *_args, stage_attempt, **_kwargs: {
            "blueprint_source_id": stage_attempt.blueprint_source_id,
            "composition_digest": "a" * 64,
            "question_source_ids": stage_attempt.question_source_ids,
            "random_seed": stage_attempt.random_seed,
            "candidate_pool_identity": {},
        },
    )
    monkeypatch.setattr(
        learning_api, "final_review_v3_question_source_ids",
        lambda _db, stage_attempt: tuple(stage_attempt.question_source_ids),
    )
    payload = {
        "session_id": session_id, "stage_source_id": stage_source_id,
        **({} if legacy_unpinned_owner else {"client_request_id": str(uuid4())}),
        **({"chapter_order": 1, "question_count": 20} if kind == "chapter" else {}),
    }
    first = scope["client"].post("/api/v1/stages/assemble", json=payload)
    assert first.status_code == 200, first.json()
    if not legacy_unpinned_owner:
        replay = scope["client"].post("/api/v1/stages/assemble", json=payload)
        assert replay.status_code == 409, replay.json()
        assert replay.json()["detail"] == {
            "code": "stage_request_already_assembled",
            "stage_attempt_id": first.json()["stage_attempt_id"],
        }
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        unpinned = LearningSession(
            user_id=scope["actor"].user_id, course_id=scope["page"].course_id,
            content_version_id=scope["page"].content_version_id,
            course_path_binding_id=scope["page"].course_path_binding_id,
            stage_source_id=stage_source_id if legacy_unpinned_owner else None,
        )
        db.add(unpinned)
        db.flush()
        unpinned_id = unpinned.id
    attempt_id = first.json()["stage_attempt_id"]
    before = scope["client"].get(
        f"/api/v1/learning/sessions/{unpinned_id}/stage-attempts/{attempt_id}"
    )
    assert before.status_code == 404
    other_payload = {
        **payload, "session_id": unpinned_id, "client_request_id": str(uuid4()),
    }
    existing = scope["client"].post("/api/v1/stages/assemble", json=other_payload)
    assert existing.status_code == 409, existing.json()
    assert existing.json()["detail"]["code"] == "stage_attempt_in_progress"
    assert existing.json()["detail"]["stage_attempt_id"] == first.json()["stage_attempt_id"]
    if kind == "diagnostic" and v3:
        assert existing.json()["detail"]["composition_digest"] == "a" * 64
    restored = scope["client"].get(
        f"/api/v1/learning/sessions/{unpinned_id}/stage-attempts/{attempt_id}"
    )
    assert restored.status_code == 200, restored.json()
    submitted = scope["client"].post(f"/api/v1/learning/sessions/{unpinned_id}/attempts", json={
        "client_event_id": "final-recovery-test:" + str(uuid4()),
        "stage_attempt_id": attempt_id, "question_source_id": source_ids[0], "response": "A",
    })
    assert submitted.status_code == 201, submitted.json()
    other_replay = scope["client"].post("/api/v1/stages/assemble", json=other_payload)
    assert other_replay.status_code == 409, other_replay.json()
    assert other_replay.json()["detail"] == {
        "code": "stage_request_already_assembled",
        "stage_attempt_id": first.json()["stage_attempt_id"],
    }
    if kind == "diagnostic" and not v3 and legacy_unpinned_owner:
        # A receipt must not turn an explicitly different 408 path into a final-review path.
        with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
            owner = db.get(LearningSession, session_id)
            different_path = LearningPath(
                user_id=owner.user_id, course_id=owner.course_id,
                content_version_id=owner.content_version_id,
                course_path_binding_id=owner.course_path_binding_id, path_type="exam_408",
            )
            db.add(different_path)
            db.flush()
            owner.learning_path_id = different_path.id
        denied = scope["client"].get(
            f"/api/v1/learning/sessions/{unpinned_id}/stage-attempts/{attempt_id}"
        )
        assert denied.status_code == 404


def test_same_request_on_two_devices_creates_one_attempt(scope, school):
    client, payload = scope["client"], scope["request"]
    second_token = "synthetic-device-" + uuid4().hex
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        db.add(AccessToken(
            user_id=scope["actor"].user_id, label="synthetic-second-device",
            token_digest=digest_access_token(second_token, FIXTURE_PEPPER),
            expires_at=utc_now() + timedelta(hours=1),
        ))
    barrier = Barrier(2)

    def post(token):
        barrier.wait(timeout=10)
        return client.post(
            "/api/v1/stages/assemble", json=payload,
            headers={"Authorization": "Bearer " + token},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(post, (school["tokens"][0], second_token)))
    assert sorted(result.status_code for result in results) == [200, 409]
    created = next(result.json() for result in results if result.status_code == 200)
    replay = next(result.json()["detail"] for result in results if result.status_code == 409)
    assert replay["code"] == "stage_request_already_assembled"
    assert replay["stage_attempt_id"] == created["stage_attempt_id"]
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 1


@pytest.mark.parametrize("pointer", ["missing", "other_student"])
def test_corrupt_replay_marker_does_not_create_or_return_an_unowned_attempt(scope, pointer):
    client, payload = scope["client"], scope["request"]
    assert client.post("/api/v1/stages/assemble", json=payload).status_code == 200
    with scope["actors"]["pg"]["admin"].session_factory.begin() as db:
        event = db.scalar(select(LearningEvent).where(
            LearningEvent.user_id == scope["actor"].user_id,
            LearningEvent.client_event_id == "stage-assembly:" + payload["client_request_id"],
        ))
        invalid_id = str(uuid4())
        if pointer == "other_student":
            other_session = LearningSession(
                user_id=scope["actors"]["other"].user_id, course_id=scope["page"].course_id,
                content_version_id=scope["page"].content_version_id,
                course_path_binding_id=scope["page"].course_path_binding_id,
                stage_source_id="STG-01-1",
            )
            db.add(other_session)
            db.flush()
            db.add(StageAttempt(
                id=invalid_id, session_id=other_session.id, user_id=other_session.user_id,
                course_id=other_session.course_id,
                content_version_id=other_session.content_version_id,
                course_path_binding_id=other_session.course_path_binding_id,
                stage_source_id="STG-01-1", path_type="beginner", blueprint_source_id="TB-01-1",
                attempt_number=1, random_seed=1, question_source_ids=[],
            ))
        event.payload = {**event.payload, "stage_attempt_id": invalid_id}
    replay = client.post("/api/v1/stages/assemble", json=payload)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "stage_assembly_request_invalid"
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(StageAttempt.id)).where(
            StageAttempt.user_id == scope["actor"].user_id,
            StageAttempt.course_id == scope["page"].course_id,
        )) == 1


def test_legacy_request_still_works_without_a_new_marker(scope):
    request = {key: value for key, value in scope["request"].items() if key != "client_request_id"}
    response = scope["client"].post("/api/v1/stages/assemble", json=request)
    assert response.status_code == 200, response.json()
    with scope["actors"]["pg"]["admin"].session_factory() as db:
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.user_id == scope["actor"].user_id,
            LearningEvent.event_type == "stage_assembly_request",
        )) == 0
