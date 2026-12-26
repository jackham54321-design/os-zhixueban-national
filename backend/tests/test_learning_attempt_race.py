from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import Enrollment
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.models import QuestionAttempt


def _fixture_answer(question_source_id: str) -> str:
    return {"Q-0001": "A", "Q-0002": "C", "Q-9999": "B"}[question_source_id]


def _assemble_stage(client: TestClient, session_id: str) -> dict[str, Any]:
    response = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert response.status_code == 200
    return response.json()


def _secure_attempt_payload(
    stage_attempt: dict[str, Any],
    *,
    client_event_id: str,
    response: str | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    question_source_id = str(stage_attempt["question_source_ids"][0])
    payload: dict[str, Any] = {
        "client_event_id": client_event_id,
        "stage_attempt_id": stage_attempt["stage_attempt_id"],
        "question_source_id": question_source_id,
        "response": response if response is not None else _fixture_answer(question_source_id),
    }
    if confidence is not None:
        payload["confidence"] = confidence
    return payload


def _conflict_row(
    *,
    session_id: str,
    user_id: str,
    course_id: str,
    content_version_id: str,
    stage_attempt_id: str,
    question_source_id: str,
    client_event_id: str,
    response: Any,
    confidence: float | None,
    result_snapshot: dict[str, Any],
) -> QuestionAttempt:
    return QuestionAttempt(
        session_id=session_id,
        user_id=user_id,
        course_id=course_id,
        content_version_id=content_version_id,
        stage_attempt_id=stage_attempt_id,
        question_source_id=question_source_id,
        response=response,
        confidence=confidence,
        scoring_method="server_normalized_exact",
        scoring_version="normalized-exact-v1",
        scoring_evidence={"authority": "server_content"},
        review_status="not_required",
        client_event_id=client_event_id,
        result_snapshot=result_snapshot,
    )


def _seed_committed_winner(database: Database, row: QuestionAttempt) -> None:
    """在发起请求前，用独立连接把'并发胜者'行提交进库。

    模拟竞态窗口结束时胜者的落库结果。请求事务从 rate-limit 起就持有 SQLite 写锁
    (_increment_window 的 upsert)，无法在请求中途用另一连接写入，因此把胜者行
    前置提交;再配合 _bypass_preflight_checks 让本请求前置幂等 SELECT 判定'不存在'，
    从而在 flush 阶段真实撞上唯一约束。
    """
    with database.session_factory.begin() as session:
        session.add(row)


def _bypass_preflight_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """让 record_attempt 的前置幂等/重复检查判定'不存在'。

    模拟竞态窗口:另一请求的胜者行此刻才刚落库，本请求此前的前置 SELECT 看不到
    它(因此以为可以插入)，随后 INSERT 才撞唯一约束;而 _resolve(并发收口)走
    内联真实查询，能命中已提交的胜者行。
    """
    monkeypatch.setattr(
        learning_api,
        "_existing_attempt_by_event",
        lambda db, *, user_id, client_event_id: None,
    )
    monkeypatch.setattr(
        learning_api,
        "_duplicate_attempt_by_stage_question",
        lambda db, *, stage_attempt_id, question_source_id: None,
    )


def _question_attempt_count(database: Database) -> int:
    with database.session_factory() as session:
        return session.scalar(select(func.count()).select_from(QuestionAttempt)) or 0


def _fixture_user_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
    assert user_id is not None
    return user_id


def _new_session_and_stage(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> tuple[str, dict[str, Any]]:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "stage_source_id": "STG-01-1",
            "current_chapter": "进程管理",
        },
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    return session_id, _assemble_stage(client, session_id)


def test_concurrent_same_event_id_different_payload_returns_conflict(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id, stage_attempt = _new_session_and_stage(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    event_id = "race:same-event-different-payload"

    conflict = _conflict_row(
        session_id=session_id,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        stage_attempt_id=stage_attempt["stage_attempt_id"],
        question_source_id=question_source_id,
        client_event_id=event_id,
        response="WRONG-ANSWER",
        confidence=None,
        result_snapshot={},
    )
    _seed_committed_winner(database, conflict)
    _bypass_preflight_checks(monkeypatch)

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(stage_attempt, client_event_id=event_id),
    )

    # 撞 uq_question_attempts_user_client_event_id:同 event_id 异载荷必须 409
    # 冲突，而不是未处理的 500。
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "client_event_id_conflict"


def test_concurrent_same_question_different_event_id_is_already_attempted(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id, stage_attempt = _new_session_and_stage(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    user_id = _fixture_user_id(database, seeded_ids["course_id"])

    conflict = _conflict_row(
        session_id=session_id,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        stage_attempt_id=stage_attempt["stage_attempt_id"],
        question_source_id=question_source_id,
        client_event_id="race:same-question-other-event",
        response=_fixture_answer(question_source_id),
        confidence=None,
        result_snapshot={},
    )
    _seed_committed_winner(database, conflict)
    _bypass_preflight_checks(monkeypatch)

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt, client_event_id="race:same-question-this-event"
        ),
    )

    # 撞 uq_question_attempts_stage_question:同 stage+question 但不同 event_id
    # 必须 409 question_already_attempted，而不是未处理的 500。
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "question_already_attempted"


def test_concurrent_identical_double_submission_replays_winner_once(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id, stage_attempt = _new_session_and_stage(client, seeded_ids)
    question_source_id = str(stage_attempt["question_source_ids"][0])
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    event_id = "race:identical-double-submit"

    result_snapshot = {
        "id": "winner-attempt",
        "client_event_id": event_id,
        "question_source_id": question_source_id,
        "correct": True,
        "score": 1.0,
        "confidence": 0.8,
        "scoring_method": "server_normalized_exact",
        "scoring_version": "normalized-exact-v1",
        "review_status": "not_required",
        "mastery": [],
    }
    conflict = _conflict_row(
        session_id=session_id,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        stage_attempt_id=stage_attempt["stage_attempt_id"],
        question_source_id=question_source_id,
        client_event_id=event_id,
        response=_fixture_answer(question_source_id),
        confidence=0.8,
        result_snapshot=result_snapshot,
    )
    _seed_committed_winner(database, conflict)
    _bypass_preflight_checks(monkeypatch)

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt, client_event_id=event_id, confidence=0.8
        ),
    )

    # 完全相同的双提交:败者应重放胜者快照返回 201，且库内仅保留胜者一行。
    assert response.status_code == 201
    assert response.json()["client_event_id"] == event_id
    assert response.json()["question_source_id"] == question_source_id
    assert response.json()["score"] == 1.0
    assert _question_attempt_count(database) == 1
