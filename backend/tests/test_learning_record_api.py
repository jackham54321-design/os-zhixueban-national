from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    MasteryState,
    QuestionAttempt,
    Recommendation,
    StageAttempt,
    WrongBookEntry,
)


def _learning_row_counts(database: Database) -> dict[str, int]:
    models = {
        "paths": LearningPath,
        "sessions": LearningSession,
        "events": LearningEvent,
        "stage_attempts": StageAttempt,
        "mastery": MasteryState,
        "wrong_book": WrongBookEntry,
        "recommendations": Recommendation,
    }
    with database.session_factory() as session:
        return {
            name: session.scalar(select(func.count()).select_from(model)) or 0
            for name, model in models.items()
        }


def _fixture_user_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
    assert user_id is not None
    return user_id


def _seed_stage_attempts(
    database: Database,
    seeded_ids: dict[str, str],
    outcomes: tuple[bool | None, ...],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    started_at = datetime(2026, 8, 7, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        learning_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id="STG-01-1",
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
                    stage_source_id="STG-01-1",
                    blueprint_source_id="TB-01-1",
                    attempt_number=attempt_number,
                    random_seed=attempt_number,
                    question_source_ids=["Q-0001"],
                    score=(None if passed is None else (1.0 if passed else 0.4)),
                    core_score=(
                        None if passed is None else (1.0 if passed else 0.4)
                    ),
                    passed=passed,
                    started_at=started_at + timedelta(minutes=attempt_number),
                    completed_at=(
                        None
                        if passed is None
                        else started_at + timedelta(minutes=attempt_number, seconds=30)
                    ),
                )
                for attempt_number, passed in enumerate(outcomes, start=1)
            ]
        )


