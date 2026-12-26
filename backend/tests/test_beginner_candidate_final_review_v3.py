from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from synthetic_final_pool import seed_synthetic_final_pool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.beginner_full_path.contract import (  # noqa: E402
    load_final_review_v3_governance,
)
from scripts.beginner_full_path.local_review_app import (  # noqa: E402
    REVIEW_EMAIL,
    REVIEW_PASSWORD,
    create_local_review_app,
)
from sqlalchemy import event, func, select  # noqa: E402

from os_agent_system.modules.content.models import (  # noqa: E402
    ContentVersion,
    KnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
)
from os_agent_system.modules.learning import api as learning_api  # noqa: E402
from os_agent_system.modules.learning.final_review_diagnostic import (  # noqa: E402
    FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    final_review_v3_composition_digest,
)
from os_agent_system.modules.learning.models import (  # noqa: E402
    LearningEvent,
    MasteryState,
    QuestionAttempt,
    ReviewSchedule,
    StageAttempt,
    WrongBookEntry,
)


class _LifecycleTestClient(TestClient):
    """Keep the app lifespan paired with the existing ``client.close`` calls."""

    _lifespan_entered = False
    _lifespan_closed = False

    def __enter__(self):
        entered = super().__enter__()
        self._lifespan_entered = True
        return entered

    def close(self) -> None:
        if self._lifespan_entered and not self._lifespan_closed:
            self._lifespan_closed = True
            try:
                self.__exit__(None, None, None)
            finally:
                # Keep cleanup deterministic even if a test left an idle
                # connection in SQLAlchemy's pool after app shutdown.
                self.app.state.database.engine.dispose()
                super().close()
            return
        super().close()


def _candidate_client(tmp_path: Path) -> tuple[TestClient, str, str]:
    application = create_local_review_app(tmp_path / "candidate-review.db")
    database = application.state.database
    client: _LifecycleTestClient | None = None
    try:
        state = application.state.beginner_full_path_review
        content_version_id = str(state["content_version_id"])
        bands = {
            question_id: record.review_difficulty_band
            for question_id, record in load_final_review_v3_governance().items()
        }
        assert len(bands) == 313
        with database.session_factory.begin() as session:
            for question, governance in session.execute(
                select(Question, QuestionGovernance).join(
                    QuestionGovernance,
                    QuestionGovernance.question_id == Question.id,
                ).where(Question.content_version_id == content_version_id)
            ).tuples():
                if governance.default_pool_eligible:
                    governance.review_difficulty_band = bands[question.source_id]
        seed_synthetic_final_pool(database, content_version_id, tmp_path=tmp_path)
        client = _LifecycleTestClient(application)
        client.__enter__()
        login = client.post(
            "/api/v1/auth/login",
            json={"email": REVIEW_EMAIL, "password": REVIEW_PASSWORD},
        )
        assert login.status_code == 200
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        return client, str(state["course_id"]), content_version_id
    except BaseException:
        if client is not None:
            client.close()
        else:
            database.engine.dispose()
        raise


def test_candidate_setup_failure_disposes_database_engine(
    tmp_path: Path,
    monkeypatch,
) -> None:
    dispose = Mock()
    application = SimpleNamespace(
        state=SimpleNamespace(
            database=SimpleNamespace(engine=SimpleNamespace(dispose=dispose)),
            beginner_full_path_review={
                "course_id": "course-1",
                "content_version_id": "version-1",
            },
        )
    )
    monkeypatch.setattr(
        sys.modules[__name__],
        "create_local_review_app",
        lambda _database_path: application,
    )
    monkeypatch.setattr(
        sys.modules[__name__],
        "load_final_review_v3_governance",
        Mock(side_effect=RuntimeError("governance setup failed")),
    )

    with pytest.raises(RuntimeError, match="governance setup failed"):
        _candidate_client(tmp_path)

    dispose.assert_called_once_with()


def test_synthetic_v3_runtime_journey_retains_composition_and_grading_coverage(
    tmp_path: Path,
) -> None:
    from scripts.beginner_full_path.runtime_audit import _audit_final_review_v3

    client, _, _ = _candidate_client(tmp_path)
    try:
        report = _audit_final_review_v3(
            client.app, client, headers={"Authorization": client.headers["Authorization"]}
        )
    finally:
        client.close()
    assert report["landing_algorithm_version"] == "final-review-v3"
    assert report["anchors_count"] == report["chapter_practice_count"] == 8
    assert len(report["seeds"]) == 3
    for seed in report["seeds"]:
        assert seed["question_count"] == seed["unique_question_count"] == 24
        assert seed["type_group_counts"] == {"objective": 16, "expression": 5, "integrated": 3}
        assert seed["chapter_counts"] == dict.fromkeys(range(1, 9), 3)
    assert report["resume_candidate_identity_stable"]
    assert report["low_confidence_pending_teacher"]
    assert report["pending_teacher_side_effect_free"]
    assert report["pending_side_effects_before"] == report["pending_side_effects_after"]
    assert report["teacher_resolution_released_once"]
    assert report["teacher_resolution_replay_idempotent"]
    assert report["first_backend_ranked_action"]
    assert report["external_model_calls"] == 0


