from __future__ import annotations

import json

from fastapi.testclient import TestClient
from qa_browser_app import (
    QA1_BROWSER_TEACHER_TOKEN,
    BrowserScriptedGateway,
    create_browser_app,
)

from os_agent_system.modules.ai.gateway import ModelRequest


def test_browser_gateway_returns_a_strict_offline_rubric_grade() -> None:
    gateway = BrowserScriptedGateway()

    response = gateway.generate(
        ModelRequest(
            purpose="short_answer_grading",
            prompt_version="rubric-grade-v1",
            input_text='{"student_response":"错误答案"}',
        )
    )

    assert json.loads(response.text) == {
        "score": 0.0,
        "review_required": False,
        "feedback_codes": ["incorrect"],
    }
    assert response.provider == "scripted-browser-fixture"


def test_browser_fixture_seeds_a_course_scoped_test_teacher(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "browser-fixture.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))

    with TestClient(create_browser_app()) as client:
        response = client.get(
            "/api/v1/teacher/courses",
            headers={
                "Authorization": f"Bearer {QA1_BROWSER_TEACHER_TOKEN}"
            },
        )

    assert response.status_code == 200
    assert len(response.json()) == 1
