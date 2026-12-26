from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import FIXTURE_PEPPER
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    Role,
    StageBlueprint,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.domain import STAGE_EVALUATION_VERSION
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    FinalReviewComposition,
    final_review_v3_composition_digest,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    MasteryState,
    QuestionAttempt,
    Recommendation,
    ReviewSchedule,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.learning.schemas import (
    FinalReviewLegacyRead,
    FinalReviewV3Read,
)


def _user_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
    assert user_id is not None
    return user_id


def _current_binding_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
    assert binding_id is not None
    return binding_id


def _controlled_v3_snapshot(
    *,
    content_version_id: str,
    question_source_ids: list[str],
    random_seed: int,
    chapter_orders: list[int],
) -> dict[str, object]:
    identity = {
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_sha256": "a" * 64,
    }
    review_band_counts = {"core": len(question_source_ids)}
    standardized_type_counts = {
        "选择题": 1,
        "名词解释题": 1,
        "综合题": max(0, len(question_source_ids) - 2),
    }
    standardized_type_counts = {
        key: value for key, value in standardized_type_counts.items() if value
    }
    type_group_counts = {
        "objective": 1,
        "expression": 1,
        "integrated": max(0, len(question_source_ids) - 2),
    }
    type_group_counts = {
        key: value for key, value in type_group_counts.items() if value
    }
    return {
        "algorithm_version": "final-review-v3",
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_identity": {
            "content_version_id": content_version_id,
            **identity,
        },
        "chapter_orders": chapter_orders,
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


