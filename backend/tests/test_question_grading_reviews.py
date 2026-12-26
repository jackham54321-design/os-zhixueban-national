from __future__ import annotations

import importlib.util
import inspect as source_inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from test_content_review_qa_authorization import _configure_signed_ledger
from test_learning_model_grading import (
    FakeModelGateway,
    _assign_current_student_recheck,
    _attempt_rubric_assembly,
    _prepare_rubric_question,
)

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    Role,
    Rubric,
    StageBlueprint,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning import grading_reviews
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    FinalReviewComposition,
    final_review_v3_composition_digest,
)
from os_agent_system.modules.learning.grading import (
    RUBRIC_GRADING_PROMPT_VERSION,
    rubric_grading_input_hash,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningSession,
    MasteryInheritanceRecheckAssignment,
    MasteryState,
    QuestionAttempt,
    QuestionGradingReviewDecision,
    ReviewSchedule,
    StageAttempt,
    WrongBookEntry,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/c5e7f9a1b3d4_question_grading_review_decisions.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "question_grading_review_decisions_migration",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create_wrong_book_entries_table(connection: object) -> None:
    connection.execute(  # type: ignore[attr-defined]
        text(
            "CREATE TABLE wrong_book_entries ("
            "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, course_id TEXT NOT NULL, "
            "content_version_id TEXT NOT NULL, question_source_id TEXT NOT NULL, "
            "CONSTRAINT uq_wrong_book_entries_user_id "
            "UNIQUE (user_id, content_version_id, question_source_id))"
        )
    )


def _teacher_headers(
    client: TestClient,
    database: Database,
    *,
    course_id: str,
    label: str,
) -> dict[str, str]:
    token = f"osa_grading_teacher_{label}_0123456789abcdef"
    pepper = client.app.state.settings.resolved_auth_token_pepper
    assert pepper
    with database.session_factory.begin() as session:
        teacher = User(display_name=f"评分教师-{label}")
        role = session.scalar(select(Role).where(Role.code == "teacher"))
        if role is None:
            role = Role(code="teacher", name="教师")
            session.add(role)
        session.add(teacher)
        session.flush()
        session.add_all(
            [
                UserRole(
                    user_id=teacher.id,
                    role_id=role.id,
                    scope_type="course",
                    scope_id=course_id,
                ),
                AccessToken(
                    user_id=teacher.id,
                    label=f"grading-review-{label}",
                    token_digest=digest_access_token(token, pepper),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )
    return {"Authorization": f"Bearer {token}"}


def _submit_pending_attempt(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> dict[str, object]:
    _prepare_rubric_question(database, seeded_ids)
    _assign_current_student_recheck(database, seeded_ids)
    client.app.state.model_gateway = FakeModelGateway(
        '{"score":0.8,"review_required":true,"feedback_codes":["needs_teacher"]}'
    )
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200
    attempted = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "pending-teacher-grading-1",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert attempted.status_code == 201
    return {
        "session_id": session_id,
        "stage_attempt_id": assembly["stage_attempt_id"],
        **attempted.json(),
    }


def _pending_scoring_evidence(
    session: Session,
    *,
    learning_session: LearningSession,
    question: Question,
    rubric: Rubric,
    response: str,
) -> dict[str, object]:
    input_hash = rubric_grading_input_hash(
        question_prompt=question.prompt,
        question_type=question.question_type,
        standard_answer=question.standard_answer or "",
        response=response,
        total_points=float(rubric.total_points),
        scoring_points=rubric.scoring_points,
        key_terms=rubric.key_terms,
        unacceptable_errors=rubric.unacceptable_errors,
        auto_scoring_advice=rubric.auto_scoring_advice,
    )
    interaction = AiInteraction(
        user_id=learning_session.user_id,
        session_id=learning_session.id,
        content_version_id=learning_session.content_version_id,
        course_id=learning_session.course_id,
        course_path_binding_id=learning_session.course_path_binding_id,
        path_type="beginner",
        purpose="short_answer_grading",
        provider="test",
        model_name="test",
        prompt_version=RUBRIC_GRADING_PROMPT_VERSION,
        input_hash=input_hash,
        output_text=None,
        structured_output={"score": 0.8, "review_required": True, "feedback_codes": []},
        no_hit=False,
        review_status="pending_teacher",
    )
    session.add(interaction)
    session.flush()
    return {
        "authority": "model_pending_teacher",
        "rubric_id": rubric.id,
        "ai_interaction_id": interaction.id,
        "input_hash": input_hash,
        "provisional_score": 0.8,
        "model_review_required": True,
        "feedback_codes": [],
        "grading_snapshot": {
            "question": {
                "id": question.id,
                "prompt": question.prompt,
                "question_type": question.question_type,
                "standard_answer": question.standard_answer or "",
            },
            "rubric": {
                "id": rubric.id,
                "total_points": float(rubric.total_points),
                "scoring_points": rubric.scoring_points,
                "key_terms": rubric.key_terms,
                "unacceptable_errors": rubric.unacceptable_errors,
                "auto_scoring_advice": rubric.auto_scoring_advice,
                "review_status": rubric.review_status,
            },
            "response": response,
        },
    }


def _controlled_grading_v3_snapshot(
    *,
    content_version_id: str,
    question_source_ids: list[str],
    random_seed: int,
    standardized_type_counts: dict[str, int],
    type_group_counts: dict[str, int],
) -> dict[str, object]:
    identity = {
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_sha256": "a" * 64,
    }
    review_band_counts = {"core": len(question_source_ids)}
    return {
        "algorithm_version": "final-review-v3",
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_identity": {
            "content_version_id": content_version_id,
            **identity,
        },
        "chapter_orders": [1],
        "composition_digest": final_review_v3_composition_digest(
            content_version_identity=identity,
            question_source_ids=question_source_ids,
            random_seed=random_seed,
            review_band_counts=review_band_counts,
            standardized_type_counts=standardized_type_counts,
            type_group_counts=type_group_counts,
        ),
        "estimated_minutes": 5,
        "question_source_ids": question_source_ids,
        "random_seed": random_seed,
        "review_band_counts": review_band_counts,
        "standardized_type_counts": standardized_type_counts,
        "type_group_counts": type_group_counts,
    }


def _install_controlled_grading_v3_reassembly(
    monkeypatch: pytest.MonkeyPatch,
    *,
    expected_content_version_id: str,
    question_source_ids: list[str],
    standardized_type_counts: dict[str, int],
    type_group_counts: dict[str, int],
) -> None:
    def reassemble(
        db: object,
        request: object,
        *,
        content_version_id: str,
        random_seed: int,
    ) -> tuple[FinalReviewComposition, dict[str, object]]:
        del db, request
        assert content_version_id == expected_content_version_id
        snapshot = _controlled_grading_v3_snapshot(
            content_version_id=content_version_id,
            question_source_ids=question_source_ids,
            random_seed=random_seed,
            standardized_type_counts=standardized_type_counts,
            type_group_counts=type_group_counts,
        )
        return (
            FinalReviewComposition(
                question_source_ids=tuple(question_source_ids),
                type_group_counts=type_group_counts,
                standardized_type_counts=standardized_type_counts,
                review_band_counts={"core": len(question_source_ids)},
                estimated_minutes=5,
                composition_digest=str(snapshot["composition_digest"]),
            ),
            snapshot,
        )

    monkeypatch.setattr(
        learning_api,
        "_assemble_final_review_v3_composition",
        reassemble,
    )


def _enable_v3_pending_diagnostic(
    database: Database,
    seeded_ids: dict[str, str],
    pending: dict[str, object],
) -> None:
    with database.session_factory.begin() as session:
        learning_session = session.get(LearningSession, str(pending["session_id"]))
        stage_attempt = session.get(StageAttempt, str(pending["stage_attempt_id"]))
        assert learning_session is not None and stage_attempt is not None
        learning_session.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        stage_attempt.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        stage_attempt.path_type = "final_review"
        stage_attempt.blueprint_source_id = FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        stage_attempt.question_source_ids = ["Q-0001"]
        stage_attempt.composition_snapshot = _controlled_grading_v3_snapshot(
            content_version_id=seeded_ids["content_version_id"],
            question_source_ids=["Q-0001"],
            random_seed=stage_attempt.random_seed,
            standardized_type_counts={"简答题": 1},
            type_group_counts={"expression": 1},
        )
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None
        attempt.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        interaction = session.get(
            AiInteraction,
            str(attempt.scoring_evidence["ai_interaction_id"]),
        )
        assert interaction is not None
        interaction.path_type = "final_review"

        governance_rows = list(session.scalars(select(QuestionGovernance)))
        assert governance_rows
        for governance in governance_rows:
            governance.review_difficulty_band = "core"
            governance.standardized_type = "选择题"
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        assert question is not None
        question_governance = session.scalar(
            select(QuestionGovernance).where(
                QuestionGovernance.question_id == question.id
            )
        )
        assert question_governance is not None
        question_governance.standardized_type = "简答题"

        memory_point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-99-001")
        )
        assert memory_point is not None
        memory_point.chapter_order = 2
        memory_point.chapter = "内存管理"
        memory_stage = LearningStage(
            content_version_id=seeded_ids["content_version_id"],
            source_id="STG-01-2",
            stage_order=2,
            chapter_order=2,
            chapter="内存管理",
            difficulty_level="基础",
            objective="掌握内存管理基础",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(memory_stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=seeded_ids["content_version_id"],
                    stage_id=memory_stage.id,
                    knowledge_point_id=memory_point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="TB-01-2",
                    stage_id=memory_stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def test_pending_model_grade_has_no_learning_side_effects_and_teacher_can_resolve(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    assert pending["review_status"] == "pending_teacher"
    assert pending["score"] is None
    assert pending["mastery"] == []
    with database.session_factory() as session:
        assert session.scalar(select(MasteryState)) is None
        recheck_statuses = session.scalars(
            text("SELECT status FROM mastery_inheritance_recheck_assignments")
        ).all()
        assert recheck_statuses == ["assigned"]
        attempt = session.scalar(select(QuestionAttempt))
        assert attempt is not None
        attempt_id = attempt.id
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.review_status == "pending_teacher"

    teacher_headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="allowed"
    )
    listed = client.get(
        f"/api/v1/teacher/question-grading-reviews?course_id={seeded_ids['course_id']}&limit=1",
        headers=teacher_headers,
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["question_attempt_id"] == attempt_id
    assert listed.json()["items"][0]["provisional_score"] == 0.8
    assert listed.json()["items"][0]["response"] == "进程是程序动态执行的一次过程，并保存独立状态。"
    assert listed.json()["next_cursor"] is None
    assert client.get(
        f"/api/v1/teacher/question-grading-reviews?course_id={seeded_ids['course_id']}&limit=101",
        headers=teacher_headers,
    ).status_code == 422
    inbox = client.get("/api/v1/teacher/inbox", headers=teacher_headers)
    assert inbox.status_code == 200
    assert any(
        item["kind"] == "question_grading_review" and item["pending_count"] == 1
        for item in inbox.json()
    )
    blocked_evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": pending["session_id"],
            "stage_attempt_id": pending["stage_attempt_id"],
        },
    )
    assert blocked_evaluation.status_code == 409
    assert (
        blocked_evaluation.json()["detail"]["code"]
        == "stage_attempt_contains_unreviewed_question"
    )

    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=teacher_headers,
        json={
            "decision": "override_score",
            "final_score": 0.6,
            "reason": "第二个得分点表述不完整。",
            "request_id": "grading-review-resolve-1",
        },
    )
    assert resolved.status_code == 200
    assert resolved.json()["review_status"] == "teacher_overridden"
    assert resolved.json()["score"] == 0.6
    assert resolved.json()["mastery"][0]["evidence_count"] == 1
    student_replay = client.post(
        f"/api/v1/learning/sessions/{pending['session_id']}/attempts",
        json={
            "client_event_id": "pending-teacher-grading-1",
            "stage_attempt_id": pending["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert student_replay.status_code == 201
    assert student_replay.json()["review_status"] == "teacher_overridden"
    assert student_replay.json()["score"] == 0.6

    replay = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=teacher_headers,
        json={
            "decision": "override_score",
            "final_score": 0.6,
            "reason": "第二个得分点表述不完整。",
            "request_id": "grading-review-resolve-1",
        },
    )
    assert replay.status_code == 200
    assert replay.json() == resolved.json()
    conflicting_replay = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=teacher_headers,
        json={
            "decision": "override_score",
            "final_score": 0.7,
            "reason": "第二个得分点表述不完整。",
            "request_id": "grading-review-resolve-1",
        },
    )
    assert conflicting_replay.status_code == 409
    with database.session_factory() as session:
        mastery = session.scalar(select(MasteryState))
        assert mastery is not None
        assert mastery.evidence_count == 1
        assert session.scalar(select(AiInteraction.review_status)) == "teacher_overridden"
        assert len(session.scalars(select(QuestionGradingReviewDecision)).all()) == 1
        assert session.scalars(
            text("SELECT status FROM mastery_inheritance_recheck_assignments")
        ).all() == ["completed"]


@pytest.mark.parametrize("qa_state", ["active", "revoked", "expired", "cap_exhausted"])
@pytest.mark.parametrize("approved_teacher_draft", [False, True])
def test_course_scoped_teacher_can_list_and_resolve_draft_qa_pending_review(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qa_state: str,
    approved_teacher_draft: bool,
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        active = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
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
        digest = _configure_signed_ledger(
            tmp_path,
            monkeypatch,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            binding_id=draft.id,
            version_id=version.id,
            allowed_tables={
                "learning_sessions": 4,
                "learning_events": 16,
                "stage_attempts": 4,
                "question_attempts": 8,
                "ai_interactions": 8,
                "ai_citations": 32,
                "question_grading_review_decisions": (
                    0 if qa_state == "cap_exhausted" else 4
                ),
                "mastery_states": 16,
                "wrong_book_entries": 8,
                "review_schedules": 16,
            },
            allowed_event_types=[
                "session_started",
                "stage_assembled",
                "question_attempt_recorded",
                "teacher_question_grade_resolved",
            ],
        )
        authorization.intended_delta_sha256 = digest
    client.app.state.model_gateway = FakeModelGateway(
        '{"score":0.8,"review_required":true,"feedback_codes":["needs_teacher"]}'
    )
    created = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert created.status_code == 201
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": created.json()["id"], "stage_source_id": "STG-01-1"},
    )
    assert assembled.status_code == 200
    submitted = client.post(
        f"/api/v1/learning/sessions/{created.json()['id']}/attempts",
        json={
            "client_event_id": "draft-qa-pending",
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert submitted.status_code == 201
    assert submitted.json()["review_status"] == "pending_teacher"
    if approved_teacher_draft:
        with database.session_factory.begin() as session:
            version = session.get(ContentVersion, seeded_ids["content_version_id"])
            assert version is not None
            version.status = "approved"
            version.teacher_approved = True
    with database.session_factory() as session:
        learning_session = session.get(LearningSession, created.json()["id"])
        interaction = session.scalar(select(AiInteraction))
        assert learning_session is not None and interaction is not None
        assert interaction.course_id == learning_session.course_id
        assert interaction.course_path_binding_id == learning_session.course_path_binding_id
        assert interaction.path_type == "beginner"
    if qa_state != "active":
        with database.session_factory.begin() as session:
            current_authorization = session.get(
                ContentReviewQaAuthorization,
                authorization.id,
            )
            assert current_authorization is not None
            if qa_state == "revoked":
                current_authorization.status = "revoked"
            elif qa_state == "expired":
                current_authorization.expires_at = datetime.now(UTC) - timedelta(
                    seconds=1
                )
    with database.session_factory() as session:
        before_counts = {
            "decisions": int(
                session.scalar(select(func.count(QuestionGradingReviewDecision.id))) or 0
            ),
            "mastery": int(session.scalar(select(func.count(MasteryState.id))) or 0),
            "wrong_book": int(
                session.scalar(select(func.count(WrongBookEntry.id))) or 0
            ),
            "schedules": int(session.scalar(select(func.count(ReviewSchedule.id))) or 0),
        }
    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="draft-qa"
    )
    listed = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert [item["question_attempt_id"] for item in listed.json()["items"]] == [
        submitted.json()["id"]
    ]
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{submitted.json()['id']}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.8,
            "reason": "review-QA 教师确认。",
            "request_id": "draft-qa-resolve",
        },
    )
    if qa_state == "active":
        assert resolved.status_code == 200
    else:
        assert resolved.status_code == 409
        assert resolved.json()["detail"]["code"] == (
            "review_qa_delta_limit_reached"
            if qa_state == "cap_exhausted"
            else "content_generation_changed"
        )
        with database.session_factory() as session:
            after_counts = {
                "decisions": int(
                    session.scalar(select(func.count(QuestionGradingReviewDecision.id)))
                    or 0
                ),
                "mastery": int(
                    session.scalar(select(func.count(MasteryState.id))) or 0
                ),
                "wrong_book": int(
                    session.scalar(select(func.count(WrongBookEntry.id))) or 0
                ),
                "schedules": int(
                    session.scalar(select(func.count(ReviewSchedule.id))) or 0
                ),
            }
            attempt = session.get(QuestionAttempt, submitted.json()["id"])
            assert attempt is not None
            assert attempt.review_status == "pending_teacher"
        assert after_counts == before_counts


def test_teacher_resolution_keeps_an_incomplete_v3_diagnostic_open(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    _enable_v3_pending_diagnostic(database, seeded_ids, pending)
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, pending["stage_attempt_id"])
        assert stage_attempt is not None
        stage_attempt.question_source_ids = ["Q-0001", "Q-0002"]
        stage_attempt.composition_snapshot = _controlled_grading_v3_snapshot(
            content_version_id=seeded_ids["content_version_id"],
            question_source_ids=["Q-0001", "Q-0002"],
            random_seed=stage_attempt.random_seed,
            standardized_type_counts={"简答题": 2},
            type_group_counts={"expression": 2},
        )
    _install_controlled_grading_v3_reassembly(
        monkeypatch,
        expected_content_version_id=seeded_ids["content_version_id"],
        question_source_ids=["Q-0001", "Q-0002"],
        standardized_type_counts={"简答题": 2},
        type_group_counts={"expression": 2},
    )
    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="incomplete-v3"
    )
    response = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.8,
            "reason": "确认评分",
            "request_id": "incomplete-v3-resolution",
        },
    )
    assert response.status_code == 200
    with database.session_factory() as session:
        stage_attempt = session.get(StageAttempt, pending["stage_attempt_id"])
        assert stage_attempt is not None
        assert stage_attempt.completed_at is None
        assert not [
            event
            for event in session.scalars(select(LearningEvent))
            if event.event_type == "stage_evaluated"
            and event.payload.get("stage_attempt_id") == stage_attempt.id
        ]


