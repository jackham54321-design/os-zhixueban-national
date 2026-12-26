import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_school_final_local_api import school_course as school_course
from test_school_final_progress import command

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank


def test_release_binding_is_explicit_and_local_preview_cannot_become_production():
    with pytest.raises(ValueError, match="explicit course and bank digest"):
        Settings(_env_file=None, school_final_bank_enabled=True)
    with pytest.raises(ValueError, match="canonical UUID"):
        Settings(_env_file=None, school_final_course_id="another-course")
    settings = Settings(
        _env_file=None,
        environment="production",
        school_final_bank_enabled=True,
        school_final_course_id="8983cfa6-07d5-438c-8eba-b3f2b91a4398",
        school_final_bank_sha256=BANK_SHA256,
    )
    assert settings.environment == "production" and not settings.school_final_local_bank_enabled


def test_bound_bank_saves_without_changing_audited_bytes_and_disabled_rollback_keeps_it(
    client: TestClient,
    school_course: str,
):
    original = load_school_final_bank().model_dump()
    settings = client.app.state.settings
    released = settings.model_copy(
        update={
            "school_final_local_bank_enabled": False,
            "school_final_bank_enabled": True,
            "school_final_course_id": school_course,
            "school_final_bank_sha256": BANK_SHA256,
        }
    )
    client.app.state.settings = released
    payload = command(client, school_course)
    path = "/api/v1/learning/school-final-bank/progress"
    saved = client.put(path, json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["formal_grading"] is False
    assert (
        client.get("/api/v1/learning/final-review", params={"course_id": school_course}).json()[
            "detail"
        ]["code"]
        == "school_final_legacy_pool_isolated"
    )
    client.app.state.settings = released.model_copy(update={"school_final_bank_enabled": False})
    assert client.get(path, params={"course_id": school_course}).status_code == 404
    assert (
        client.get("/api/v1/learning/final-review", params={"course_id": school_course}).status_code
        == 409
    )
    client.app.state.settings = released
    assert client.get(path, params={"course_id": school_course}).json() == saved.json()
    assert load_school_final_bank().model_dump() == original


def test_foreign_release_binding_and_digest_fail_closed(client: TestClient, school_course: str):
    settings = client.app.state.settings
    client.app.state.settings = settings.model_copy(
        update={
            "school_final_local_bank_enabled": False,
            "school_final_bank_enabled": True,
            "school_final_course_id": school_course,
            "school_final_bank_sha256": "0" * 64,
        }
    )
    catalog = "/api/v1/learning/school-final-bank"
    assert client.get(catalog, params={"course_id": school_course}).status_code == 503
    client.app.state.settings = client.app.state.settings.model_copy(
        update={
            "school_final_bank_sha256": BANK_SHA256,
            "school_final_course_id": "11111111-1111-4111-8111-111111111111",
        }
    )
    assert client.get(catalog, params={"course_id": school_course}).status_code == 404


@pytest.mark.parametrize("enabled", [True, False])
def test_explicit_course_blocks_legacy_writes_even_without_network_source_names(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    school_course: str,
    enabled: bool,
):
    # Create a historical final session before binding; its rows remain readable.
    payload = {
        **seeded_ids,
        "course_id": school_course,
        "stage_source_id": "FINAL-REVIEW-CHAPTER-1",
    }
    historical = client.post("/api/v1/learning/sessions", json=payload)
    assert historical.status_code == 201, historical.text
    session_id = historical.json()["id"]
    client.app.state.settings = client.app.state.settings.model_copy(
        update={
            "school_final_local_bank_enabled": False,
            "school_final_bank_enabled": enabled,
            "school_final_course_id": school_course,
            "school_final_bank_sha256": BANK_SHA256,
        }
    )
    for stage in ("FINAL-REVIEW", "FINAL-REVIEW-CHAPTER-1"):
        denied = client.post(
            "/api/v1/learning/sessions", json={**payload, "stage_source_id": stage}
        )
        assert denied.status_code == 409
        assert denied.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    denied = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_id,
            "stage_source_id": "FINAL-REVIEW-CHAPTER-1",
            "chapter_order": 1,
            "question_count": 20,
        },
    )
    assert denied.status_code == 409
    assert denied.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    # Unpinned beginner sessions cannot request the old pool either.
    beginner = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "course_id": school_course,
        },
    )
    assert beginner.status_code == 201
    denied = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": beginner.json()["id"],
            "stage_source_id": "FINAL-REVIEW-CHAPTER-1",
            "chapter_order": 1,
            "question_count": 20,
        },
    )
    assert denied.status_code == 409
    assert denied.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    with database.session_factory() as db:
        assert db.get(LearningSession, session_id) is not None
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0