@pytest.fixture(autouse=True)
def _controlled_v3_reassembly(monkeypatch: pytest.MonkeyPatch) -> None:
    question_source_ids = ["Q-0001", "Q-0002", "Q-9999"]

    def reassemble(
        db: object,
        request: object,
        *,
        content_version_id: str,
        random_seed: int,
    ) -> tuple[FinalReviewComposition, dict[str, object]]:
        del db, request
        snapshot = _controlled_v3_snapshot(
            content_version_id=content_version_id,
            question_source_ids=question_source_ids,
            random_seed=random_seed,
            chapter_orders=[1, 2],
        )
        return (
            FinalReviewComposition(
                question_source_ids=tuple(question_source_ids),
                type_group_counts={"objective": 1, "expression": 1, "integrated": 1},
                standardized_type_counts={"选择题": 1, "名词解释题": 1, "综合题": 1},
                review_band_counts={"core": 3},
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


def test_legacy_final_review_response_schema_keeps_legitimate_nested_nulls() -> None:
    response = FinalReviewLegacyRead.model_validate(
        {
            "course_id": "course",
            "course_title": "课程",
            "content_version_id": "version",
            "content_version_label": "v1",
            "diagnosis": {
                "status": "needs_diagnosis",
                "required_stage_count": 1,
                "completed_stage_count": 0,
            },
            "anchors": [
                {
                    "stage_source_id": "STG-01-1",
                    "stage_order": 1,
                    "chapter": "章节",
                    "objective": "目标",
                    "status": "not_started",
                    "latest_score": None,
                }
            ],
            "actions": [
                {
                    "kind": "review_route",
                    "title": "复习路线",
                    "reason": "原因",
                    "target_url": "/learn/final",
                    "stage_source_id": None,
                }
            ],
            "practice_chapters": [],
            "algorithm_version": "final-review-v1",
        }
    ).model_dump()

    assert response["anchors"][0]["latest_score"] is None
    assert response["actions"][0]["stage_source_id"] is None
    assert "diagnostic_question_count" not in response
    assert "estimated_minutes" not in response


def test_v3_awaiting_review_is_the_only_empty_official_action_state() -> None:
    payload = {
        "course_id": "course",
        "course_title": "课程",
        "content_version_id": "version",
        "content_version_label": "v3",
        "diagnosis": {
            "status": "awaiting_review",
            "required_stage_count": 8,
            "completed_stage_count": 0,
        },
        "anchors": [
            {
                "stage_source_id": "STG-01-1",
                "stage_order": 1,
                "chapter": "章节",
                "objective": "目标",
                "status": "in_progress",
                "latest_score": None,
            }
        ],
        "actions": [],
        "practice_chapters": [],
        "diagnostic_question_count": 24,
        "estimated_minutes": 50,
        "algorithm_version": "final-review-v3",
    }
    assert FinalReviewV3Read.model_validate(payload).actions == []
    payload["actions"] = [
        {
            "kind": "review_weak_point",
            "title": "不应显示",
            "reason": "尚未确认",
            "target_url": "/learn/points/KP-01",
            "stage_source_id": "STG-01-1",
        }
    ]
    with pytest.raises(
        ValueError, match="final_review_v3_actions_forbidden_while_awaiting"
    ):
        FinalReviewV3Read.model_validate(payload)
    payload["actions"] = []
    payload["diagnosis"] = {**payload["diagnosis"], "status": "ready"}
    with pytest.raises(ValueError, match="final_review_v3_actions_required"):
        FinalReviewV3Read.model_validate(payload)


def _add_memory_anchor(database: Database, seeded_ids: dict[str, str]) -> None:
    with database.session_factory.begin() as session:
        memory_point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-99-001",
            )
        )
        assert memory_point is not None
        memory_point.chapter_order = 2
        memory_point.chapter = "内存管理"
        memory_point.name = "分页地址转换"

        stage = LearningStage(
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
        session.add(stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=seeded_ids["content_version_id"],
                    stage_id=stage.id,
                    knowledge_point_id=memory_point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="TB-01-2",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def _seed_authoritative_v3_diagnostic(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    invalid_standardized_type: bool = False,
) -> tuple[str, str]:
    user_id = _user_id(database, seeded_ids["course_id"])
    binding_id = _current_binding_id(database, seeded_ids["course_id"])
    type_by_question = {
        "Q-0001": "坏题型" if invalid_standardized_type else "选择题",
        "Q-0002": "名词解释题",
        "Q-9999": "综合题",
    }
    evidence_rows = (
        ("Q-0001", "KP-01-001", 0.0, False),
        ("Q-0002", "KP-01-002", 1.0, True),
        ("Q-9999", "KP-99-001", 1.0, True),
    )
    with database.session_factory.begin() as session:
        governance_rows = list(
            session.execute(
                select(QuestionGovernance, Question.source_id)
                .join(Question, Question.id == QuestionGovernance.question_id)
                .where(
                    QuestionGovernance.content_version_id
                    == seeded_ids["content_version_id"]
                )
            ).tuples()
        )
        assert {source_id for _, source_id in governance_rows} == set(type_by_question)
        for governance, source_id in governance_rows:
            governance.standardized_type = type_by_question[source_id]
            governance.review_difficulty_band = "core"

        learning_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        )
        session.add(learning_session)
        session.flush()
        question_source_ids = [row[0] for row in evidence_rows]
        stage_attempt = StageAttempt(
            session_id=learning_session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            path_type="final_review",
            stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            blueprint_source_id=FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
            attempt_number=1,
            random_seed=7,
            question_source_ids=question_source_ids,
            composition_snapshot=_controlled_v3_snapshot(
                content_version_id=seeded_ids["content_version_id"],
                question_source_ids=question_source_ids,
                random_seed=7,
                chapter_orders=[1, 2],
            ),
        )
        session.add(stage_attempt)
        session.flush()
        session.add_all(
            [
                QuestionAttempt(
                    session_id=learning_session.id,
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    stage_attempt_id=stage_attempt.id,
                    stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    question_source_id=question_source_id,
                    knowledge_point_source_ids=[point_source_id],
                    response=f"answer-{question_source_id}",
                    correct=correct,
                    score=score,
                    confidence=None,
                    scoring_method="server_normalized_exact",
                    scoring_version="exact-v1",
                    scoring_evidence={},
                    review_status="not_required",
                    client_event_id=f"v3-evidence-{question_source_id}",
                    result_snapshot={},
                )
                for question_source_id, point_source_id, score, correct in evidence_rows
            ]
        )
        session.add(
            MasteryState(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                knowledge_point_source_id="KP-99-001",
                mastery=0.1,
                evidence_count=1,
            )
        )
        return learning_session.id, stage_attempt.id


def test_v3_explicit_evaluate_replays_one_weighted_event_and_real_actions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    payload = {"session_id": session_id, "stage_attempt_id": stage_attempt_id}

    first = client.post("/api/v1/stages/evaluate", json=payload)
    replay = client.post("/api/v1/stages/evaluate", json=payload)

    assert first.status_code == replay.status_code == 200
    assert first.json()["score"] == pytest.approx(5 / 6)
    assert replay.json() == first.json()
    with database.session_factory() as session:
        events = [
            event
            for event in session.scalars(select(LearningEvent))
            if event.event_type == "stage_evaluated"
            and event.payload.get("stage_attempt_id") == stage_attempt_id
        ]
        assert len(events) == 1
        facts = events[0].payload["final_review_v3_evidence"]
        assert facts["weighted_average_score"] == pytest.approx(5 / 6)
        assert facts["evidence_weight"] == 6
        assert {
            item["chapter_order"]: item["weighted_average_score"]
            for item in facts["chapters"]
        } == pytest.approx({1: 2 / 3, 2: 1.0})

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 200
    body = review.json()
    assert body["diagnosis"]["status"] == "ready"
    assert {
        anchor["chapter"]: anchor["latest_score"] for anchor in body["anchors"]
    } == pytest.approx({"进程管理": 2 / 3, "内存管理": 1.0})
    assert len(body["actions"]) == 3
    assert [action["kind"] for action in body["actions"][:2]] == [
        "review_weak_point",
        "review_weak_point",
    ]
    first_action = body["actions"][0]
    parsed = urlparse(first_action["target_url"])
    assert parsed.path == "/learn/points/KP-01-001"
    assert parse_qs(parsed.query) == {
        "courseId": [seeded_ids["course_id"]],
        "stageId": ["STG-01-1"],
        "pathType": ["final_review"],
    }
    assert "旧" not in first_action["title"]


def test_v3_action_routes_keep_distinct_points_in_the_same_stage(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    with database.session_factory.begin() as session:
        second_attempt = session.scalar(
            select(QuestionAttempt).where(
                QuestionAttempt.stage_attempt_id == stage_attempt_id,
                QuestionAttempt.question_source_id == "Q-0002",
            )
        )
        assert second_attempt is not None
        second_attempt.score = 0.0
        second_attempt.correct = False

    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert evaluated.status_code == 200
    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert review.status_code == 200
    actions = review.json()["actions"]
    assert [action["kind"] for action in actions[:2]] == [
        "review_weak_point",
        "review_weak_point",
    ]
    assert [urlparse(action["target_url"]).path for action in actions[:2]] == [
        "/learn/points/KP-01-002",
        "/learn/points/KP-01-001",
    ]
    assert [
        parse_qs(urlparse(action["target_url"]).query)["stageId"]
        for action in actions[:2]
    ] == [["STG-01-1"], ["STG-01-1"]]


@pytest.mark.parametrize(
    "mutation",
    ["user", "course", "content", "stage", "session"],
)
def test_v3_question_attempt_scope_drift_fails_read_and_replay_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    with database.session_factory.begin() as session:
        attempt = session.scalar(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt_id)
            .order_by(QuestionAttempt.question_source_id)
            .limit(1)
        )
        assert attempt is not None
        if mutation == "user":
            foreign_user = User(display_name="V3 evidence foreign user")
            session.add(foreign_user)
            session.flush()
            attempt.user_id = foreign_user.id
        elif mutation == "course":
            foreign_course = Course(code="OS-V3-FOREIGN", title="Foreign course")
            session.add(foreign_course)
            session.flush()
            attempt.course_id = foreign_course.id
        elif mutation == "content":
            foreign_content = ContentVersion(
                label="v3-foreign-content",
                workbook_sha256="c" * 64,
                assets_sha256="d" * 64,
                source_workbook="/fixture/foreign.xlsx",
                source_assets="/fixture/foreign-assets",
                status="published",
                validation_status="ready",
                validation_report={},
                teacher_approved=True,
            )
            session.add(foreign_content)
            session.flush()
            attempt.content_version_id = foreign_content.id
        elif mutation == "stage":
            attempt.stage_source_id = "STG-01-2"
        else:
            assert mutation == "session"
            user_id = _user_id(database, seeded_ids["course_id"])
            binding_id = _current_binding_id(database, seeded_ids["course_id"])
            foreign_session = LearningSession(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                course_path_binding_id=binding_id,
                stage_source_id="STG-01-1",
            )
            session.add(foreign_session)
            session.flush()
            attempt.session_id = foreign_session.id

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    first_replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    second_replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )

    assert review.status_code == 409
    assert review.json()["detail"]["code"] == "final_review_v3_evidence_scope_invalid"
    assert first_replay.status_code == second_replay.status_code == 409
    assert first_replay.json()["detail"]["code"] == (
        second_replay.json()["detail"]["code"]
    ) == "final_review_v3_evidence_invalid"
    with database.session_factory() as session:
        stage_attempt = session.get(StageAttempt, stage_attempt_id)
        assert stage_attempt is not None
        assert stage_attempt.completed_at is None
        assert stage_attempt.score is None
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_v3_scope_drift_blocks_teacher_finalization_before_any_write(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _, stage_attempt_id = _seed_authoritative_v3_diagnostic(database, seeded_ids)
    teacher_token = "osa_final_review_v3_scope_teacher_0123456789abcdef"
    with database.session_factory.begin() as session:
        attempt = session.scalar(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt_id)
            .order_by(QuestionAttempt.question_source_id)
            .limit(1)
        )
        assert attempt is not None
        attempt.stage_source_id = "STG-01-2"
        attempt.review_status = "pending_teacher"
        attempt.score = None
        attempt.correct = None
        teacher = User(display_name="V3 scope teacher")
        teacher_role = session.scalar(select(Role).where(Role.code == "teacher"))
        if teacher_role is None:
            teacher_role = Role(code="teacher", name="教师")
            session.add(teacher_role)
            session.flush()
        session.add(teacher)
        session.flush()
        session.add_all(
            [
                UserRole(
                    user_id=teacher.id,
                    role_id=teacher_role.id,
                    scope_type="course",
                    scope_id=seeded_ids["course_id"],
                ),
                AccessToken(
                    user_id=teacher.id,
                    label="v3-scope-teacher",
                    token_digest=digest_access_token(teacher_token, FIXTURE_PEPPER),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )
        question_attempt_id = attempt.id

    response = client.post(
        f"/api/v1/teacher/question-grading-reviews/{question_attempt_id}/resolve",
        headers={"Authorization": f"Bearer {teacher_token}"},
        json={
            "decision": "override_score",
            "final_score": 0.2,
            "reason": "范围漂移必须拒绝。",
            "request_id": "v3-scope-drift",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "final_review_v3_evidence_scope_invalid"
    with database.session_factory() as session:
        attempt = session.get(QuestionAttempt, question_attempt_id)
        assert attempt is not None
        assert attempt.review_status == "pending_teacher"
        assert attempt.score is None
        assert attempt.correct is None


@pytest.mark.parametrize("completed", [False, True])
def test_persisted_v3_never_falls_back_to_v2_when_governance_is_disabled(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    completed: bool,
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    if completed:
        evaluated = client.post(
            "/api/v1/stages/evaluate",
            json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
        )
        assert evaluated.status_code == 200

    with database.session_factory.begin() as session:
        for governance in session.scalars(select(QuestionGovernance)):
            governance.review_difficulty_band = None

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert review.status_code == 409
    assert review.json()["detail"] == {
        "code": "final_review_v3_governance_incomplete"
    }


def test_v3_invalid_standardized_type_fails_with_409(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    invalid_session_id, invalid_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
        invalid_standardized_type=True,
    )
    invalid_read = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert invalid_read.status_code == 409
    assert (
        invalid_read.json()["detail"]["code"]
        == "final_review_v3_governance_incomplete"
    )
    invalid = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": invalid_session_id,
            "stage_attempt_id": invalid_attempt_id,
        },
    )
    assert invalid.status_code == 409
    assert (
        invalid.json()["detail"]["code"]
        == "final_review_v3_governance_incomplete"
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_event",
        "duplicate_chapter",
        "chapter_score",
        "overall_score",
        "weakness_evidence",
        "event_metadata",
        "numeric_type",
        "point_score",
    ],
)
def test_v3_tampered_weighted_event_fails_with_409(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert evaluated.status_code == 200
    with database.session_factory.begin() as session:
        event = next(
            event
            for event in session.scalars(select(LearningEvent))
            if event.event_type == "stage_evaluated"
            and event.payload.get("stage_attempt_id") == stage_attempt_id
        )
        if mutation == "missing_event":
            session.delete(event)
        else:
            payload = dict(event.payload)
            facts = dict(payload["final_review_v3_evidence"])
            chapters = [dict(item) for item in facts["chapters"]]
            if mutation == "duplicate_chapter":
                chapters.append(dict(chapters[0]))
            elif mutation == "chapter_score":
                chapters[0]["weighted_average_score"] = 0.123
            elif mutation == "overall_score":
                facts["weighted_average_score"] = 0.123
            elif mutation == "weakness_evidence":
                payload["weakness_evidence"] = []
            elif mutation == "event_metadata":
                payload["evaluation_version"] = "stage-eval-corrupted"
            elif mutation == "numeric_type":
                chapters[0]["evidence_count"] = 1.9
            else:
                assert mutation == "point_score"
                points = [dict(item) for item in facts["knowledge_points"]]
                points[0]["weighted_average_score"] = 0.123
                facts["knowledge_points"] = points
            facts["chapters"] = chapters
            payload["final_review_v3_evidence"] = facts
            event.payload = payload

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 409
    assert review.json()["detail"]["code"] == "final_review_v3_event_invalid"

    replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "final_review_v3_event_invalid"


def test_v3_incomplete_attempt_with_unknown_review_status_fails_read_with_409(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _, stage_attempt_id = _seed_authoritative_v3_diagnostic(database, seeded_ids)
    with database.session_factory.begin() as session:
        attempt = session.scalar(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt_id)
            .order_by(QuestionAttempt.question_source_id)
            .limit(1)
        )
        assert attempt is not None
        attempt.review_status = "unexpected_review_state"

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 409
    assert (
        review.json()["detail"]["code"]
        == "authoritative_review_status_invalid"
    )


@pytest.mark.parametrize("mutation", ["score", "core_score", "passed"])
def test_v3_completed_stage_projection_tamper_fails_read_and_replay(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert evaluated.status_code == 200
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, stage_attempt_id)
        assert stage_attempt is not None
        if mutation == "score":
            stage_attempt.score = 0.123
        elif mutation == "core_score":
            stage_attempt.core_score = 0.456
        else:
            assert mutation == "passed"
            stage_attempt.passed = False
            event = next(
                event
                for event in session.scalars(select(LearningEvent))
                if event.event_type == "stage_evaluated"
                and event.payload.get("stage_attempt_id") == stage_attempt_id
            )
            payload = dict(event.payload)
            payload["passed"] = False
            event.payload = payload

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 409
    assert review.json()["detail"]["code"] == "final_review_v3_event_invalid"
    replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "final_review_v3_event_invalid"


def test_v3_completed_question_set_drift_fails_read_and_replay(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert evaluated.status_code == 200
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, stage_attempt_id)
        assert stage_attempt is not None
        stage_attempt.question_source_ids = [
            *stage_attempt.question_source_ids,
            "Q-FAKE",
        ]

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert review.status_code == replay.status_code == 409
    assert review.json()["detail"]["code"] == "final_review_v3_question_ids_invalid"
    assert replay.json()["detail"]["code"] == "final_review_v3_question_ids_invalid"


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_score",
        "score_out_of_range",
        "duplicate_primary",
        "question_ids_null",
        "question_ids_fake",
        "question_ids_whitespace",
        "composition_digest",
        "stage_source_drift",
        "path_type_drift",
        "attempt_number_drift",
        "excluded_ids_drift",
    ],
)
def test_v3_open_attempt_invalid_evidence_fails_read_with_409(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    mutation: str,
) -> None:
    _add_memory_anchor(database, seeded_ids)
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database, seeded_ids
    )
    with database.session_factory.begin() as session:
        if mutation in {"missing_score", "score_out_of_range"}:
            attempt = session.scalar(
                select(QuestionAttempt)
                .where(QuestionAttempt.stage_attempt_id == stage_attempt_id)
                .order_by(QuestionAttempt.question_source_id)
                .limit(1)
            )
            assert attempt is not None
            attempt.score = None if mutation == "missing_score" else 2.0
        elif mutation == "duplicate_primary":
            question = session.scalar(
                select(Question).where(
                    Question.content_version_id == seeded_ids["content_version_id"],
                    Question.source_id == "Q-0001",
                )
            )
            point = session.scalar(
                select(KnowledgePoint).where(
                    KnowledgePoint.content_version_id
                    == seeded_ids["content_version_id"],
                    KnowledgePoint.source_id == "KP-01-002",
                )
            )
            assert question is not None and point is not None
            session.add(
                QuestionKnowledgePoint(
                    question_id=question.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                    weight=1.0,
                )
            )
        else:
            stage_attempt = session.get(StageAttempt, stage_attempt_id)
            assert stage_attempt is not None
            if mutation == "question_ids_null":
                stage_attempt.question_source_ids = None  # type: ignore[assignment]
            elif mutation == "question_ids_fake":
                stage_attempt.question_source_ids = [
                    *stage_attempt.question_source_ids,
                    "Q-FAKE",
                ]
            else:
                if mutation == "question_ids_whitespace":
                    stage_attempt.question_source_ids = [
                        *stage_attempt.question_source_ids,
                        " Q-0001 ",
                    ]
                else:
                    if mutation == "composition_digest":
                        snapshot = dict(stage_attempt.composition_snapshot)
                        snapshot["composition_digest"] = "0" * 64
                        stage_attempt.composition_snapshot = snapshot
                    elif mutation == "stage_source_drift":
                        stage_attempt.stage_source_id = "STG-01-1"
                    elif mutation == "path_type_drift":
                        stage_attempt.path_type = "beginner"
                    elif mutation == "attempt_number_drift":
                        stage_attempt.attempt_number = 2
                    else:
                        assert mutation == "excluded_ids_drift"
                        stage_attempt.excluded_question_source_ids = ["Q-0001"]

    review = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 409
    expected_codes = {
        "missing_score": "authoritative_evidence_incomplete",
        "score_out_of_range": "authoritative_score_invalid",
        "duplicate_primary": "primary_mapping_non_unique",
        "question_ids_null": "final_review_v3_question_ids_invalid",
        "question_ids_fake": "final_review_v3_question_ids_invalid",
        "question_ids_whitespace": "final_review_v3_question_ids_invalid",
        "composition_digest": "final_review_v3_question_ids_invalid",
        "stage_source_drift": "final_review_v3_identity_invalid",
        "path_type_drift": "final_review_v3_identity_invalid",
        "attempt_number_drift": "final_review_v3_identity_invalid",
        "excluded_ids_drift": "final_review_v3_identity_invalid",
    }
    expected_code = expected_codes[mutation]
    assert review.json()["detail"]["code"] == expected_code
    replay = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt_id,
        },
    )
    assert replay.status_code == (404 if mutation == "path_type_drift" else 409)


