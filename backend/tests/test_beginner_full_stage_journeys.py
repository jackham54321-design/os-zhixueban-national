"""Exercise every original beginner stage through real local HTTP transitions.

Only the rubric model is replaced by the existing offline exact-answer fixture.
No production state, source workbook or external model is touched.
"""
from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_qa_api import ScriptedGateway, _candidate, _response

from os_agent_system.modules.content.models import Question

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.beginner_full_path.local_review_app import (  # noqa: E402
    CURRICULUM,
    REVIEW_EMAIL,
    REVIEW_PASSWORD,
    create_local_review_app,
)

STAGES = [stage["stage_id"] for stage in json.loads(CURRICULUM.read_text())["stages"]]


@pytest.fixture(scope="module")
def journey_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    app = create_local_review_app(tmp_path_factory.mktemp("stage-journeys") / "review.db")
    try:
        with TestClient(app) as client:
            login = client.post("/api/v1/auth/login", json={
                "email": REVIEW_EMAIL, "password": REVIEW_PASSWORD,
            })
            assert login.status_code == 200
            client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            yield client
    finally:
        app.state.database.engine.dispose()


@pytest.mark.parametrize("stage_id", STAGES)
def test_every_stage_can_fail_remediate_and_pass_retest(
    journey_client: TestClient, stage_id: str,
) -> None:
    client = journey_client
    state = client.app.state.beginner_full_path_review
    version_id = state["content_version_id"]
    created = client.post("/api/v1/learning/sessions", json={
        "course_id": state["course_id"], "content_version_id": version_id,
        "stage_source_id": stage_id,
    })
    assert created.status_code == 201, (stage_id, created.text)
    session_id = created.json()["id"]
    with client.app.state.database.session_factory() as db:
        answers = dict(db.execute(select(Question.source_id, Question.standard_answer).where(
            Question.content_version_id == version_id,
            Question.review_status == "approved",
        )).all())

    def assemble() -> dict[str, Any]:
        response = client.post("/api/v1/stages/assemble", json={
            "session_id": session_id, "stage_source_id": stage_id,
        })
        assert response.status_code == 200, (stage_id, response.text)
        payload = response.json()
        ids = payload["question_source_ids"]
        assert ids and len(ids) == len(set(ids))
        detail = client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{payload['stage_attempt_id']}"
        )
        assert detail.status_code == 200, (stage_id, detail.text)
        assert len(detail.json()["questions"]) == len(ids)
        assert all(question["prompt"].strip() for question in detail.json()["questions"])
        return payload

    def submit_and_evaluate(assembly: dict[str, Any], *, first_round: bool) -> dict[str, Any]:
        for index, question_id in enumerate(assembly["question_source_ids"]):
            answer = answers[question_id]
            assert answer and answer.strip(), (stage_id, question_id)
            intentionally_wrong = first_round and index > 0
            attempted = client.post(f"/api/v1/learning/sessions/{session_id}/attempts", json={
                "client_event_id": f"journey:{stage_id}:{int(first_round)}:{index}",
                "stage_attempt_id": assembly["stage_attempt_id"],
                "question_source_id": question_id,
                "response": "本地验收故意错误答案" if intentionally_wrong else answer,
            })
            assert attempted.status_code == 201, (stage_id, question_id, attempted.text)
            assert attempted.json()["correct"] is (not intentionally_wrong), (
                stage_id, question_id, attempted.json(),
            )
        evaluated = client.post("/api/v1/stages/evaluate", json={
            "session_id": session_id, "stage_attempt_id": assembly["stage_attempt_id"],
        })
        assert evaluated.status_code == 200, (stage_id, evaluated.text)
        return evaluated.json()

    first = assemble()
    diagnosis = submit_and_evaluate(first, first_round=True)
    assert diagnosis["passed"] is False, (stage_id, diagnosis)
    route_url = (
        f"/api/v1/learning/sessions/{session_id}/remediation/{first['stage_attempt_id']}"
    )
    plan = client.get(route_url)
    assert plan.status_code == 200, (stage_id, plan.text)
    assert plan.json()["routes"], (stage_id, plan.json())
    for route in plan.json()["routes"]:
        assert route["steps"].strip() and route["completion_standard"].strip()
        lesson = client.get(
            "/api/v1/learning/knowledge-points/" + route["knowledge_point_source_id"],
            params={"course_id": state["course_id"], "stage_source_id": stage_id,
                    "path_type": "beginner"},
        )
        assert lesson.status_code == 200, (
            stage_id, route["knowledge_point_source_id"], lesson.text,
        )
    completed = client.post(route_url + "/complete", json={
        "client_event_id": f"journey:{stage_id}:remediation",
    })
    assert completed.status_code == 200, (stage_id, completed.text)
    retest = assemble()
    assert first["question_source_ids"][0] not in retest["question_source_ids"]
    assert 2 <= len(retest["question_source_ids"]) <= 6
    passed = submit_and_evaluate(retest, first_round=False)
    assert passed["passed"] is True, (stage_id, passed)


@pytest.mark.parametrize("question", [
    "操作系统为什么管理资源?",
    "请用简单的例子解释操作系统怎样管理资源。",
])
def test_original_course_accepts_normal_beginner_paraphrases(
    journey_client: TestClient, monkeypatch: pytest.MonkeyPatch, question: str,
) -> None:
    from uuid import uuid4

    client = journey_client
    state = client.app.state.beginner_full_path_review
    gateway = ScriptedGateway([_response(_candidate())])
    monkeypatch.setattr(client.app.state, "model_gateway", gateway)
    response = client.post("/api/v1/learning/knowledge-points/KP-01-029/qa", json={
        "course_id": state["course_id"], "content_version_id": state["content_version_id"],
        "stage_source_id": "STG-01-1", "path_type": "beginner", "question": question,
    }, headers={"Idempotency-Key": "qa:" + str(uuid4())})
    assert response.status_code == 200
    assert response.json()["result"] == "answered", response.json()
    assert len(gateway.requests) == 1
