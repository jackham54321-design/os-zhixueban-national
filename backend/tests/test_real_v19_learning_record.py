from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from fastapi.testclient import TestClient
from qa_browser_app import (
    ASSETS,
    BEGINNER_STAGE_SOURCE_IDS,
    QA1_BROWSER_TEACHER_TOKEN,
    QA1_BROWSER_TOKEN,
    V19_APPROVAL,
    V19_WORKBOOK,
    BrowserScriptedGateway,
    create_browser_app,
)
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning import api as learning_api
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


def _tracked_counts(database: Database) -> dict[str, int]:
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
        "ai_interactions": AiInteraction,
    }
    with database.session_factory() as session:
        return {
            name: session.scalar(select(func.count()).select_from(model)) or 0
            for name, model in models.items()
        }


def _student_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {QA1_BROWSER_TOKEN}"}


def _teacher_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {QA1_BROWSER_TEACHER_TOKEN}"}


def _record(client: TestClient, course_id: str) -> dict[str, object]:
    response = client.get(
        "/api/v1/learning/record",
        params={"course_id": course_id},
        headers=_student_headers(),
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_real_v19_fresh_student_record_is_full_course_and_read_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "real-v19-fresh-record.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))
    application = create_browser_app()
    database = application.state.database

    with TestClient(application) as client:
        fixture = application.state.qa_browser_fixture
        before = _tracked_counts(database)
        first = _record(client, fixture["course_id"])
        second = _record(client, fixture["course_id"])
        after = _tracked_counts(database)

    assert first == second
    assert first["content_version_label"] == "v1.9"
    assert first["summary"] == {
        "stage_count": 21,
        "passed_stage_count": 0,
        "attempt_count": 0,
        "final_diagnosis_attempt_count": 0,
        "chapter_practice_attempt_count": 0,
        "evidenced_knowledge_point_count": 0,
        "open_wrong_question_count": 0,
    }
    assert len(first["stages"]) == 21
    assert {stage["status"] for stage in first["stages"]} == {"not_started"}
    first_stage = first["stages"][0]
    assert first["next_tasks"] == [
        {
            "kind": "start_stage",
            "title": (
                f"开始第 {first_stage['stage_order']} 阶段 - "
                f"{first_stage['chapter']}"
            ),
            "reason": "你还没有开始这个阶段，从课程主路线的第一步进入。",
            "target_url": (
                f"/learn/stages/{first_stage['source_id']}"
                f"?courseId={fixture['course_id']}"
            ),
        }
    ]
    assert after == before
    assert application.state.settings.model_provider == "disabled"
    assert isinstance(application.state.model_gateway, BrowserScriptedGateway)
    assert application.state.model_gateway.request_count == 0


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_real_v19_evidence_record_orders_named_tasks_without_read_writes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "real-v19-evidence-record.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))
    monkeypatch.setattr(learning_api.secrets, "randbits", lambda _: 864_996_961)
    application = create_browser_app()
    database = application.state.database

    with TestClient(application) as client:
        fixture = application.state.qa_browser_fixture
        session_response = client.post(
            "/api/v1/learning/sessions",
            headers=_student_headers(),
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
            headers=_student_headers(),
            json={"session_id": session_id, "stage_source_id": "STG-02-1"},
        )
        assert assembly_response.status_code == 200
        stage_attempt_id = assembly_response.json()["stage_attempt_id"]
        detail_response = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{stage_attempt_id}",
            headers=_student_headers(),
        )
        assert detail_response.status_code == 200
        questions = detail_response.json()["questions"]
        assert questions

        for index, question in enumerate(questions, start=1):
            attempted = client.post(
                f"/api/v1/learning/sessions/{session_id}/attempts",
                headers=_student_headers(),
                json={
                    "client_event_id": f"real-v19-record:{index}",
                    "stage_attempt_id": stage_attempt_id,
                    "question_source_id": question["source_id"],
                    "response": "故意错误答案",
                },
            )
            assert attempted.status_code == 201
            assert attempted.json()["review_status"] != "pending_teacher"

        evaluated = client.post(
            "/api/v1/stages/evaluate",
            headers=_student_headers(),
            json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
        )
        assert evaluated.status_code == 200
        assert evaluated.json()["passed"] is False

        before = _tracked_counts(database)
        first = _record(client, fixture["course_id"])
        second = _record(client, fixture["course_id"])
        after = _tracked_counts(database)

    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == fixture["course_id"]
            )
        )
        assert user_id is not None
        scoped_point_rows = list(
            session.execute(
                select(KnowledgePoint, LearningStage)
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
                    KnowledgePoint.content_version_id == fixture["content_version_id"],
                    KnowledgePoint.review_status == "approved",
                    LearningStage.source_id.in_(BEGINNER_STAGE_SOURCE_IDS),
                    LearningStage.parameter_status == "approved",
                )
                .order_by(
                    LearningStage.stage_order,
                    LearningStageKnowledgePoint.position,
                    KnowledgePoint.source_id,
                )
            ).tuples()
        )
        points_by_source: dict[str, KnowledgePoint] = {}
        stage_by_point: dict[str, str] = {}
        for point, stage in scoped_point_rows:
            points_by_source.setdefault(point.source_id, point)
            stage_by_point.setdefault(point.source_id, stage.source_id)
        mastery_rows = list(
            session.scalars(
                select(MasteryState).where(
                    MasteryState.user_id == user_id,
                    MasteryState.course_id == fixture["course_id"],
                    MasteryState.content_version_id == fixture["content_version_id"],
                    MasteryState.knowledge_point_source_id.in_(points_by_source),
                )
            )
        )
        expected_weak = sorted(
            (
                row
                for row in mastery_rows
                if row.evidence_count > 0 and row.mastery < 0.6
            ),
            key=lambda row: (
                row.mastery,
                -row.evidence_count,
                row.knowledge_point_source_id,
            ),
        )[:3]
        open_wrong_rows = list(
            session.scalars(
                select(WrongBookEntry).where(
                    WrongBookEntry.user_id == user_id,
                    WrongBookEntry.course_id == fixture["course_id"],
                    WrongBookEntry.content_version_id == fixture["content_version_id"],
                    WrongBookEntry.status == "open",
                )
            )
        )
    scoped_point_ids = set(points_by_source)
    expected_open_wrong_count = sum(
        1
        for row in open_wrong_rows
        if scoped_point_ids.intersection(row.knowledge_point_source_ids)
    )

    assert first == second
    assert after == before
    assert first["summary"]["stage_count"] == 21
    assert first["summary"]["attempt_count"] == 1
    assert first["summary"]["evidenced_knowledge_point_count"] == len(
        [row for row in mastery_rows if row.evidence_count > 0]
    )
    assert first["summary"]["open_wrong_question_count"] == (
        expected_open_wrong_count
    )
    attempted_stage = next(
        stage for stage in first["stages"] if stage["source_id"] == "STG-02-1"
    )
    assert attempted_stage["status"] == "needs_remediation"
    assert attempted_stage["attempts_used"] == 1
    assert len(expected_weak) == 3
    assert [task["kind"] for task in first["next_tasks"]] == [
        "review_weak_point",
        "review_weak_point",
        "review_weak_point",
    ]
    expected_point_ids = [row.knowledge_point_source_id for row in expected_weak]
    actual_point_ids: list[str] = []
    for task, expected_point_id in zip(
        first["next_tasks"],
        expected_point_ids,
        strict=True,
    ):
        parsed = urlparse(task["target_url"])
        actual_point_id = unquote(parsed.path.rsplit("/", maxsplit=1)[-1])
        actual_point_ids.append(actual_point_id)
        query = parse_qs(parsed.query)
        assert task["title"] == f"复习{points_by_source[expected_point_id].name}"
        assert "KP-" not in task["title"]
        assert query == {
            "courseId": [fixture["course_id"]],
            "stageId": [stage_by_point[expected_point_id]],
        }
    assert actual_point_ids == expected_point_ids
    assert application.state.settings.model_provider == "disabled"
    assert isinstance(application.state.model_gateway, BrowserScriptedGateway)
    database.engine.dispose()