def _assemble_final_review(
    client: TestClient,
    *,
    course_id: str,
    content_version_id: str,
) -> dict[str, object]:
    session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": course_id,
            "content_version_id": content_version_id,
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )
    assert session.status_code == 201
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session.json()["id"],
            "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        },
    )
    assert response.status_code == 200, response.json()
    return dict(response.json())


def _assemble_chapter_practice(
    client: TestClient,
    *,
    course_id: str,
    content_version_id: str,
    chapter_order: int,
) -> dict[str, object]:
    stage_source_id = f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}{chapter_order}"
    session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": course_id,
            "content_version_id": content_version_id,
            "stage_source_id": stage_source_id,
        },
    )
    assert session.status_code == 201
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session.json()["id"],
            "stage_source_id": stage_source_id,
            "chapter_order": chapter_order,
            "question_count": 20,
        },
    )
    assert response.status_code == 200
    return dict(response.json())


@pytest.mark.parametrize(
    "alias",
    (
        "FINAL-REVIEW-CHAPTER-01",
        "FINAL-REVIEW-CHAPTER-+1",
        "FINAL-REVIEW-CHAPTER- 1",
        "FINAL-REVIEW-CHAPTER--1",
        "FINAL-REVIEW-CHAPTER-",
    ),
)
def test_chapter_practice_aliases_cannot_create_independent_sessions(
    tmp_path: Path,
    alias: str,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        response = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
                "stage_source_id": alias,
            },
        )
        with database.session_factory() as session:
            alias_attempt_count = session.scalar(
                select(func.count(StageAttempt.id)).where(
                    StageAttempt.content_version_id == content_version_id,
                    StageAttempt.stage_source_id == alias,
                )
            )
    finally:
        client.close()

    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "final_review_chapter_invalid"}
    assert alias_attempt_count == 0


