"""SQLite regression for request markers when assembly rolls back."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session
from test_content_review_qa_authorization import _configure_signed_ledger

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    CoursePathContentBinding,
    Enrollment,
)
from os_agent_system.modules.learning.api import _start_stage_assembly_request
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningSession,
    QuestionAttempt,
    StageAttempt,
)
from os_agent_system.modules.learning.schemas import StageAssemblyRequest


@pytest.mark.parametrize("earlier_write", [False, True])
def test_marker_rolls_back_before_retry(
    database: Database, seeded_ids: dict[str, str], earlier_write: bool
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(
            Enrollment.course_id == seeded_ids["course_id"]
        ))
        binding_id = db.scalar(select(CoursePathContentBinding.id).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"]
        ))
        learning = LearningSession(
            user_id=user_id, course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding_id, stage_source_id="STG-01-1",
        )
        db.add(learning)
        db.flush()
        session_id = learning.id
    payload = StageAssemblyRequest(
        session_id=session_id, stage_source_id="STG-01-1", client_request_id=uuid4()
    )
    with database.session_factory() as db:
        learning = db.get(LearningSession, session_id)
        if earlier_write:
            learning.current_chapter = "synthetic transient change"
            db.flush()
        assert _start_stage_assembly_request(db, learning, payload) is not None
        db.rollback()
    with database.session_factory() as db:
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.event_type == "stage_assembly_request"
        )) == 0
        learning = db.get(LearningSession, session_id)
        assert learning.current_chapter is None
        assert _start_stage_assembly_request(db, learning, payload) is not None
        db.rollback()


def test_review_qa_charges_one_marker_for_existing_attempt_and_respects_cap(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id).where(
            Enrollment.course_id == seeded_ids["course_id"]
        ))
        version = db.get(ContentVersion, seeded_ids["content_version_id"])
        active = db.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"],
            CoursePathContentBinding.status == "active",
        ))
        active.status = "retired"
        version.status, version.teacher_approved = "staging", False
        draft = CoursePathContentBinding(
            course_id=active.course_id, path_type="course_current",
            content_version_id=version.id, status="draft",
        )
        db.add(draft)
        db.flush()
        authorization = ContentReviewQaAuthorization(
            user_id=user_id, course_id=seeded_ids["course_id"],
            course_path_binding_id=draft.id, content_version_id=version.id,
            intended_delta_sha256="a" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1), status="active",
        )
        db.add(authorization)
        authorization.intended_delta_sha256 = _configure_signed_ledger(
            tmp_path, monkeypatch, user_id=user_id, course_id=seeded_ids["course_id"],
            binding_id=draft.id, version_id=version.id,
            allowed_tables={"learning_sessions": 1, "learning_events": 3, "stage_attempts": 1},
            allowed_event_types=["session_started", "stage_assembled"],
        )
        db.flush()
        authorization_id = authorization.id

    created = client.post("/api/v1/learning/sessions", json={
        **seeded_ids, "stage_source_id": "STG-01-1",
    })
    assert created.status_code == 201, created.json()
    payload = {"session_id": created.json()["id"], "stage_source_id": "STG-01-1",
               "client_request_id": str(uuid4())}
    first = client.post("/api/v1/stages/assemble", json=payload)
    assert first.status_code == 200, first.json()
    other = {**payload, "client_request_id": str(uuid4())}
    bound = client.post("/api/v1/stages/assemble", json=other)
    assert bound.status_code == 409, bound.json()
    assert bound.json()["detail"]["code"] == "stage_attempt_in_progress"
    replay = client.post("/api/v1/stages/assemble", json=other)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "stage_request_already_assembled"
    denied = client.post("/api/v1/stages/assemble", json={
        **payload, "client_request_id": str(uuid4()),
    })
    assert denied.status_code == 409
    assert denied.json()["detail"]["code"] == "review_qa_delta_limit_reached"
    fence_denied = client.post("/api/v1/stages/assemble/fence", json={
        **payload, "client_request_id": str(uuid4()),
    })
    assert fence_denied.status_code == 409
    assert fence_denied.json()["detail"]["code"] == "review_qa_delta_limit_reached"
    with database.session_factory() as db:
        authorization = db.get(ContentReviewQaAuthorization, authorization_id)
        assert authorization.usage_counters == {
            "learning_sessions": 1, "learning_events": 3, "stage_attempts": 1,
        }
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.event_type == "stage_assembly_request"
        )) == 2


@pytest.mark.parametrize("outcome", ["fence", "assembly", "existing_attempt"])
def test_commit_failure_is_not_reported_as_a_confirmed_outcome(
    client: TestClient, database: Database, seeded_ids: dict[str, str], outcome: str,
) -> None:
    created = client.post("/api/v1/learning/sessions", json={
        **seeded_ids, "stage_source_id": "STG-01-1",
    })
    assert created.status_code == 201, created.json()
    payload = {"session_id": created.json()["id"], "stage_source_id": "STG-01-1",
               "client_request_id": str(uuid4())}
    if outcome == "existing_attempt":
        first = client.post("/api/v1/stages/assemble", json={
            **payload, "client_request_id": str(uuid4()),
        })
        assert first.status_code == 200, first.json()
    marker = "stage-assembly:" + payload["client_request_id"]

    def fail_receipt_commit(session: Session) -> None:
        for item in session.new.union(session.dirty):
            if (isinstance(item, LearningEvent) and item.client_event_id == marker
                    and isinstance(item.payload, dict)
                    and (item.payload.get("cancelled") or item.payload.get("stage_attempt_id"))):
                raise RuntimeError("synthetic receipt commit failure")

    event.listen(Session, "before_commit", fail_receipt_commit)
    try:
        fault_client = TestClient(
            client.app, raise_server_exceptions=False, headers=dict(client.headers),
        )
        endpoint = (
            "/api/v1/stages/assemble/fence" if outcome == "fence" else "/api/v1/stages/assemble"
        )
        result = fault_client.post(endpoint, json=payload)
    finally:
        event.remove(Session, "before_commit", fail_receipt_commit)
    assert result.status_code == 500, result.text
    with database.session_factory() as db:
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.client_event_id == marker,
        )) == 0
        expected_attempts = 1 if outcome == "existing_attempt" else 0
        assert db.scalar(select(func.count(StageAttempt.id))) == expected_attempts


def test_evaluation_commit_failure_does_not_report_a_finished_attempt(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    created = client.post("/api/v1/learning/sessions", json={
        **seeded_ids, "stage_source_id": "STG-01-1",
    })
    assert created.status_code == 201, created.json()
    session_id = created.json()["id"]
    assembled = client.post("/api/v1/stages/assemble", json={
        "session_id": session_id, "stage_source_id": "STG-01-1", "client_request_id": str(uuid4()),
    })
    assert assembled.status_code == 200, assembled.json()
    attempt_id = assembled.json()["stage_attempt_id"]
    submitted = client.post(f"/api/v1/learning/sessions/{session_id}/attempts", json={
        "client_event_id": "evaluation-commit-test:" + str(uuid4()), "stage_attempt_id": attempt_id,
        "question_source_id": assembled.json()["question_source_ids"][0], "response": "A",
    })
    assert submitted.status_code == 201, submitted.json()

    def mark_evaluation_flush(session: Session, _context: object, _instances: object) -> None:
        if any(
            isinstance(item, StageAttempt) and item.id == attempt_id
            and item.completed_at is not None
            for item in session.dirty
        ):
            session.info["synthetic_evaluation_written"] = True

    def fail_evaluation_commit(session: Session) -> None:
        if session.info.get("synthetic_evaluation_written"):
            raise RuntimeError("synthetic evaluation commit failure")

    event.listen(Session, "before_flush", mark_evaluation_flush)
    event.listen(Session, "before_commit", fail_evaluation_commit)
    try:
        fault_client = TestClient(
            client.app, raise_server_exceptions=False, headers=dict(client.headers),
        )
        result = fault_client.post("/api/v1/stages/evaluate", json={
            "session_id": session_id, "stage_attempt_id": attempt_id,
        })
    finally:
        event.remove(Session, "before_flush", mark_evaluation_flush)
        event.remove(Session, "before_commit", fail_evaluation_commit)
    assert result.status_code == 500, result.text
    with database.session_factory() as db:
        assert db.get(StageAttempt, attempt_id).completed_at is None
        assert db.scalar(select(func.count(LearningEvent.id)).where(
            LearningEvent.event_type == "stage_evaluated",
        )) == 0
        assert db.scalar(select(func.count(QuestionAttempt.id)).where(
            QuestionAttempt.stage_attempt_id == attempt_id,
        )) == 1