def test_legacy_v2_replay_rejects_zero_error_count(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_id, stage_attempt_id = _seed_authoritative_v3_diagnostic(
        database,
        seeded_ids,
    )
    with database.session_factory.begin() as session:
        stage_attempt = session.get(StageAttempt, stage_attempt_id)
        assert stage_attempt is not None
        stage_attempt.blueprint_source_id = FINAL_REVIEW_BLUEPRINT_SOURCE_ID
        stage_attempt.score = 0.2
        stage_attempt.core_score = 0.2
        stage_attempt.passed = False
        stage_attempt.weak_knowledge_point_source_ids = ["KP-01-001"]
        stage_attempt.evaluation_version = STAGE_EVALUATION_VERSION
        stage_attempt.completed_at = datetime.now(UTC)
        stage_attempt.composition_snapshot = {}
        for governance in session.scalars(select(QuestionGovernance)):
            governance.review_difficulty_band = None
        session.add(
            LearningEvent(
                session_id=session_id,
                user_id=stage_attempt.user_id,
                event_type="stage_evaluated",
                payload={
                    "stage_attempt_id": stage_attempt_id,
                    "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    "passed": False,
                    "evaluation_version": STAGE_EVALUATION_VERSION,
                    "weakness_evidence": [
                        {
                            "knowledge_point_source_id": "KP-01-001",
                            "weighted_average_score": 0.2,
                            "evidence_count": 1,
                            "below_weakness_line_count": 0,
                        }
                    ],
                },
            )
        )

    replay = client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "stage_evaluation_evidence_invalid"


def _ledger_counts(database: Database) -> dict[str, int]:
    models = {
        "paths": LearningPath,
        "sessions": LearningSession,
        "events": LearningEvent,
        "stage_attempts": StageAttempt,
        "question_attempts": QuestionAttempt,
        "mastery": MasteryState,
        "wrong_book": WrongBookEntry,
        "recommendations": Recommendation,
        "review_schedules": ReviewSchedule,
    }
    with database.session_factory() as session:
        return {
            name: session.scalar(select(func.count()).select_from(model)) or 0
            for name, model in models.items()
        }


def _add_stage_attempts(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    stage_source_id: str,
    outcomes: list[tuple[bool | None, float | None]],
) -> None:
    user_id = _user_id(database, seeded_ids["course_id"])
    binding_id = _current_binding_id(database, seeded_ids["course_id"])
    started_at = datetime(2026, 8, 7, 9, tzinfo=UTC)
    with database.session_factory.begin() as session:
        learning_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id=stage_source_id,
        )
        session.add(learning_session)
        session.flush()
        session.add_all(
            [
                StageAttempt(
                    session_id=learning_session.id,
                    user_id=user_id,
                    course_id=learning_session.course_id,
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=binding_id,
                    stage_source_id=stage_source_id,
                    blueprint_source_id=(
                        "TB-01-1" if stage_source_id == "STG-01-1" else "TB-01-2"
                    ),
                    attempt_number=attempt_number,
                    random_seed=attempt_number,
                    question_source_ids=["Q-0001"],
                    score=score,
                    core_score=score,
                    passed=passed,
                    started_at=started_at + timedelta(minutes=attempt_number),
                    completed_at=(
                        None
                        if passed is None
                        else started_at
                        + timedelta(minutes=attempt_number, seconds=30)
                    ),
                )
                for attempt_number, (passed, score) in enumerate(outcomes, start=1)
            ]
        )