def test_candidate_final_review_landing_and_assembly_tell_the_same_truth(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        assert landing.status_code == 200
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
    finally:
        client.close()

    body = landing.json()
    assert set(body) == {
        "actions",
        "algorithm_version",
        "anchors",
        "content_version_id",
        "content_version_label",
        "course_id",
        "course_title",
        "diagnosis",
        "diagnostic_question_count",
        "estimated_minutes",
        "practice_chapters",
    }
    assert body["algorithm_version"] == "final-review-v3"
    assert body["content_version_id"] == content_version_id
    assert body["diagnostic_question_count"] == 24
    assert body["estimated_minutes"] == 50
    assert len(body["anchors"]) == 8
    assert body["actions"] == [
        {
            "kind": "start_diagnosis",
            "title": "开始全课程综合诊断",
            "reason": (
                "全课程综合诊断共 24 题，覆盖 8 章、每章 3 题，"
                "覆盖选择题、判断题、填空题、名词解释题、简答题、综合题，"
                "预计 50 分钟; 完成后再按正式证据安排复习。"
            ),
            "target_url": f"/learn/final?courseId={course_id}",
            "stage_source_id": "FINAL-REVIEW",
        }
    ]
    assert "每章约" not in body["actions"][0]["reason"]
    assert [chapter["chapter_order"] for chapter in body["practice_chapters"]] == list(
        range(1, 9)
    )
    assert all(chapter["available"] is True for chapter in body["practice_chapters"])
    assert all(chapter["available_question_count"] >= 20 for chapter in body["practice_chapters"])
    assert all(
        chapter["review_band_counts"].keys()
        == {"foundation", "core", "challenge"}
        for chapter in body["practice_chapters"]
    )
    assert [chapter["available_question_count"] for chapter in body["practice_chapters"]] == [
        35,
        50,
        54,
        45,
        32,
        27,
        45,
        23,
    ]
    assert [chapter["review_band_counts"] for chapter in body["practice_chapters"]] == [
        {"foundation": 25, "core": 6, "challenge": 4},
        {"foundation": 32, "core": 10, "challenge": 8},
        {"foundation": 27, "core": 14, "challenge": 13},
        {"foundation": 19, "core": 15, "challenge": 11},
        {"foundation": 14, "core": 8, "challenge": 10},
        {"foundation": 16, "core": 7, "challenge": 4},
        {"foundation": 29, "core": 10, "challenge": 6},
        {"foundation": 8, "core": 7, "challenge": 8},
    ]
    assert sum(chapter["available_question_count"] for chapter in body["practice_chapters"]) == 311
    assert set(assembly) == {
        "blueprint_source_id",
        "candidate_pool_identity",
        "composition_digest",
        "estimated_minutes",
        "excluded_source_ids",
        "question_count",
        "question_source_ids",
        "random_seed",
        "review_band_counts",
        "stage_attempt_id",
        "standardized_type_counts",
        "type_group_counts",
        "attempt_number",
    }
    assert assembly["question_count"] == body["diagnostic_question_count"] == 24
    assert assembly["type_group_counts"] == {
        "objective": 16,
        "expression": 5,
        "integrated": 3,
    }
    assert assembly["estimated_minutes"] == body["estimated_minutes"] == 50
    assert isinstance(assembly["composition_digest"], str)
    assert len(assembly["composition_digest"]) == 64
    with database.session_factory() as session:
        eligible_governance_count = session.scalar(
            select(func.count(QuestionGovernance.id)).where(
                QuestionGovernance.content_version_id == content_version_id,
                QuestionGovernance.default_pool_eligible.is_(True),
            )
        )
    # This verification intentionally runs after the HTTP client assertions;
    # dispose the connection it checks out after the client's lifecycle ended.
    database.engine.dispose()
    assert eligible_governance_count == 313


def test_open_candidate_diagnostic_returns_recovery_facts_bound_to_snapshot(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        duplicate = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": client.post(
                    "/api/v1/learning/sessions",
                    json={
                        "course_id": course_id,
                        "content_version_id": content_version_id,
                        "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    },
                ).json()["id"],
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
        assert duplicate.status_code == 409
        detail = duplicate.json()["detail"]
        assert detail["code"] == "stage_attempt_in_progress"
        assert detail["stage_attempt_id"] == assembly["stage_attempt_id"]
        assert detail["blueprint_source_id"] == "FINAL-REVIEW-V3"
        assert detail["composition_digest"] == assembly["composition_digest"]
        assert detail["question_count"] == 24
        assert detail["question_source_ids"] == assembly["question_source_ids"]
        assert detail["random_seed"] == assembly["random_seed"]
        assert detail["candidate_pool_identity"]["content_version_id"] == content_version_id
        with database.session_factory() as session:
            attempt = session.get(StageAttempt, assembly["stage_attempt_id"])
            assert attempt is not None
            assert attempt.composition_snapshot == {
                "algorithm_version": "final-review-v3",
                "blueprint_source_id": "FINAL-REVIEW-V3",
                "candidate_pool_identity": detail["candidate_pool_identity"],
                "chapter_orders": list(range(1, 9)),
                "composition_digest": assembly["composition_digest"],
                "estimated_minutes": 50,
                "question_source_ids": assembly["question_source_ids"],
                "random_seed": assembly["random_seed"],
                "review_band_counts": assembly["review_band_counts"],
                "standardized_type_counts": assembly["standardized_type_counts"],
                "type_group_counts": assembly["type_group_counts"],
            }
    finally:
        client.close()


def test_diagnostic_single_answer_does_not_disclose_score_or_answer(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        session_response = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
        assert session_response.status_code in {200, 201}
        session_id = session_response.json()["id"]
        question_id = assembly["question_source_ids"][0]
        with client.app.state.database.session_factory() as session:
            question = session.scalar(select(Question).where(
                Question.content_version_id == content_version_id,
                Question.source_id == question_id,
            ))
            assert question is not None
            answer = question.standard_answer
        submitted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": "test:diagnostic-answer-redaction",
                "stage_attempt_id": assembly["stage_attempt_id"],
                "question_source_id": question_id,
                "response": answer,
            },
        )
        assert submitted.status_code == 201
        assert submitted.json()["correct"] is None
        assert submitted.json()["score"] is None
        assert submitted.json()["mastery"] == []

        detail = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{assembly['stage_attempt_id']}"
        )
        assert detail.status_code == 200
        item = next(item for item in detail.json()["questions"] if item["source_id"] == question_id)
        assert item["response"] == answer
        assert item["correct"] is None
        assert item["score"] is None
        assert item["standard_answer"] is None
        assert item["explanation"] is None
    finally:
        client.close()