@pytest.mark.parametrize(
    "mutation",
    ["null", "fake", "snapshot_existing_drift", "blueprint_downgrade"],
)
def test_teacher_resolution_rejects_malformed_v3_question_ids_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    _enable_v3_pending_diagnostic(database, seeded_ids, pending)
    _install_controlled_grading_v3_reassembly(
        monkeypatch,
        expected_content_version_id=seeded_ids["content_version_id"],
        question_source_ids=["Q-0001"],
        standardized_type_counts={"简答题": 1},
        type_group_counts={"expression": 1},
    )
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, str(pending["stage_attempt_id"]))
        assert stage_attempt is not None
        if mutation == "null":
            stage_attempt.question_source_ids = None  # type: ignore[assignment]
        elif mutation == "fake":
            stage_attempt.question_source_ids = ["Q-0001", "Q-FAKE"]
        elif mutation == "snapshot_existing_drift":
            stage_attempt.question_source_ids = ["Q-0001", "Q-0002"]
            stage_attempt.composition_snapshot = _controlled_grading_v3_snapshot(
                content_version_id=seeded_ids["content_version_id"],
                question_source_ids=["Q-0001", "Q-0002"],
                random_seed=stage_attempt.random_seed,
                standardized_type_counts={"简答题": 1, "选择题": 1},
                type_group_counts={"expression": 1, "objective": 1},
            )
        else:
            assert mutation == "blueprint_downgrade"
            stage_attempt.blueprint_source_id = "FINAL-REVIEW-V2"
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label=f"malformed-v3-{mutation}",
    )

    response = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.8,
            "reason": "确认评分",
            "request_id": f"malformed-v3-resolution-{mutation}",
        },
    )

    assert response.status_code == 409
    expected_code = (
        "final_review_diagnostic_snapshot_invalid"
        if mutation == "snapshot_existing_drift"
        else (
            "final_review_v3_blueprint_invalid"
            if mutation == "blueprint_downgrade"
            else "final_review_v3_question_ids_invalid"
        )
    )
    assert response.json()["detail"]["code"] == expected_code
    with database.session_factory() as session:
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None
        assert attempt.review_status == "pending_teacher"
        assert session.scalar(select(QuestionGradingReviewDecision)) is None