def test_empty_learning_record_returns_first_stage_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    before = _learning_row_counts(database)

    response = client.get(
        "/api/v1/learning/record",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["algorithm_version"] == "learning-record-v3"
    assert body["course_id"] == seeded_ids["course_id"]
    assert body["course_title"] == "操作系统"
    assert body["content_version_id"] == seeded_ids["content_version_id"]
    assert body["content_version_label"] == "test-v1"
    assert body["summary"] == {
        "stage_count": 1,
        "passed_stage_count": 0,
        "attempt_count": 0,
        "final_diagnosis_attempt_count": 0,
        "chapter_practice_attempt_count": 0,
        "evidenced_knowledge_point_count": 0,
        "open_wrong_question_count": 0,
    }
    assert body["stages"] == [
        {
            "source_id": "STG-01-1",
            "stage_order": 1,
            "chapter": "进程管理",
            "objective": "掌握进程管理基础",
            "attempts_used": 0,
            "latest_score": None,
            "latest_passed": None,
            "status": "not_started",
            "completed_at": None,
        }
    ]
    assert body["next_tasks"] == [
        {
            "kind": "start_stage",
            "title": "开始第 1 阶段 - 进程管理",
            "reason": "你还没有开始这个阶段，从课程主路线的第一步进入。",
            "target_url": (
                f"/learn/stages/STG-01-1?courseId={seeded_ids['course_id']}"
            ),
        }
    ]
    assert _learning_row_counts(database) == before


@pytest.mark.parametrize(
    ("outcomes", "expected_status", "expected_passed_count"),
    [
        pytest.param((None,), "in_progress", 0, id="in-progress"),
        pytest.param((False,), "needs_remediation", 0, id="failed-retriable"),
        pytest.param(
            (False, False, False),
            "exhausted",
            0,
            id="failed-exhausted",
        ),
        pytest.param((True,), "passed", 1, id="passed"),
    ],
)
def test_learning_record_derives_stage_status_from_latest_attempt(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    outcomes: tuple[bool | None, ...],
    expected_status: str,
    expected_passed_count: int,
) -> None:
    _seed_stage_attempts(database, seeded_ids, outcomes)
    before = _learning_row_counts(database)

    response = client.get(
        "/api/v1/learning/record",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["stages"][0]["status"] == expected_status
    assert body["stages"][0]["attempts_used"] == len(outcomes)
    assert body["stages"][0]["latest_passed"] is outcomes[-1]
    assert body["summary"]["attempt_count"] == len(outcomes)
    assert body["summary"]["passed_stage_count"] == expected_passed_count
    if expected_status == "in_progress":
        assert body["next_tasks"][0]["kind"] == "resume_stage"
        assert body["next_tasks"][0]["target_url"].startswith(
            "/learn/stages/STG-01-1?"
        )
    assert _learning_row_counts(database) == before


def test_learning_record_orders_and_scopes_weak_point_tasks(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        stage = session.scalar(
            select(LearningStage).where(LearningStage.source_id == "STG-01-1")
        )
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert stage is not None and binding_id is not None
        existing_points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.content_version_id
                    == seeded_ids["content_version_id"]
                )
            )
        }
        existing_points["KP-01-001"].name = "进程状态"
        existing_points["KP-01-002"].name = "上下文切换"
        existing_points["KP-99-001"].name = "范围外知识点"
        new_points = [
            KnowledgePoint(
                content_version_id=seeded_ids["content_version_id"],
                source_id=source_id,
                chapter_order=1,
                chapter="进程管理",
                learning_unit="进程基础",
                node_type="knowledge_point",
                name=name,
                review_status="approved",
            )
            for source_id, name in (
                ("KP-01-003", "进程控制块"),
                ("KP-01-004", "进程创建"),
                ("KP-01-005", "进程调度"),
            )
        ]
        session.add_all(new_points)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=seeded_ids["content_version_id"],
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=position,
                )
                for position, point in enumerate(new_points, start=3)
            ]
        )
        mastery_values = {
            "KP-01-001": (0.1, 1),
            "KP-01-002": (0.1, 3),
            "KP-01-003": (0.2, 5),
            "KP-01-004": (0.2, 5),
            "KP-01-005": (0.6, 20),
            "KP-99-001": (0.0, 100),
        }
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
                for source_id, (mastery, evidence_count) in mastery_values.items()
            ]
        )
        learning_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id=stage.source_id,
        )
        session.add(learning_session)
        session.flush()
        stage_attempt = StageAttempt(
            session_id=learning_session.id,
            user_id=user_id,
            course_id=learning_session.course_id,
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id,
            stage_source_id=stage.source_id,
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-0001", "Q-9999"],
            score=1.0,
            core_score=1.0,
            passed=True,
            completed_at=datetime(2026, 8, 7, 8, tzinfo=UTC),
        )
        session.add(stage_attempt)
        session.flush()
        question_attempts = [
            QuestionAttempt(
                session_id=learning_session.id,
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                stage_attempt_id=stage_attempt.id,
                stage_source_id=stage.source_id,
                question_source_id=question_source_id,
                knowledge_point_source_ids=[point_source_id],
                response="B",
                correct=False,
                score=0.0,
                scoring_method="fixture",
                scoring_version="fixture-v1",
                scoring_evidence={},
                client_event_id=f"record:{question_source_id}",
                result_snapshot={},
            )
            for question_source_id, point_source_id in (
                ("Q-0001", "KP-01-001"),
                ("Q-9999", "KP-99-001"),
            )
        ]
        session.add_all(question_attempts)
        session.flush()
        session.add_all(
            [
                WrongBookEntry(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=binding_id,
                    question_source_id=attempt.question_source_id,
                    knowledge_point_source_ids=attempt.knowledge_point_source_ids,
                    last_attempt_id=attempt.id,
                )
                for attempt in question_attempts
            ]
        )
    before = _learning_row_counts(database)

    response = client.get(
        "/api/v1/learning/record",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["evidenced_knowledge_point_count"] == 5
    assert body["summary"]["open_wrong_question_count"] == 1
    assert body["weak_points"] == [
        {
            "knowledge_point_source_id": "KP-01-001",
            "knowledge_point_name": "进程状态",
            "chapter": "进程管理",
            "difficulty": None,
            "open_wrong_question_count": 1,
            "total_error_count": 1,
            "mastery": 0.1,
            "target_url": (
                f"/learn/points/KP-01-001?courseId={seeded_ids['course_id']}"
                "&stageId=STG-01-1"
            ),
            "recommendation": (
                "先复习“进程状态”讲解，再回到期末按章刷题验证。"
            ),
        }
    ]
    assert [task["kind"] for task in body["next_tasks"]] == [
        "review_weak_point",
        "review_weak_point",
        "review_weak_point",
    ]
    assert [task["title"] for task in body["next_tasks"]] == [
        "复习上下文切换",
        "复习进程状态",
        "复习进程控制块",
    ]
    assert [task["target_url"] for task in body["next_tasks"]] == [
        (
            f"/learn/points/KP-01-002?courseId={seeded_ids['course_id']}"
            "&stageId=STG-01-1"
        ),
        (
            f"/learn/points/KP-01-001?courseId={seeded_ids['course_id']}"
            "&stageId=STG-01-1"
        ),
        (
            f"/learn/points/KP-01-003?courseId={seeded_ids['course_id']}"
            "&stageId=STG-01-1"
        ),
    ]
    assert all("KP-" not in task["title"] for task in body["next_tasks"])
    assert _learning_row_counts(database) == before