def test_real_candidate_rejects_self_consistent_snapshot_identity_tamper(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        with database.session_factory.begin() as session:
            attempt = session.get(StageAttempt, str(assembly["stage_attempt_id"]))
            assert attempt is not None
            snapshot = dict(attempt.composition_snapshot)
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
            attempt.composition_snapshot = snapshot

        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
    finally:
        client.close()

    assert landing.status_code == 409
    assert landing.json()["detail"]["code"] == (
        "final_review_diagnostic_snapshot_invalid"
    )


def test_real_candidate_rejects_tampered_assignment_consumers_without_writes(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        selected_ids = list(assembly["question_source_ids"])
        with database.session_factory.begin() as session:
            selected_source_id = session.scalar(
                select(Question.source_id)
                .join(
                    QuestionGovernance,
                    QuestionGovernance.question_id == Question.id,
                )
                .where(
                    Question.content_version_id == content_version_id,
                    Question.source_id.in_(selected_ids),
                    func.lower(func.trim(QuestionGovernance.auto_score_eligibility))
                    != "rubric_assisted",
                )
                .order_by(Question.source_id)
                .limit(1)
            )
            assert selected_source_id is not None
            chapter_order, standardized_type, review_band = session.execute(
                select(
                    KnowledgePoint.chapter_order,
                    QuestionGovernance.standardized_type,
                    QuestionGovernance.review_difficulty_band,
                )
                .select_from(Question)
                .join(
                    QuestionGovernance,
                    QuestionGovernance.question_id == Question.id,
                )
                .join(
                    QuestionKnowledgePoint,
                    QuestionKnowledgePoint.question_id == Question.id,
                )
                .join(
                    KnowledgePoint,
                    KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
                )
                .where(
                    Question.content_version_id == content_version_id,
                    Question.source_id == selected_source_id,
                    QuestionKnowledgePoint.is_primary.is_(True),
                )
            ).one()
            replacement_source_id = session.scalar(
                select(Question.source_id)
                .join(
                    QuestionGovernance,
                    QuestionGovernance.question_id == Question.id,
                )
                .join(
                    QuestionKnowledgePoint,
                    QuestionKnowledgePoint.question_id == Question.id,
                )
                .join(
                    KnowledgePoint,
                    KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
                )
                .where(
                    Question.content_version_id == content_version_id,
                    Question.review_status == "approved",
                    Question.source_id.not_in(selected_ids),
                    QuestionGovernance.content_version_id == content_version_id,
                    QuestionGovernance.default_pool_eligible.is_(True),
                    QuestionGovernance.standardized_type == standardized_type,
                    QuestionGovernance.review_difficulty_band == review_band,
                    func.lower(func.trim(QuestionGovernance.auto_score_eligibility))
                    != "rubric_assisted",
                    QuestionKnowledgePoint.is_primary.is_(True),
                    KnowledgePoint.content_version_id == content_version_id,
                    KnowledgePoint.chapter_order == chapter_order,
                )
                .order_by(Question.source_id)
                .limit(1)
            )
            assert replacement_source_id is not None
            attempt = session.get(StageAttempt, str(assembly["stage_attempt_id"]))
            assert attempt is not None
            session_id = attempt.session_id
            tampered_ids = [
                replacement_source_id if item == selected_source_id else item
                for item in selected_ids
            ]
            snapshot = dict(attempt.composition_snapshot)
            snapshot["question_source_ids"] = tampered_ids
            candidate_identity = dict(snapshot["candidate_pool_identity"])
            snapshot["composition_digest"] = final_review_v3_composition_digest(
                content_version_identity={
                    "blueprint_source_id": str(
                        candidate_identity["blueprint_source_id"]
                    ),
                    "candidate_pool_sha256": str(
                        candidate_identity["candidate_pool_sha256"]
                    ),
                },
                question_source_ids=tampered_ids,
                random_seed=int(snapshot["random_seed"]),
                review_band_counts=dict(snapshot["review_band_counts"]),
                standardized_type_counts=dict(
                    snapshot["standardized_type_counts"]
                ),
                type_group_counts=dict(snapshot["type_group_counts"]),
            )
            attempt.question_source_ids = tampered_ids
            attempt.composition_snapshot = snapshot

        count_models = (
            QuestionAttempt,
            MasteryState,
            WrongBookEntry,
            ReviewSchedule,
            LearningEvent,
        )
        with database.session_factory() as session:
            before_counts = {
                model.__tablename__: session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in count_models
            }

        detail = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{assembly['stage_attempt_id']}"
        )
        submitted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": "tampered-v3-assignment",
                "stage_attempt_id": assembly["stage_attempt_id"],
                "question_source_id": replacement_source_id,
                "response": "A",
            },
        )
        asset = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{assembly['stage_attempt_id']}/questions/{replacement_source_id}/"
            "assets/NO-SUCH-ASSET/primary"
        )
        with database.session_factory() as session:
            after_counts = {
                model.__tablename__: session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in count_models
            }
    finally:
        client.close()

    assert detail.status_code == submitted.status_code == asset.status_code == 409
    assert all(
        response.json()["detail"]["code"]
        == "final_review_diagnostic_snapshot_invalid"
        for response in (detail, submitted, asset)
    )
    assert after_counts == before_counts