def test_last_teacher_resolution_completes_v3_once_and_becomes_ready(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    _enable_v3_pending_diagnostic(database, seeded_ids, pending)
    _install_controlled_grading_v3_reassembly(
        monkeypatch,
        expected_content_version_id=seeded_ids["content_version_id"],
        question_source_ids=["Q-0001"],
        standardized_type_counts={"简答题": 1},
        type_group_counts={"expression": 1},
    )
    before = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert before.status_code == 200
    assert before.json()["diagnosis"]["status"] == "awaiting_review"
    assert before.json()["actions"] == []

    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="final-v3"
    )
    request_body = {
        "decision": "approve_score",
        "final_score": 0.8,
        "reason": "最后一道主观题确认完成。",
        "request_id": "final-v3-resolution",
    }
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json=request_body,
    )
    replay = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json=request_body,
    )
    assert resolved.status_code == replay.status_code == 200
    assert replay.json() == resolved.json()

    with database.session_factory() as session:
        stage_attempt = session.get(StageAttempt, str(pending["stage_attempt_id"]))
        assert stage_attempt is not None and stage_attempt.completed_at is not None
        events = [
            event
            for event in session.scalars(select(LearningEvent))
            if event.event_type == "stage_evaluated"
            and event.payload.get("stage_attempt_id") == stage_attempt.id
        ]
        assert len(events) == 1
        facts = events[0].payload["final_review_v3_evidence"]
        assert facts["weighted_average_score"] == pytest.approx(0.8)
        assert facts["chapters"][0]["chapter_order"] == 1

    after = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert after.status_code == 200
    assert after.json()["diagnosis"]["status"] == "ready"
    assert after.json()["actions"]


