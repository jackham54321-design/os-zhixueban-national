from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from fastapi.testclient import TestClient
from qa_browser_app import (
    ASSETS,
    QA1_BROWSER_TEACHER_TOKEN,
    QA1_BROWSER_TOKEN,
    V19_APPROVAL,
    V19_WORKBOOK,
    BrowserScriptedGateway,
    create_browser_app,
)
from sqlalchemy import func, select
from synthetic_final_pool import seed_synthetic_final_pool

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    Enrollment,
    LearningStage,
    StageBlueprint,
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


def _student_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {QA1_BROWSER_TOKEN}"}


def _teacher_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {QA1_BROWSER_TEACHER_TOKEN}"}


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


def _final_review(client: TestClient, course_id: str) -> dict[str, object]:
    response = client.get(
        "/api/v1/learning/final-review",
        params={"course_id": course_id},
        headers=_student_headers(),
    )
    assert response.status_code == 200
    return response.json()


def _fail_stage(
    client: TestClient,
    *,
    course_id: str,
    content_version_id: str,
    stage_source_id: str,
) -> tuple[str, str, list[str], int]:
    session_response = client.post(
        "/api/v1/learning/sessions",
        headers=_student_headers(),
        json={
            "course_id": course_id,
            "content_version_id": content_version_id,
            "stage_source_id": stage_source_id,
        },
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    assembled = client.post(
        "/api/v1/stages/assemble",
        headers=_student_headers(),
        json={"session_id": session_id, "stage_source_id": stage_source_id},
    )
    assert assembled.status_code == 200
    stage_attempt_id = assembled.json()["stage_attempt_id"]
    initial_question_ids = assembled.json()["question_source_ids"]
    detail = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
        f"{stage_attempt_id}",
        headers=_student_headers(),
    )
    assert detail.status_code == 200

    auto_scored_count = 0
    for index, question in enumerate(detail.json()["questions"], start=1):
        attempted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            headers=_student_headers(),
            json={
                "client_event_id": f"real-v19-final:{index}",
                "stage_attempt_id": stage_attempt_id,
                "question_source_id": question["source_id"],
                "response": "故意错误答案",
            },
        )
        assert attempted.status_code == 201, (question["source_id"], attempted.json())
        assert attempted.json()["review_status"] != "pending_teacher"
        if attempted.json()["review_status"] == "auto_accepted":
            auto_scored_count += 1

    evaluated = client.post(
        "/api/v1/stages/evaluate",
        headers=_student_headers(),
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is False
    return session_id, stage_attempt_id, initial_question_ids, auto_scored_count


def _seed_passed_memory_anchor(
    database: Database,
    *,
    course_id: str,
    content_version_id: str,
) -> None:
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
        stage = session.scalar(
            select(LearningStage).where(
                LearningStage.content_version_id == content_version_id,
                LearningStage.source_id == "STG-04-1",
            )
        )
        assert user_id is not None
        assert stage is not None
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.content_version_id == content_version_id,
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        blueprint = session.scalar(
            select(StageBlueprint).where(StageBlueprint.stage_id == stage.id)
        )
        assert blueprint is not None
        learning_session = LearningSession(
            user_id=user_id,
            course_id=course_id,
            content_version_id=content_version_id,
            course_path_binding_id=binding_id,
            stage_source_id=stage.source_id,
        )
        session.add(learning_session)
        session.flush()
        session.add(
            StageAttempt(
                session_id=learning_session.id,
                user_id=user_id,
                course_id=learning_session.course_id,
                content_version_id=content_version_id,
                course_path_binding_id=binding_id,
                stage_source_id=stage.source_id,
                blueprint_source_id=blueprint.source_id,
                attempt_number=1,
                random_seed=1,
                question_source_ids=["isolated-pass-evidence"],
                score=1.0,
                core_score=1.0,
                passed=True,
                completed_at=datetime(2026, 8, 7, 12, tzinfo=UTC),
            )
        )


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_synthetic_v19_shape_reuses_evidence_and_changed_question_retest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "real-v19-final-review.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))
    seeds = iter((864_996_961, 271_828_182))
    monkeypatch.setattr(learning_api.secrets, "randbits", lambda _: next(seeds))
    application = create_browser_app()
    application.state.settings.final_review_stage_source_ids = [
        "STG-02-1",
        "STG-02-2",
        "STG-04-1",
        "STG-04-2",
        "STG-04-3",
    ]
    application.state.settings.final_review_anchor_stage_source_ids = [
        "STG-02-1",
        "STG-04-1",
    ]
    database = application.state.database

    seed_synthetic_final_pool(
        database, application.state.qa_browser_fixture["content_version_id"], tmp_path=tmp_path
    )

    with TestClient(application) as client:
        fixture = application.state.qa_browser_fixture
        overview = client.get(
            "/api/v1/learning/overview",
            headers=_student_headers(),
        )
        assert overview.status_code == 200
        course_overview = overview.json()[0]
        assert course_overview["available_paths"] == [
            "beginner",
            "final_review",
        ]
        assert len(course_overview["chapters"]) == 8
        assert len(course_overview["stages"]) == 21
        assert sum(
            chapter["knowledge_point_count"]
            for chapter in course_overview["chapters"]
        ) == 327

        fresh_before = _tracked_counts(database)
        fresh_first = _final_review(client, fixture["course_id"])
        fresh_second = _final_review(client, fixture["course_id"])
        assert fresh_first == fresh_second
        assert _tracked_counts(database) == fresh_before
        assert fresh_first["content_version_label"] == "synthetic-final-algorithm-fixture"
        assert fresh_first["diagnosis"] == {
            "status": "needs_diagnosis",
            "required_stage_count": 2,
            "completed_stage_count": 0,
        }
        assert [anchor["stage_source_id"] for anchor in fresh_first["anchors"]] == [
            "STG-02-1",
            "STG-04-1",
        ]

        (
            session_id,
            stage_attempt_id,
            initial_question_ids,
            scripted_review_count,
        ) = _fail_stage(
            client,
            course_id=fixture["course_id"],
            content_version_id=fixture["content_version_id"],
            stage_source_id="STG-02-1",
        )
        _seed_passed_memory_anchor(
            database,
            course_id=fixture["course_id"],
            content_version_id=fixture["content_version_id"],
        )

        ready_before = _tracked_counts(database)
        ready_first = _final_review(client, fixture["course_id"])
        ready_second = _final_review(client, fixture["course_id"])
        assert ready_first == ready_second
        assert _tracked_counts(database) == ready_before
        assert ready_first["diagnosis"]["status"] == "ready"
        assert [action["kind"] for action in ready_first["actions"]] == [
            "review_weak_point",
            "review_weak_point",
            "prepare_retest",
        ]
        assert ready_first["actions"][-1]["stage_source_id"] == "STG-02-1"

        point_action = ready_first["actions"][0]
        parsed = urlparse(point_action["target_url"])
        point_source_id = unquote(parsed.path.rsplit("/", maxsplit=1)[-1])
        point_query = parse_qs(parsed.query)
        stage_source_id = point_query["stageId"][0]
        assert point_query["pathType"] == ["final_review"]
        point_response = client.get(
            f"/api/v1/learning/knowledge-points/{point_source_id}",
            params={
                "course_id": fixture["course_id"],
                "stage_source_id": stage_source_id,
            },
            headers=_student_headers(),
        )
        assert point_response.status_code == 200
        beginner_position = client.put(
            "/api/v1/learning/position",
            headers=_student_headers(),
            json={
                "course_id": fixture["course_id"],
                "content_version_id": fixture["content_version_id"],
                "path_type": "beginner",
                "stage_source_id": stage_source_id,
                "knowledge_point_source_id": point_source_id,
                "client_event_id": "real-v19-final:beginner-position",
            },
        )
        final_position = client.put(
            "/api/v1/learning/position",
            headers=_student_headers(),
            json={
                "course_id": fixture["course_id"],
                "content_version_id": fixture["content_version_id"],
                "path_type": "final_review",
                "stage_source_id": stage_source_id,
                "knowledge_point_source_id": point_source_id,
                "client_event_id": "real-v19-final:final-position",
            },
        )
        assert beginner_position.status_code == 200
        assert final_position.status_code == 200
        assert final_position.json()["target_url"].endswith(
            "&pathType=final_review"
        )

        remediation = client.get(
            f"/api/v1/learning/sessions/{session_id}/remediation/"
            f"{stage_attempt_id}",
            headers=_student_headers(),
        )
        assert remediation.status_code == 200
        completed = client.post(
            f"/api/v1/learning/sessions/{session_id}/remediation/"
            f"{stage_attempt_id}/complete",
            headers=_student_headers(),
            json={"client_event_id": "real-v19-final:remediation"},
        )
        assert completed.status_code == 200
        retest = client.post(
            "/api/v1/stages/assemble",
            headers=_student_headers(),
            json={"session_id": session_id, "stage_source_id": "STG-02-1"},
        )
        assert retest.status_code == 200
        assert retest.json()["attempt_number"] == 2
        assert retest.json()["question_source_ids"] != initial_question_ids

        refreshed = _final_review(client, fixture["course_id"])
        assert refreshed["diagnosis"]["status"] == "in_progress"
        assert [action["kind"] for action in refreshed["actions"]] == [
            "resume_diagnosis"
        ]

    gateway = application.state.model_gateway
    assert application.state.settings.model_provider == "disabled"
    assert isinstance(gateway, BrowserScriptedGateway)
    assert gateway.request_count == scripted_review_count
    with database.session_factory() as session:
        paths = list(
            session.scalars(select(LearningPath).order_by(LearningPath.path_type))
        )
        assert [path.path_type for path in paths] == ["beginner", "final_review"]
        assert paths[0].id != paths[1].id
    database.engine.dispose()