@pytest.mark.parametrize("identity_drift", ["blueprint", "stage_source"])
def test_real_candidate_rejects_v3_identity_drift_everywhere(
    tmp_path: Path,
    identity_drift: str,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        with database.session_factory.begin() as session:
            attempt = session.get(StageAttempt, str(assembly["stage_attempt_id"]))
            assert attempt is not None
            session_id = attempt.session_id
            if identity_drift == "blueprint":
                attempt.blueprint_source_id = FINAL_REVIEW_BLUEPRINT_SOURCE_ID
            else:
                assert identity_drift == "stage_source"
                attempt.stage_source_id = "STG-01-1"
        count_models = (
            QuestionAttempt,
            MasteryState,
            WrongBookEntry,
            ReviewSchedule,
            LearningEvent,
        )
        with database.session_factory() as session:
            before_counts = {
                model.__tablename__: session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in count_models
            }
        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        detail = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{assembly['stage_attempt_id']}"
        )
        submitted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": "v3-blueprint-downgrade",
                "stage_attempt_id": assembly["stage_attempt_id"],
                "question_source_id": assembly["question_source_ids"][0],
                "response": "A",
            },
        )
        evaluated = client.post(
            "/api/v1/stages/evaluate",
            json={
                "session_id": session_id,
                "stage_attempt_id": assembly["stage_attempt_id"],
            },
        )
        with database.session_factory() as session:
            after_counts = {
                model.__tablename__: session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in count_models
            }
    finally:
        client.close()

    assert all(
        response.status_code == 409
        for response in (landing, detail, submitted, evaluated)
    )
    assert landing.json()["detail"]["code"] == (
        "final_review_v3_blueprint_invalid"
        if identity_drift == "blueprint"
        else "final_review_v3_identity_invalid"
    )
    assert after_counts == before_counts


def test_partial_candidate_v3_governance_fails_closed_instead_of_falling_back(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        with database.session_factory.begin() as session:
            governance = session.scalar(
                select(QuestionGovernance)
                .join(Question, Question.id == QuestionGovernance.question_id)
                .where(
                    Question.content_version_id == content_version_id,
                    QuestionGovernance.default_pool_eligible.is_(True),
                )
                .limit(1)
            )
            assert governance is not None
            governance.review_difficulty_band = None
        response = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
    finally:
        client.close()

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "final_review_v3_governance_incomplete"
    }


def test_real_persisted_v3_cannot_fall_back_when_governance_is_disabled(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        with database.session_factory.begin() as session:
            for governance in session.scalars(
                select(QuestionGovernance).where(
                    QuestionGovernance.content_version_id == content_version_id
                )
            ):
                governance.review_difficulty_band = None
        response = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
    finally:
        client.close()

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "final_review_v3_governance_incomplete"
    }