def _add_mastery(
    database: Database,
    seeded_ids: dict[str, str],
    values: dict[str, tuple[float, int]],
) -> None:
    user_id = _user_id(database, seeded_ids["course_id"])
    binding_id = _current_binding_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.content_version_id
                    == seeded_ids["content_version_id"]
                )
            )
        }
        points["KP-01-001"].name = "进程状态"
        points["KP-01-002"].name = "上下文切换"
        session.add_all(
            [
                MasteryState(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=binding_id,
                    knowledge_point_source_id=source_id,
                    mastery=mastery,
                    evidence_count=evidence_count,
                )
                for source_id, (mastery, evidence_count) in values.items()
            ]
        )


def test_final_review_starts_with_one_anchor_per_chapter_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    before = _ledger_counts(database)

    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["algorithm_version"] == "final-review-v1"
    assert "diagnostic_question_count" not in body
    assert "estimated_minutes" not in body
    assert body["course_id"] == seeded_ids["course_id"]
    assert body["content_version_id"] == seeded_ids["content_version_id"]
    assert body["diagnosis"] == {
        "status": "needs_diagnosis",
        "required_stage_count": 2,
        "completed_stage_count": 0,
    }
    assert [anchor["stage_source_id"] for anchor in body["anchors"]] == [
        "STG-01-1",
        "STG-01-2",
    ]
    assert [anchor["chapter"] for anchor in body["anchors"]] == [
        "进程管理",
        "内存管理",
    ]
    assert [anchor["status"] for anchor in body["anchors"]] == [
        "not_started",
        "not_started",
    ]
    assert [anchor["latest_score"] for anchor in body["anchors"]] == [None, None]
    assert [action["kind"] for action in body["actions"]] == [
        "start_diagnosis",
        "start_diagnosis",
    ]
    assert [action["title"] for action in body["actions"]] == [
        "开始进程管理诊断",
        "开始内存管理诊断",
    ]
    assert [action["target_url"] for action in body["actions"]] == [
        (
            f"/learn/stages/STG-01-1?courseId={seeded_ids['course_id']}"
            "&pathType=final_review"
        ),
        (
            f"/learn/stages/STG-01-2?courseId={seeded_ids['course_id']}"
            "&pathType=final_review"
        ),
    ]
    assert all("STG-" not in action["title"] for action in body["actions"])
    assert _ledger_counts(database) == before


