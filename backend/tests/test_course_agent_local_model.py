"""Opt-in local-model HTTP smoke test; default test runs stay offline and light."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import FIXTURE_TOKEN
from fastapi.testclient import TestClient
from test_course_agent_service import ask, key
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.main import create_app
from os_agent_system.modules.qa.course_agent_hybrid import (
    ScopedHybridRetriever,
    UnavailableRetriever,
)


@pytest.mark.skipif(not os.getenv("RAG_REAL_MODEL_DIR"), reason="local model not requested")
def test_real_local_model_is_wired_to_http_and_preserves_replay(setup_agent, database) -> None:
    service, _actor, page, gateway = setup_agent
    settings = service.settings.model_copy(deep=True)
    settings.global_qa_retrieval_mode = "hybrid"
    settings.global_qa_retrieval_model_dir = Path(os.environ["RAG_REAL_MODEL_DIR"])
    settings.global_qa_retrieval_model_kind = "bge-small-zh-v1.5"
    settings.global_qa_retrieval_device = "mps"
    settings.global_qa_retrieval_min_similarity = 0.50
    app = create_app(settings=settings, database=database)
    assert isinstance(app.state.course_agent_retriever, ScopedHybridRetriever)
    assert app.state.course_agent_retriever.encoder._model is None
    app.state.model_gateway = gateway
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
        request_id = key()
        payload = ask(page).model_dump()
        first = client.post(
            "/api/v1/learning/global-qa/ask",
            json=payload,
            headers={"Idempotency-Key": request_id},
        )
        assert first.status_code == 200, first.text
        assert first.json()["citations"]
        assert app.state.course_agent_retriever.encoder._model is not None
        app.state.course_agent_retriever = UnavailableRetriever()
        replay = client.post(
            "/api/v1/learning/global-qa/ask",
            json=payload,
            headers={"Idempotency-Key": request_id},
        )
        assert replay.status_code == 200 and replay.json() == first.json()
        assert len(gateway.requests) == 2