def test_misowned_v3_governance_fails_landing_and_open_snapshot_replay(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    source_content_version_id = str(
        client.app.state.beginner_full_path_review["source_content_version_id"]
    )
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        with database.session_factory.begin() as session:
            assert session.get(ContentVersion, source_content_version_id) is not None
            governance = session.scalar(
                select(QuestionGovernance)
                .join(Question, Question.id == QuestionGovernance.question_id)
                .where(
                    Question.content_version_id == content_version_id,
                    QuestionGovernance.default_pool_eligible.is_(True),
                )
                .limit(1)
            )
            assert governance is not None
            governance.content_version_id = source_content_version_id
        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        replay = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": client.post(
                    "/api/v1/learning/sessions",
                    json={
                        "course_id": course_id,
                        "content_version_id": content_version_id,
                        "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    },
                ).json()["id"],
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
    finally:
        client.close()

    assert assembly["blueprint_source_id"] == "FINAL-REVIEW-V3"
    assert landing.status_code == 409
    assert landing.json()["detail"] == {
        "code": "final_review_v3_governance_incomplete"
    }
    assert replay.status_code == 409
    assert replay.json()["detail"] == {
        "code": "final_review_diagnostic_snapshot_invalid"
    }


def test_changed_candidate_metadata_invalidates_open_v3_snapshot(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        assembly = _assemble_final_review(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
        )
        with database.session_factory.begin() as session:
            question_id = str(assembly["question_source_ids"][0])
            governance = session.scalar(
                select(QuestionGovernance)
                .join(Question, Question.id == QuestionGovernance.question_id)
                .where(
                    Question.content_version_id == content_version_id,
                    Question.source_id == question_id,
                )
            )
            assert governance is not None
            governance.review_difficulty_band = (
                "challenge"
                if governance.review_difficulty_band != "challenge"
                else "foundation"
            )
        session = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
        assert session.status_code in {200, 201}
        response = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": session.json()["id"],
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
    finally:
        client.close()

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "final_review_diagnostic_snapshot_invalid"
    }


def test_candidate_v3_chapter_practice_uses_all_bands_across_chapters_and_seeds(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        with database.session_factory() as session:
            bands_by_question = dict(
                session.execute(
                    select(Question.source_id, QuestionGovernance.review_difficulty_band)
                    .join(
                        QuestionGovernance,
                        QuestionGovernance.question_id == Question.id,
                    )
                    .where(Question.content_version_id == content_version_id)
                ).tuples().all()
            )
        for chapter_order, seed in enumerate(
            (3, 11, 29, 47, 71, 101, 131, 211),
            start=1,
        ):
            monkeypatch.setattr(
                learning_api.secrets,
                "randbits",
                lambda _bits, value=seed: value,
            )
            assembly = _assemble_chapter_practice(
                client,
                course_id=course_id,
                content_version_id=content_version_id,
                chapter_order=chapter_order,
            )
            assert assembly["blueprint_source_id"] == "FINAL-REVIEW-CHAPTER-V3"
            assert assembly["question_count"] == 20
            assert {
                bands_by_question[source_id]
                for source_id in assembly["question_source_ids"]
            } == {"foundation", "core", "challenge"}
    finally:
        client.close()


def test_v3_chapter_practice_excludes_prior_correct_and_prefers_weak_incorrect(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    monkeypatch.setattr(learning_api.secrets, "randbits", lambda _bits: 211)
    try:
        first = _assemble_chapter_practice(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
            chapter_order=1,
        )
        landing_before = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        assert landing_before.status_code == 200
        with database.session_factory.begin() as session:
            attempt = session.get(StageAttempt, first["stage_attempt_id"])
            assert attempt is not None
            selected_rows = list(
                session.execute(
                    select(
                        Question.source_id,
                        Question.raw_data,
                        QuestionGovernance.review_difficulty_band,
                        KnowledgePoint.source_id,
                    )
                    .join(
                        QuestionGovernance,
                        QuestionGovernance.question_id == Question.id,
                    )
                    .join(
                        QuestionKnowledgePoint,
                        QuestionKnowledgePoint.question_id == Question.id,
                    )
                    .join(
                        KnowledgePoint,
                        KnowledgePoint.id
                        == QuestionKnowledgePoint.knowledge_point_id,
                    )
                    .where(
                        Question.content_version_id == content_version_id,
                        Question.source_id.in_(first["question_source_ids"]),
                        QuestionKnowledgePoint.is_primary.is_(True),
                    )
                ).tuples()
            )
            incorrect_source_id, _, _, incorrect_point_id = next(
                row
                for row in selected_rows
                if row[2] != "core" and not str(row[1].get("重复组") or "").strip()
            )
            correct_source_id, _, correct_band, _ = next(
                row for row in selected_rows if row[0] != incorrect_source_id
            )
            malformed_source_id = next(
                source_id
                for source_id, _, band, _ in selected_rows
                if band == "core"
                and source_id not in {incorrect_source_id, correct_source_id}
            )
            additional_correct_source_id = next(
                source_id
                for source_id, _, _, _ in selected_rows
                if source_id
                not in {
                    incorrect_source_id,
                    correct_source_id,
                    malformed_source_id,
                }
            )
            attempt.completed_at = datetime.now(UTC)
            attempt.weak_knowledge_point_source_ids = [incorrect_point_id]
            session.add_all(
                [
                    QuestionAttempt(
                        session_id=attempt.session_id,
                        user_id=attempt.user_id,
                        course_id=attempt.course_id,
                        content_version_id=attempt.content_version_id,
                        stage_attempt_id=attempt.id,
                        stage_source_id=attempt.stage_source_id,
                        question_source_id=correct_source_id,
                        knowledge_point_source_ids=[],
                        response="A",
                        correct=True,
                        score=1.0,
                        confidence=1.0,
                        scoring_method="fixture",
                        scoring_version="fixture-v1",
                        client_event_id="v3-practice-correct",
                        result_snapshot={},
                    ),
                    QuestionAttempt(
                        session_id=attempt.session_id,
                        user_id=attempt.user_id,
                        course_id=attempt.course_id,
                        content_version_id=attempt.content_version_id,
                        stage_attempt_id=attempt.id,
                        stage_source_id=attempt.stage_source_id,
                        question_source_id=incorrect_source_id,
                        knowledge_point_source_ids=[incorrect_point_id],
                        response="B",
                        correct=False,
                        score=0.0,
                        confidence=1.0,
                        scoring_method="fixture",
                        scoring_version="fixture-v1",
                        client_event_id="v3-practice-incorrect",
                        result_snapshot={},
                    ),
                ]
            )
        landing_after = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        assert landing_after.status_code == 200
        before_chapter = landing_before.json()["practice_chapters"][0]
        after_chapter = landing_after.json()["practice_chapters"][0]
        assert after_chapter["available_question_count"] == (
            before_chapter["available_question_count"] - 1
        )
        assert after_chapter["review_band_counts"][correct_band] == (
            before_chapter["review_band_counts"][correct_band] - 1
        )
        with database.session_factory.begin() as session:
            attempt = session.get(StageAttempt, first["stage_attempt_id"])
            assert attempt is not None
            session.add(
                QuestionAttempt(
                    session_id=attempt.session_id,
                    user_id=attempt.user_id,
                    course_id=attempt.course_id,
                    content_version_id=str(
                        client.app.state.beginner_full_path_review[
                            "source_content_version_id"
                        ]
                    ),
                    stage_attempt_id=attempt.id,
                    stage_source_id=f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}2",
                    question_source_id=malformed_source_id,
                    knowledge_point_source_ids=[],
                    response="A",
                    correct=True,
                    score=1.0,
                    confidence=1.0,
                    scoring_method="fixture",
                    scoring_version="fixture-v1",
                    client_event_id="v3-practice-cross-version-stage-mismatch",
                    result_snapshot={},
                )
            )
        landing_after_malformed = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        assert landing_after_malformed.status_code == 200
        assert landing_after_malformed.json()["practice_chapters"][0] == after_chapter
        second_session = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
            },
        )
        assert second_session.status_code == 200
        rejected = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": second_session.json()["id"],
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                "chapter_order": 1,
                "question_count": after_chapter["available_question_count"] + 1,
            },
        )
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == {
            "code": "final_review_chapter_question_count_exceeds_inventory",
            "requested": after_chapter["available_question_count"] + 1,
            "available": after_chapter["available_question_count"],
        }
        with database.session_factory.begin() as session:
            attempt = session.get(StageAttempt, first["stage_attempt_id"])
            assert attempt is not None
            session.add(
                QuestionAttempt(
                    session_id=attempt.session_id,
                    user_id=attempt.user_id,
                    course_id=attempt.course_id,
                    content_version_id=attempt.content_version_id,
                    stage_attempt_id=attempt.id,
                    stage_source_id=attempt.stage_source_id,
                    question_source_id=additional_correct_source_id,
                    knowledge_point_source_ids=[],
                    response="A",
                    correct=True,
                    score=1.0,
                    confidence=1.0,
                    scoring_method="fixture",
                    scoring_version="fixture-v1",
                    client_event_id="v3-practice-additional-correct",
                    result_snapshot={},
                )
            )
        question_attempt_query_count = 0

        def count_question_attempt_query(
            _connection,
            _cursor,
            statement,
            _parameters,
            _context,
            _executemany,
        ):
            nonlocal question_attempt_query_count
            if "question_attempts" in statement.lower():
                question_attempt_query_count += 1

        event.listen(
            database.engine,
            "before_cursor_execute",
            count_question_attempt_query,
        )
        try:
            landing_many_correct = client.get(
                "/api/v1/learning/final-review",
                params={"course_id": course_id},
            )
        finally:
            event.remove(
                database.engine,
                "before_cursor_execute",
                count_question_attempt_query,
            )
        assert landing_many_correct.status_code == 200
        assert question_attempt_query_count == 1
        second = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": second_session.json()["id"],
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                "chapter_order": 1,
                "question_count": 20,
            },
        )
        assert second.status_code == 200
        with database.session_factory() as session:
            attempts = list(
                session.scalars(
                    select(StageAttempt)
                    .where(
                        StageAttempt.content_version_id == content_version_id,
                        StageAttempt.stage_source_id
                        == f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                    )
                    .order_by(StageAttempt.attempt_number)
                )
            )
    finally:
        client.close()

    assert len(attempts) == 2
    assert correct_source_id not in second.json()["question_source_ids"]
    assert incorrect_source_id in second.json()["question_source_ids"]
    assert malformed_source_id in second.json()["question_source_ids"]
    expected_exclusions = sorted(
        [correct_source_id, additional_correct_source_id]
    )
    assert attempts[-1].excluded_question_source_ids == expected_exclusions
    assert second.json()["excluded_source_ids"] == expected_exclusions