def test_final_review_resumes_in_progress_anchor_before_unstarted_anchor(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-1",
        outcomes=[(None, None)],
    )
    before = _ledger_counts(database)

    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["diagnosis"] == {
        "status": "in_progress",
        "required_stage_count": 2,
        "completed_stage_count": 0,
    }
    assert [action["kind"] for action in body["actions"]] == [
        "resume_diagnosis",
        "start_diagnosis",
    ]
    assert [action["title"] for action in body["actions"]] == [
        "继续进程管理诊断",
        "开始内存管理诊断",
    ]
    assert _ledger_counts(database) == before


def test_final_review_ignores_a1_anchor_after_b1_then_same_version_a2(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-1",
        outcomes=[(None, None)],
    )
    with database.session_factory.begin() as session:
        a1 = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert a1 is not None
        a1.status = "retired"
        b1 = CoursePathContentBinding(
            course_id=seeded_ids["course_id"],
            path_type="course_current",
            content_version_id=seeded_ids["content_version_id"],
            status="active",
        )
        session.add(b1)
        session.flush()
        b1.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )

    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    assert response.json()["diagnosis"]["status"] == "needs_diagnosis"


def test_ready_final_review_orders_weak_points_then_lowest_score_retest(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-1",
        outcomes=[(False, 0.4)],
    )
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-2",
        outcomes=[(False, 0.2)],
    )
    _add_mastery(
        database,
        seeded_ids,
        {
            "KP-01-001": (0.1, 1),
            "KP-01-002": (0.1, 3),
            "KP-99-001": (0.2, 4),
        },
    )

    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["diagnosis"] == {
        "status": "ready",
        "required_stage_count": 2,
        "completed_stage_count": 2,
    }
    assert [action["kind"] for action in body["actions"]] == [
        "review_weak_point",
        "review_weak_point",
        "prepare_retest",
    ]
    assert [action["title"] for action in body["actions"]] == [
        "复习上下文切换",
        "复习进程状态",
        "补弱后换题重测 - 内存管理",
    ]
    assert body["actions"][0]["target_url"].endswith(
        "stageId=STG-01-1&pathType=final_review"
    )
    assert body["actions"][2]["stage_source_id"] == "STG-01-2"
    assert len(body["actions"]) == 3