def test_v3_model_revalidation_rejects_snapshot_drift_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    session_id, status_code, assembly = _attempt_rubric_assembly(client, seeded_ids)
    assert status_code == 200
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, str(assembly["stage_attempt_id"]))
        assert stage_attempt is not None
        learning_session = session.get(LearningSession, session_id)
        assert learning_session is not None
        learning_session.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        stage_attempt.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        stage_attempt.path_type = "final_review"
        stage_attempt.blueprint_source_id = FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        stage_attempt.question_source_ids = ["Q-0001"]
        stage_attempt.composition_snapshot = _controlled_grading_v3_snapshot(
            content_version_id=seeded_ids["content_version_id"],
            question_source_ids=["Q-0001"],
            random_seed=stage_attempt.random_seed,
            standardized_type_counts={"简答题": 1},
            type_group_counts={"expression": 1},
        )
    _install_controlled_grading_v3_reassembly(
        monkeypatch,
        expected_content_version_id=seeded_ids["content_version_id"],
        question_source_ids=["Q-0001"],
        standardized_type_counts={"简答题": 1},
        type_group_counts={"expression": 1},
    )
    gateway = FakeModelGateway(
        '{"score":0.8,"review_required":false,"feedback_codes":[]}'
    )

    def tamper_snapshot_after_model_request() -> None:
        with database.session_factory.begin() as session:
            stage_attempt = session.get(
                StageAttempt,
                str(assembly["stage_attempt_id"]),
            )
            assert stage_attempt is not None
            snapshot = dict(stage_attempt.composition_snapshot)
            candidate_identity = dict(snapshot["candidate_pool_identity"])
            candidate_identity["candidate_pool_sha256"] = "f" * 64
            snapshot["candidate_pool_identity"] = candidate_identity
            snapshot["composition_digest"] = final_review_v3_composition_digest(
                content_version_identity={
                    "blueprint_source_id": str(
                        candidate_identity["blueprint_source_id"]
                    ),
                    "candidate_pool_sha256": str(
                        candidate_identity["candidate_pool_sha256"]
                    ),
                },
                question_source_ids=list(snapshot["question_source_ids"]),
                random_seed=int(snapshot["random_seed"]),
                review_band_counts=dict(snapshot["review_band_counts"]),
                standardized_type_counts=dict(
                    snapshot["standardized_type_counts"]
                ),
                type_group_counts=dict(snapshot["type_group_counts"]),
            )
            stage_attempt.composition_snapshot = snapshot

    gateway.on_generate = tamper_snapshot_after_model_request
    client.app.state.model_gateway = gateway
    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={
            "client_event_id": "v3-model-snapshot-revalidation",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == (
        "final_review_diagnostic_snapshot_invalid"
    )
    with database.session_factory() as session:
        assert session.scalar(select(QuestionAttempt)) is None
        interaction = session.scalar(select(AiInteraction))
        assert interaction is not None
        assert interaction.processing_status == "completed"
        assert interaction.review_status == "pending"
        assert interaction.structured_output is not None
        assert session.scalar(select(MasteryState)) is None


def test_cross_session_v3_pending_review_resolves_completes_and_replays(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    client.app.state.model_gateway = FakeModelGateway(
        '{"score":0.8,"review_required":true,"feedback_codes":[]}'
    )
    owner_session_id, status_code, assembly = _attempt_rubric_assembly(
        client,
        seeded_ids,
    )
    assert status_code == 200
    recovery_session = client.post(
        "/api/v1/learning/sessions",
        json=seeded_ids,
    )
    assert recovery_session.status_code == 201
    recovery_session_id = recovery_session.json()["id"]
    assert recovery_session_id != owner_session_id
    with database.session_factory.begin() as session:
        recovery_record = session.get(LearningSession, recovery_session_id)
        assert recovery_record is not None
        recovery_record.stage_source_id = "STG-01-1"
    submitted = client.post(
        f"/api/v1/learning/sessions/{recovery_session_id}/attempts",
        json={
            "client_event_id": "v3-cross-session-pending",
            "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": "Q-0001",
            "response": "进程是程序动态执行的一次过程，并保存独立状态。",
        },
    )
    assert submitted.status_code == 201
    assert submitted.json()["review_status"] == "pending_teacher"
    pending = {
        "session_id": recovery_session_id,
        "stage_attempt_id": assembly["stage_attempt_id"],
        **submitted.json(),
    }
    _enable_v3_pending_diagnostic(database, seeded_ids, pending)
    with database.session_factory.begin() as session:
        owner_session = session.get(LearningSession, owner_session_id)
        assert owner_session is not None
        owner_session.stage_source_id = FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
    _install_controlled_grading_v3_reassembly(
        monkeypatch,
        expected_content_version_id=seeded_ids["content_version_id"],
        question_source_ids=["Q-0001"],
        standardized_type_counts={"简答题": 1},
        type_group_counts={"expression": 1},
    )
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="cross-session-v3",
    )
    request_body = {
        "decision": "approve_score",
        "final_score": 0.8,
        "reason": "跨会话恢复后的教师确认。",
        "request_id": "cross-session-v3-resolution",
    }

    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{submitted.json()['id']}/resolve",
        headers=headers,
        json=request_body,
    )
    replay = client.post(
        f"/api/v1/teacher/question-grading-reviews/{submitted.json()['id']}/resolve",
        headers=headers,
        json=request_body,
    )

    assert resolved.status_code == replay.status_code == 200
    assert replay.json() == resolved.json()
    with database.session_factory() as session:
        stage_attempt = session.get(StageAttempt, str(assembly["stage_attempt_id"]))
        assert stage_attempt is not None and stage_attempt.completed_at is not None
        assert len(
            [
                item
                for item in session.scalars(select(LearningEvent))
                if item.event_type == "stage_evaluated"
                and item.payload.get("stage_attempt_id") == stage_attempt.id
            ]
        ) == 1