def test_generic_session_enforces_v3_chapter_prior_correct_exclusions(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    monkeypatch.setattr(learning_api.secrets, "randbits", lambda _bits: 211)
    try:
        first = _assemble_chapter_practice(
            client,
            course_id=course_id,
            content_version_id=content_version_id,
            chapter_order=1,
        )
        correct_source_id = str(first["question_source_ids"][0])
        with database.session_factory.begin() as session:
            prior_attempt = session.get(StageAttempt, first["stage_attempt_id"])
            assert prior_attempt is not None
            prior_attempt.completed_at = datetime.now(UTC)
            session.add(
                QuestionAttempt(
                    session_id=prior_attempt.session_id,
                    user_id=prior_attempt.user_id,
                    course_id=prior_attempt.course_id,
                    content_version_id=prior_attempt.content_version_id,
                    stage_attempt_id=prior_attempt.id,
                    stage_source_id=prior_attempt.stage_source_id,
                    question_source_id=correct_source_id,
                    knowledge_point_source_ids=[],
                    response="A",
                    correct=True,
                    score=1.0,
                    confidence=1.0,
                    scoring_method="fixture",
                    scoring_version="fixture-v1",
                    client_event_id="generic-session-prior-correct",
                    result_snapshot={},
                )
            )
        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        assert landing.status_code == 200
        displayed_capacity = landing.json()["practice_chapters"][0][
            "available_question_count"
        ]
        assert displayed_capacity == 34
        generic_session = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
            },
        )
        assert generic_session.status_code == 201
        rejected = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": generic_session.json()["id"],
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                "chapter_order": 1,
                "question_count": displayed_capacity + 1,
            },
        )
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == {
            "code": "final_review_chapter_question_count_exceeds_inventory",
            "requested": 35,
            "available": 34,
        }
        with database.session_factory() as session:
            count_after_rejection = session.scalar(
                select(func.count(StageAttempt.id)).where(
                    StageAttempt.content_version_id == content_version_id,
                    StageAttempt.stage_source_id
                    == f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                )
            )
        accepted = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": generic_session.json()["id"],
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                "chapter_order": 1,
                "question_count": 20,
            },
        )
        assert accepted.status_code == 200
        with database.session_factory() as session:
            persisted = session.get(StageAttempt, accepted.json()["stage_attempt_id"])
            assert persisted is not None
    finally:
        client.close()

    assert count_after_rejection == 1
    assert correct_source_id not in accepted.json()["question_source_ids"]
    assert accepted.json()["excluded_source_ids"] == [correct_source_id]
    assert persisted.excluded_question_source_ids == [correct_source_id]