def test_ready_final_review_never_offers_retest_for_exhausted_stage(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-1",
        outcomes=[(True, 1.0)],
    )
    _add_stage_attempts(
        database,
        seeded_ids,
        stage_source_id="STG-01-2",
        outcomes=[(False, 0.3), (False, 0.4), (False, 0.5)],
    )
    _add_mastery(
        database,
        seeded_ids,
        {"KP-99-001": (0.2, 3)},
    )

    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["diagnosis"]["status"] == "ready"
    assert [action["kind"] for action in body["actions"]] == [
        "review_weak_point"
    ]
    assert "重测" not in body["actions"][0]["title"]


def test_final_review_closes_when_two_chapter_scope_is_incomplete(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "final_review_diagnosis_scope_incomplete",
        "required_chapters": 2,
        "available_chapters": 1,
    }


def test_overview_advertises_real_final_path_and_uses_its_own_continue_target(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_memory_anchor(database, seeded_ids)
    user_id = _user_id(database, seeded_ids["course_id"])
    binding_id = _current_binding_id(database, seeded_ids["course_id"])
    final_target = (
        "/learn/points/KP-99-001"
        f"?courseId={seeded_ids['course_id']}&stageId=STG-01-2"
        "&pathType=final_review"
    )
    with database.session_factory.begin() as session:
        enrollment = session.scalar(
            select(Enrollment).where(
                Enrollment.user_id == user_id,
                Enrollment.course_id == seeded_ids["course_id"],
            )
        )
        assert enrollment is not None
        enrollment.learning_goal = "final_review"
        session.add_all(
            [
                LearningPath(
                    user_id=user_id,
                        course_id=seeded_ids["course_id"],
                        content_version_id=seeded_ids["content_version_id"],
                        course_path_binding_id=binding_id,
                    path_type="beginner",
                    current_stage_source_id="STG-01-1",
                    current_knowledge_point_source_id="KP-01-001",
                    last_position={"url": "/learn/points/beginner-position"},
                ),
                LearningPath(
                    user_id=user_id,
                        course_id=seeded_ids["course_id"],
                        content_version_id=seeded_ids["content_version_id"],
                        course_path_binding_id=binding_id,
                    path_type="final_review",
                    current_stage_source_id="STG-01-2",
                    current_knowledge_point_source_id="KP-99-001",
                    last_position={"url": final_target},
                ),
            ]
        )

    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    course = response.json()[0]
    assert course["available_paths"] == ["beginner", "final_review"]
    assert course["selected_learning_goal"] == "final_review"
    assert course["continue_target"] == {
        "path_type": "final_review",
        "stage_source_id": "STG-01-2",
        "knowledge_point_source_id": "KP-99-001",
        "url": final_target,
    }