def test_pending_review_resolution_rejects_missing_reason_and_approve_mismatch(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory() as session:
        attempt_id = session.scalar(select(QuestionAttempt.id))
    assert attempt_id is not None
    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="validation"
    )
    missing_reason = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.8,
            "reason": "   ",
            "request_id": "grading-review-invalid-reason",
        },
    )
    assert missing_reason.status_code == 422
    mismatch = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.7,
            "reason": "与量表一致。",
            "request_id": "grading-review-approve-mismatch",
        },
    )
    assert mismatch.status_code == 409


def test_student_and_other_course_teacher_cannot_resolve_a_pending_review(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        attempt_id = session.scalar(select(QuestionAttempt.id))
        other_course = Course(code="OS-OTHER", title="其他课程")
        session.add(other_course)
        session.flush()
        other_course_id = other_course.id
    assert attempt_id is not None
    payload = {
        "decision": "approve_score",
        "final_score": 0.8,
        "reason": "量规得分点均已满足。",
        "request_id": "grading-review-denied",
    }
    assert client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        json=payload,
    ).status_code == 403
    other_headers = _teacher_headers(
        client, database, course_id=other_course_id, label="other-course"
    )
    denied = client.post(
        f"/api/v1/teacher/question-grading-reviews/{attempt_id}/resolve",
        headers=other_headers,
        json=payload,
    )
    assert denied.status_code == 404
    assert denied.json()["detail"]["code"] == "question_grading_review_not_found"


def test_course_drifted_pending_attempt_is_not_listed_or_resolved_cross_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        other_course = Course(code="OS-PENDING-DRIFT", title="漂移课程")
        session.add(other_course)
        session.flush()
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None
        attempt.course_id = other_course.id
        other_course_id = other_course.id

    headers = _teacher_headers(
        client, database, course_id=other_course_id, label="pending-course-drift"
    )
    listed = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": other_course_id},
        headers=headers,
    )
    assert listed.status_code == 404
    assert "进程是程序动态执行" not in listed.text
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "override_score",
            "final_score": 0.5,
            "reason": "跨课程漂移必须拒绝。",
            "request_id": "pending-course-drift",
        },
    )
    assert resolved.status_code == 404
    assert resolved.json()["detail"]["code"] == "question_grading_review_not_found"
    with database.session_factory() as session:
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None and attempt.review_status == "pending_teacher"
        assert session.scalar(select(QuestionGradingReviewDecision)) is None
        assert session.scalar(select(MasteryState)) is None
        assert session.scalar(select(WrongBookEntry)) is None
        assert session.scalar(select(ReviewSchedule)) is None
        assert session.scalar(select(MasteryInheritanceRecheckAssignment.status)) == "assigned"


def test_retired_generation_pending_review_cannot_write_derived_state(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        learning_session = session.get(LearningSession, str(pending["session_id"]))
        assert learning_session is not None
        binding = session.get(
            CoursePathContentBinding,
            learning_session.course_path_binding_id,
        )
        assert binding is not None
        binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=binding.course_id,
                path_type="course_current",
                content_version_id=binding.content_version_id,
                status="active",
            )
        )
    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="retired-generation"
    )

    listed = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "override_score",
            "final_score": 0.2,
            "reason": "退休代际不得写入当前派生状态。",
            "request_id": "retired-generation-review",
        },
    )

    assert listed.status_code == 200
    assert listed.json()["items"] == []
    assert resolved.status_code == 409
    assert resolved.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None and attempt.review_status == "pending_teacher"
        assert session.scalar(select(QuestionGradingReviewDecision)) is None
        assert session.scalar(select(MasteryState)) is None
        assert session.scalar(select(WrongBookEntry)) is None
        assert session.scalar(select(ReviewSchedule)) is None


def test_pending_grading_count_ignores_a1_after_same_version_a2_rebinding(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding is not None
        binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=binding.course_id,
                path_type="course_current",
                content_version_id=binding.content_version_id,
                status="active",
            )
        )

    with database.session_factory() as session:
        counts = grading_reviews.count_pending_question_grading_reviews_by_course(
            session,
            course_ids=[seeded_ids["course_id"]],
        )

    assert counts == {}


def test_pending_review_listing_is_stably_paginated_and_bounded(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        base = session.scalar(select(QuestionAttempt))
        learning_session = session.get(LearningSession, base.session_id) if base else None
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        rubric = (
            session.scalar(
                select(Rubric).where(Rubric.id == base.scoring_evidence["rubric_id"])
            )
            if base
            else None
        )
        assert (
            base is not None
            and learning_session is not None
            and question is not None
            and rubric is not None
        )
        for number, attempted_at in enumerate(
            [datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)],
            start=10,
        ):
            stage = StageAttempt(
                session_id=base.session_id,
                    user_id=base.user_id,
                    course_id=base.course_id,
                    content_version_id=base.content_version_id,
                    course_path_binding_id=learning_session.course_path_binding_id,
                    stage_source_id=base.stage_source_id or "STG-01-1",
                blueprint_source_id="TB-01-1",
                attempt_number=number,
                random_seed=number,
                question_source_ids=["Q-0001"],
            )
            session.add(stage)
            session.flush()
            session.add(
                QuestionAttempt(
                    session_id=base.session_id,
                    user_id=base.user_id,
                    course_id=base.course_id,
                    content_version_id=base.content_version_id,
                    stage_attempt_id=stage.id,
                    stage_source_id=stage.stage_source_id,
                    question_source_id="Q-0001",
                    knowledge_point_source_ids=base.knowledge_point_source_ids,
                    response=f"分页作答 {number}",
                    correct=None,
                    score=None,
                    confidence=None,
                    scoring_method="model_pending_teacher",
                    scoring_version="rubric-grading-v1",
                        scoring_evidence=_pending_scoring_evidence(
                            session,
                            learning_session=learning_session,
                            question=question,
                            rubric=rubric,
                            response=f"分页作答 {number}",
                        ),
                    review_status="pending_teacher",
                    client_event_id=f"pagination-pending-{number}",
                    result_snapshot={},
                    attempted_at=attempted_at,
                )
            )

    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="pagination"
    )
    first = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": seeded_ids["course_id"], "limit": "1"},
        headers=headers,
    )
    assert first.status_code == 200
    first_item = first.json()["items"][0]
    first_cursor = first.json()["next_cursor"]
    assert first_cursor is not None
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{first_item['question_attempt_id']}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": first_item["provisional_score"],
            "reason": "量规得分点均已满足。",
            "request_id": "pagination-resolve-first",
        },
    )
    assert resolved.status_code == 200
    second = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={
            "course_id": seeded_ids["course_id"],
            "limit": "1",
            "cursor": first_cursor,
        },
        headers=headers,
    )
    assert second.status_code == 200
    second_cursor = second.json()["next_cursor"]
    assert second_cursor is not None
    third = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={
            "course_id": seeded_ids["course_id"],
            "limit": "1",
            "cursor": second_cursor,
        },
        headers=headers,
    )
    assert third.status_code == 200
    assert third.json()["next_cursor"] is None
    page_ids = [
        first_item["question_attempt_id"],
        second.json()["items"][0]["question_attempt_id"],
        third.json()["items"][0]["question_attempt_id"],
    ]
    assert len(page_ids) == len(set(page_ids)) == 3
    malformed = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": seeded_ids["course_id"], "cursor": "not-a-cursor"},
        headers=headers,
    )
    assert malformed.status_code == 422
    with database.session_factory.begin() as session:
        other_course = Course(code="OS-PAGINATION-OTHER", title="游标其他课程")
        session.add(other_course)
        session.flush()
        other_course_id = other_course.id
    other_headers = _teacher_headers(
        client, database, course_id=other_course_id, label="pagination-other"
    )
    incompatible = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": other_course_id, "cursor": first_cursor},
        headers=other_headers,
    )
    assert incompatible.status_code == 422
    source = source_inspect.getsource(
        grading_reviews.load_pending_question_grading_reviews
    )
    assert ".limit(limit + 1)" in source
    assert ".order_by(QuestionAttempt.attempted_at, QuestionAttempt.id)" in source
    assert "QuestionAttempt.attempted_at > attempted_at" in source


