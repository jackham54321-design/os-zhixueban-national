"""Owner-published, teacher-pending courses must be usable, not preview-only."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_beginner_full_stage_journeys import (
    STAGES,
)
from test_beginner_full_stage_journeys import (
    test_every_stage_can_fail_remediate_and_pass_retest as run_stage_journey,
)
from test_qa_api import ScriptedGateway, _candidate, _response

from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.content.publisher import _content_release_blockers

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.beginner_full_path.local_review_app import (  # noqa: E402
    REVIEW_EMAIL,
    REVIEW_PASSWORD,
    create_local_review_app,
)


@pytest.fixture(scope="module")
def pending_client(tmp_path_factory):
    app = create_local_review_app(
        tmp_path_factory.mktemp("pending-public") / "review.db", teacher_review_pending=True
    )
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login", json={"email": REVIEW_EMAIL, "password": REVIEW_PASSWORD}
        )
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client
    app.state.database.engine.dispose()


@pytest.mark.parametrize("stage", STAGES)
def test_all_pending_teacher_stages_are_usable(pending_client, stage):
    run_stage_journey(pending_client, stage)


def test_pending_status_is_truthful_and_qa_works(pending_client):
    client = pending_client
    state = client.app.state.beginner_full_path_review
    overview = client.get("/api/v1/learning/overview")
    course = next(x for x in overview.json() if x["course_id"] == state["course_id"])
    assert course["learning_access_mode"] == "public"
    assert course["teacher_review_status"] == "pending"
    assert course["exam_408_teacher_review_status"] == "pending"
    assert set(course["available_paths"]) == {"beginner", "final_review", "exam_408"}
    assert len(course["stages"]) == 21
    for path_type in ("beginner", "final_review"):
        navigation = client.get("/api/v1/learning/knowledge-points/KP-01-029", params={
            "course_id": state["course_id"], "stage_source_id": "STG-01-1",
            "path_type": path_type,
        })
        if path_type == "final_review":
            # Teacher-pending status never overrides the Internet-pool quarantine.
            assert navigation.status_code == 409
            assert navigation.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
            continue
        assert navigation.status_code == 200, navigation.text
        assert navigation.json()["teacher_review_status"] == "pending"
        assert navigation.json()["access_mode"] == "public"
    with client.app.state.database.session_factory() as db:
        versions = db.scalars(
            select(ContentVersion).where(
                ContentVersion.id.in_(
                    [
                        state["content_version_id"],
                        state["exam_408_content_version_id"],
                    ]
                )
            )
        ).all()
        assert len(versions) == 2 and all(not v.teacher_approved for v in versions)
        for version in versions:
            assert _content_release_blockers(db, version) == []
    gateway = ScriptedGateway([_response(_candidate())])
    old = client.app.state.model_gateway
    client.app.state.model_gateway = gateway
    try:
        result = client.post(
            "/api/v1/learning/knowledge-points/KP-01-029/qa",
            json={
                "course_id": state["course_id"],
                "content_version_id": state["content_version_id"],
                "path_type": "beginner",
                "stage_source_id": "STG-01-1",
                "question": "操作系统为什么管理资源?",
            },
            headers={"Idempotency-Key": "qa:00000000-0000-4000-8000-000000000801"},
        )
        assert result.status_code == 200, result.text
        assert result.json()["result"] in {"answered", "partial"}
    finally:
        client.app.state.model_gateway = old