def test_landing_marks_v3_chapter_unavailable_when_duplicate_groups_leave_two_bands(
    tmp_path: Path,
) -> None:
    client, course_id, content_version_id = _candidate_client(tmp_path)
    database = client.app.state.database
    try:
        with database.session_factory.begin() as session:
            questions = list(
                session.scalars(
                    select(Question)
                    .join(
                        QuestionGovernance,
                        QuestionGovernance.question_id == Question.id,
                    )
                    .where(
                        Question.content_version_id == content_version_id,
                        QuestionGovernance.default_pool_eligible.is_(True),
                        QuestionGovernance.review_difficulty_band == "foundation",
                        Question.chapter == "操作系统引论",
                    )
                    .order_by(Question.source_id)
                )
            )
            assert len(questions) >= 3
            for index, question in enumerate(questions):
                question.raw_data = {
                    **question.raw_data,
                    "重复组": (
                        "landing-foundation-a"
                        if index < len(questions) - 1
                        else "landing-foundation-b"
                    ),
                }
        landing = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": course_id},
        )
        session = client.post(
            "/api/v1/learning/sessions",
            json={
                "course_id": course_id,
                "content_version_id": content_version_id,
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
            },
        )
        assert session.status_code == 201
        with database.session_factory() as check:
            before_attempt_count = check.scalar(
                select(func.count(StageAttempt.id)).where(
                    StageAttempt.content_version_id == content_version_id,
                    StageAttempt.stage_source_id
                    == f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                )
            )
        assembly = client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": session.json()["id"],
                "stage_source_id": f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                "chapter_order": 1,
                "question_count": 20,
            },
        )
        with database.session_factory() as check:
            after_attempt_count = check.scalar(
                select(func.count(StageAttempt.id)).where(
                    StageAttempt.content_version_id == content_version_id,
                    StageAttempt.stage_source_id
                    == f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}1",
                )
            )
    finally:
        client.close()

    assert landing.status_code == 200
    chapter = landing.json()["practice_chapters"][0]
    assert chapter["review_band_counts"]["foundation"] == 2
    assert chapter["available"] is False
    assert assembly.status_code == 409
    assert assembly.json()["detail"] == {
        "code": "final_review_v3_chapter_band_inventory_incomplete",
        "review_band_counts": {"foundation": 2, "core": 6, "challenge": 4},
    }
    assert after_attempt_count == before_attempt_count == 0