def test_pending_review_uses_scoring_time_rubric_and_batches_display_loads(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        base_attempt = session.scalar(select(QuestionAttempt))
        questions = {
            question.source_id: question
            for question in session.scalars(
                select(Question).where(
                    Question.source_id.in_(["Q-0001", "Q-0002", "Q-9999"])
                )
            )
        }
        assert base_attempt is not None and set(questions) == {"Q-0001", "Q-0002", "Q-9999"}
        extra_rubrics = [
            Rubric(
                content_version_id=seeded_ids["content_version_id"],
                source_id=f"RUB-{source_id}",
                question_id=questions[source_id].id,
                total_points=10,
                scoring_points={source_id: 10},
                key_terms=[],
                unacceptable_errors=[],
                auto_scoring_advice=None,
                review_status="approved",
            )
            for source_id in ("Q-0002", "Q-9999")
        ]
        session.add_all(extra_rubrics)
        session.flush()
        learning_session = session.get(LearningSession, base_attempt.session_id)
        assert learning_session is not None
        rubric_by_source = {
            rubric.source_id.removeprefix("RUB-"): rubric
            for rubric in extra_rubrics
        }
        for number, source_id in enumerate(("Q-0002", "Q-9999"), start=20):
            stage = StageAttempt(
                session_id=base_attempt.session_id,
                    user_id=base_attempt.user_id,
                    course_id=base_attempt.course_id,
                    content_version_id=base_attempt.content_version_id,
                    course_path_binding_id=learning_session.course_path_binding_id,
                    stage_source_id=base_attempt.stage_source_id or "STG-01-1",
                blueprint_source_id="TB-01-1",
                attempt_number=number,
                random_seed=number,
                question_source_ids=[source_id],
            )
            session.add(stage)
            session.flush()
            session.add(
                QuestionAttempt(
                    session_id=base_attempt.session_id,
                    user_id=base_attempt.user_id,
                    course_id=base_attempt.course_id,
                    content_version_id=base_attempt.content_version_id,
                    stage_attempt_id=stage.id,
                    stage_source_id=stage.stage_source_id,
                    question_source_id=source_id,
                    knowledge_point_source_ids=base_attempt.knowledge_point_source_ids,
                    response=f"批量作答 {source_id}",
                    correct=None,
                    score=None,
                    confidence=None,
                    scoring_method="model_pending_teacher",
                    scoring_version="rubric-grading-v1",
                        scoring_evidence=_pending_scoring_evidence(
                            session,
                            learning_session=learning_session,
                            question=questions[source_id],
                            rubric=rubric_by_source[source_id],
                            response=f"批量作答 {source_id}",
                        ),
                    review_status="pending_teacher",
                    client_event_id=f"batch-pending-{source_id}",
                    result_snapshot={},
                )
            )
    query_count = {"attempts": 0, "questions": 0, "rubrics": 0}

    def count_selects(*args: object) -> None:
        statement = str(args[2])
        if statement.lstrip().upper().startswith("SELECT"):
            query_count["attempts"] += int("FROM question_attempts" in statement)
            query_count["questions"] += int("FROM questions" in statement)
            query_count["rubrics"] += int("FROM rubrics" in statement)

    event.listen(database.engine, "before_cursor_execute", count_selects)
    try:
        with database.session_factory() as session:
            page = grading_reviews.load_pending_question_grading_reviews(
                session,
                course_id=seeded_ids["course_id"],
                limit=3,
                cursor=None,
            )
    finally:
        event.remove(database.engine, "before_cursor_execute", count_selects)

    assert len(page.items) == 3
    assert {item.question_source_id for item in page.items} == {"Q-0001", "Q-0002", "Q-9999"}
    assert {
        item.question_source_id: item.rubric_points for item in page.items
    } == {
        "Q-0001": {"dynamic_execution": 6, "state": 4},
        "Q-0002": {"Q-0002": 10},
        "Q-9999": {"Q-9999": 10},
    }
    assert page.next_cursor is None
    assert query_count == {"attempts": 1, "questions": 1, "rubrics": 1}


def test_pending_review_rejects_missing_malformed_and_mismatched_rubric_evidence(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        attempt = session.scalar(select(QuestionAttempt))
        original = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        wrong = session.scalar(select(Question).where(Question.source_id == "Q-0002"))
        assert attempt is not None and original is not None and wrong is not None
        wrong_question_rubric = Rubric(
            content_version_id=seeded_ids["content_version_id"],
            source_id="RUB-WRONG-QUESTION",
            question_id=wrong.id,
            total_points=10,
            scoring_points={"wrong": 10},
            key_terms=[],
            unacceptable_errors=[],
            auto_scoring_advice=None,
            review_status="approved",
        )
        other_version = ContentVersion(
            label="wrong-rubric-version",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/wrong-rubric.xlsx",
            source_assets="/fixture/wrong-rubric-assets",
        )
        session.add_all([wrong_question_rubric, other_version])
        session.flush()
        cross_version_rubric = Rubric(
            content_version_id=other_version.id,
            source_id="RUB-WRONG-VERSION",
            question_id=original.id,
            total_points=10,
            scoring_points={"wrong": 10},
            key_terms=[],
            unacceptable_errors=[],
            auto_scoring_advice=None,
            review_status="approved",
        )
        session.add(cross_version_rubric)
        session.flush()
        base = {"provisional_score": 0.8, "feedback_codes": []}
        for evidence in (
            base,
            {**base, "rubric_id": ["malformed"]},
            {**base, "rubric_id": cross_version_rubric.id},
            {**base, "rubric_id": wrong_question_rubric.id},
        ):
            attempt.scoring_evidence = evidence
            with pytest.raises(
                grading_reviews.QuestionGradingReviewError,
                match="question_grading_review_evidence_invalid",
            ):
                grading_reviews.load_pending_question_grading_reviews(
                    session,
                    course_id=seeded_ids["course_id"],
                    limit=1,
                    cursor=None,
                )


@pytest.mark.parametrize(
    "mutation",
    [
        "question",
        "rubric",
        "status",
        "duplicate",
        "input_hash",
        "interaction",
        "provisional_score",
        "feedback_codes",
        "model_review_required",
        "authority",
        "structured_output",
    ],
)
def test_pending_review_fails_closed_when_grading_evidence_drifts(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    with database.session_factory.begin() as session:
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        rubric = (
            session.scalar(select(Rubric).where(Rubric.question_id == question.id))
            if question
            else None
        )
        assert attempt is not None and question is not None and rubric is not None
        if mutation == "question":
            question.prompt = "已漂移的评分题目"
        elif mutation == "rubric":
            rubric.scoring_points = {"changed": 10}
        elif mutation == "status":
            rubric.review_status = "pending"
        elif mutation == "duplicate":
            session.add(
                Rubric(
                    content_version_id=rubric.content_version_id,
                    source_id="RUB-DUPLICATE",
                    question_id=rubric.question_id,
                    total_points=10,
                    scoring_points={"duplicate": 10},
                    key_terms=[],
                    unacceptable_errors=[],
                    auto_scoring_advice=None,
                    review_status="approved",
                )
            )
        elif mutation == "input_hash":
            attempt.scoring_evidence = {
                **attempt.scoring_evidence,
                "input_hash": "0" * 64,
            }
        elif mutation == "interaction":
            interaction = session.get(
                AiInteraction, str(attempt.scoring_evidence["ai_interaction_id"])
            )
            assert interaction is not None
            interaction.review_status = "auto_accepted"
        elif mutation == "provisional_score":
            attempt.scoring_evidence = {
                **attempt.scoring_evidence,
                "provisional_score": 0.7,
            }
        elif mutation == "feedback_codes":
            attempt.scoring_evidence = {
                **attempt.scoring_evidence,
                "feedback_codes": ["tampered"],
            }
        elif mutation == "model_review_required":
            attempt.scoring_evidence = {
                **attempt.scoring_evidence,
                "model_review_required": False,
            }
        elif mutation == "authority":
            attempt.scoring_evidence = {
                **attempt.scoring_evidence,
                "authority": "model_auto_accepted",
            }
        else:
            interaction = session.get(
                AiInteraction, str(attempt.scoring_evidence["ai_interaction_id"])
            )
            assert interaction is not None
            interaction.structured_output = {
                "score": 0.7,
                "review_required": True,
                "feedback_codes": ["needs_teacher"],
            }

    headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label=f"drift-{mutation}"
    )
    listed = client.get(
        "/api/v1/teacher/question-grading-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert listed.status_code == 409
    resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "override_score",
            "final_score": 0.5,
            "reason": "证据必须一致。",
            "request_id": f"drift-{mutation}",
        },
    )
    assert resolved.status_code == 409
    assert resolved.json()["detail"]["code"] == "question_grading_review_evidence_invalid"
    with database.session_factory() as session:
        attempt = session.get(QuestionAttempt, str(pending["id"]))
        assert attempt is not None and attempt.review_status == "pending_teacher"
        assert session.scalar(select(QuestionGradingReviewDecision)) is None
        assert session.scalar(select(MasteryState)) is None
        assert session.scalar(select(WrongBookEntry)) is None
        assert session.scalar(select(ReviewSchedule)) is None
        assert session.scalar(select(MasteryInheritanceRecheckAssignment.status)) == "assigned"


@pytest.mark.parametrize("mutation", ["pending", "empty_points", "duplicate"])
def test_rubric_assisted_scoring_requires_one_approved_usable_rubric(
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    _prepare_rubric_question(database, seeded_ids)
    with database.session_factory() as session:
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        rubric = (
            session.scalar(select(Rubric).where(Rubric.question_id == question.id))
            if question
            else None
        )
        governance = (
            session.scalar(
                select(QuestionGovernance).where(
                    QuestionGovernance.question_id == question.id
                )
            )
            if question
            else None
        )
        assert question is not None and rubric is not None and governance is not None
        governance.review_difficulty_band = "core"
        if mutation == "pending":
            rubric.review_status = "pending"
        elif mutation == "empty_points":
            rubric.scoring_points = {}
        else:
            session.add(
                Rubric(
                    content_version_id=rubric.content_version_id,
                    source_id="RUB-DUPLICATE-REQUIRE",
                    question_id=rubric.question_id,
                    total_points=10,
                    scoring_points={"duplicate": 10},
                    key_terms=[],
                    unacceptable_errors=[],
                    auto_scoring_advice=None,
                    review_status="approved",
                )
            )
            session.flush()
        with pytest.raises(HTTPException, match="usable_question_rubric_missing"):
            learning_api._require_rubric(
                session,
                content_version_id=seeded_ids["content_version_id"],
                question=question,
            )


def test_low_scores_keep_wrong_book_entries_isolated_by_course(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    first_headers = _teacher_headers(
        client, database, course_id=seeded_ids["course_id"], label="wrong-book-first"
    )
    first_resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=first_headers,
        json={
            "decision": "override_score",
            "final_score": 0.2,
            "reason": "教师确认该题未达到得分点。",
            "request_id": "wrong-book-first-course",
        },
    )
    assert first_resolved.status_code == 200
    with database.session_factory.begin() as session:
        first_attempt = session.get(QuestionAttempt, str(pending["id"]))
        first_session = session.get(LearningSession, str(pending["session_id"]))
        assert first_attempt is not None and first_session is not None
        second_course = Course(code="OS-WRONG-BOOK-SECOND", title="错题隔离第二课程")
        session.add(second_course)
        session.flush()
        second_course.current_content_version_id = first_session.content_version_id
        second_binding = CoursePathContentBinding(
            course_id=second_course.id,
            path_type="course_current",
            content_version_id=first_session.content_version_id,
            status="active",
        )
        session.add(second_binding)
        session.flush()
        second_session = LearningSession(
            user_id=first_session.user_id,
            course_id=second_course.id,
            content_version_id=first_session.content_version_id,
            course_path_binding_id=second_binding.id,
            learning_path_id=None,
            stage_source_id=first_session.stage_source_id,
            current_chapter=None,
            last_position={},
        )
        session.add(second_session)
        session.flush()
        second_stage = StageAttempt(
            session_id=second_session.id,
            user_id=second_session.user_id,
            course_id=second_course.id,
            content_version_id=second_session.content_version_id,
            course_path_binding_id=second_binding.id,
            path_type="beginner",
            stage_source_id=first_attempt.stage_source_id or "STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=[first_attempt.question_source_id],
            composition_snapshot=None,
        )
        session.add(second_stage)
        session.flush()
        question = session.scalar(select(Question).where(Question.source_id == "Q-0001"))
        rubric = (
            session.scalar(select(Rubric).where(Rubric.question_id == question.id))
            if question
            else None
        )
        assert question is not None and rubric is not None
        second_response = str(first_attempt.response)
        second_attempt = QuestionAttempt(
            session_id=second_session.id,
            user_id=second_session.user_id,
            course_id=second_course.id,
            content_version_id=second_session.content_version_id,
            stage_attempt_id=second_stage.id,
            stage_source_id=second_stage.stage_source_id,
            question_source_id=first_attempt.question_source_id,
            knowledge_point_source_ids=first_attempt.knowledge_point_source_ids,
            response=second_response,
            correct=None,
            score=None,
            confidence=None,
            scoring_method="model_pending_teacher",
            scoring_version="rubric-grading-v1",
            scoring_evidence=_pending_scoring_evidence(
                session,
                learning_session=second_session,
                question=question,
                rubric=rubric,
                response=second_response,
            ),
            review_status="pending_teacher",
            client_event_id="wrong-book-second-course",
            result_snapshot={},
        )
        session.add(second_attempt)
        session.flush()
        second_course_id = second_course.id
        second_attempt_id = second_attempt.id
    second_headers = _teacher_headers(
        client, database, course_id=second_course_id, label="wrong-book-second"
    )
    second_resolved = client.post(
        f"/api/v1/teacher/question-grading-reviews/{second_attempt_id}/resolve",
        headers=second_headers,
        json={
            "decision": "override_score",
            "final_score": 0.2,
            "reason": "第二课程教师也确认低分。",
            "request_id": "wrong-book-second-course",
        },
    )
    assert second_resolved.status_code == 200
    with database.session_factory() as session:
        entries = list(session.scalars(select(WrongBookEntry).order_by(WrongBookEntry.course_id)))
        assert len(entries) == 2
        assert {entry.course_id for entry in entries} == {
            seeded_ids["course_id"],
            second_course_id,
        }
        assert {entry.last_attempt_id for entry in entries} == {
            str(pending["id"]),
            second_attempt_id,
        }
        assert {entry.error_count for entry in entries} == {1}


def test_question_grading_review_migration_head_roundtrip_and_safe_downgrade(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    assert migration.revision == "c5e7f9a1b3d4"
    assert migration.down_revision == "f4a6c8e0b2d3"
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE courses (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE question_attempts (id TEXT PRIMARY KEY)"))
        _create_wrong_book_entries_table(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        columns = {
            row["name"]
            for row in inspect(connection).get_columns(
                "question_grading_review_decisions"
            )
        }
        assert {
            "question_attempt_id",
            "course_id",
            "teacher_user_id",
            "decision",
            "provisional_score",
            "final_score",
            "reason",
            "request_id",
            "decided_at",
        } <= columns
        assert {
            item["name"]
            for item in inspect(connection).get_indexes(
                "question_grading_review_decisions"
            )
        } == {
            "ix_question_grading_review_decisions_course_id",
            "ix_question_grading_review_decisions_teacher_user_id",
        }
        assert {
            tuple(constraint["column_names"])
            for constraint in inspect(connection).get_unique_constraints(
                "wrong_book_entries"
            )
        } == {("user_id", "course_id", "content_version_id", "question_source_id")}
        migration.downgrade()
        assert "question_grading_review_decisions" not in inspect(connection).get_table_names()
        assert {
            tuple(constraint["column_names"])
            for constraint in inspect(connection).get_unique_constraints(
                "wrong_book_entries"
            )
        } == {("user_id", "content_version_id", "question_source_id")}


def test_question_grading_review_migration_rejects_nonempty_downgrade(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE courses (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE question_attempts (id TEXT PRIMARY KEY)"))
        _create_wrong_book_entries_table(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(text("INSERT INTO users (id) VALUES ('teacher')"))
        connection.execute(text("INSERT INTO courses (id) VALUES ('course')"))
        connection.execute(text("INSERT INTO question_attempts (id) VALUES ('attempt')"))
        connection.execute(
            text(
                "INSERT INTO question_grading_review_decisions "
                "(id, question_attempt_id, course_id, teacher_user_id, decision, "
                "provisional_score, final_score, reason, request_id, decided_at) VALUES "
                "('d1', 'attempt', 'course', 'teacher', 'approve_score', 0.8, 0.8, "
                "'reason', 'request', CURRENT_TIMESTAMP)"
            )
        )
        with pytest.raises(
            RuntimeError,
            match="question_grading_review_decisions_downgrade_unsafe",
        ):
            migration.downgrade()


def test_question_grading_review_migration_rejects_wrong_book_downgrade_collision(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE courses (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE question_attempts (id TEXT PRIMARY KEY)"))
        _create_wrong_book_entries_table(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(
            text(
                "INSERT INTO wrong_book_entries "
                "(id, user_id, course_id, content_version_id, question_source_id) VALUES "
                "('w1', 'student', 'course-1', 'content', 'question'), "
                "('w2', 'student', 'course-2', 'content', 'question')"
            )
        )
        with pytest.raises(RuntimeError, match="wrong_book_entries_downgrade_unsafe"):
            migration.downgrade()


def test_authoritative_grading_uses_global_runtime_lock_order(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = _submit_pending_attempt(client, database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="lock-order",
    )
    steps: list[str] = []
    original_identity = learning_api.IdentityDatabaseApi.lock_and_validate_token_subject
    original_course = grading_reviews.acquire_learning_path_authority_lock
    original_session = grading_reviews._lock_grading_learning_session
    original_evidence = grading_reviews.lock_learning_evidence_scope

    def record_identity(
        identity_api: object,
        *,
        access_token_id: str,
        user_id: str,
    ) -> bool:
        steps.append("identity")
        return original_identity(
            identity_api,
            access_token_id=access_token_id,
            user_id=user_id,
        )

    def record_course(*args: object, **kwargs: object) -> None:
        steps.append("course_current")
        original_course(*args, **kwargs)

    def record_session(*args: object, **kwargs: object) -> LearningSession | None:
        steps.append("session")
        return original_session(*args, **kwargs)

    def record_evidence(*args: object, **kwargs: object) -> None:
        steps.append("evidence")
        original_evidence(*args, **kwargs)

    monkeypatch.setattr(
        learning_api.IdentityDatabaseApi,
        "lock_and_validate_token_subject",
        record_identity,
    )
    monkeypatch.setattr(
        grading_reviews,
        "acquire_learning_path_authority_lock",
        record_course,
    )
    monkeypatch.setattr(
        grading_reviews,
        "_lock_grading_learning_session",
        record_session,
    )
    monkeypatch.setattr(
        grading_reviews,
        "lock_learning_evidence_scope",
        record_evidence,
    )

    response = client.post(
        f"/api/v1/teacher/question-grading-reviews/{pending['id']}/resolve",
        headers=headers,
        json={
            "decision": "approve_score",
            "final_score": 0.8,
            "reason": "锁顺序验证。",
            "request_id": "lock-order-resolution",
        },
    )

    assert response.status_code == 200
    assert steps == ["identity", "course_current", "session", "evidence"]


def test_decision_metadata_does_not_declare_a_redundant_attempt_index() -> None:
    assert "ix_question_grading_review_decisions_question_attempt_id" not in {
        index.name for index in QuestionGradingReviewDecision.__table__.indexes
    }
