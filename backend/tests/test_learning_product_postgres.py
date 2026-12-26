"""Run the same authority contracts on PostgreSQL, plus real racing requests."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from conftest import (
    FIXTURE_CONSENT_DOCUMENT,
    FIXTURE_CONSENT_POLICY_SHA256,
    FIXTURE_PEPPER,
    FIXTURE_TOKEN,
)
from fastapi.testclient import TestClient
from pydantic import SecretStr
from scripts.learning_product.pg_fixture import owned_database
from sqlalchemy import func, select
from test_content_feedback_api import (  # noqa: F401
    test_correction_needs_active_matching_publication_and_actual_location_change,
    test_feedback_is_versioned_idempotent_and_teachers_cannot_fake_corrections,
    test_feedback_location_and_current_generation_are_authorized,
)
from test_lesson_checkpoints import (  # noqa: F401
    _payload,
    test_exam_path_resumes_its_formal_and_partial_or_edited_true_exam_answers,
    test_final_review_resume_and_remediation_keep_their_own_path,
    test_hints_and_less_than_24_hours_never_count_as_retention,
    test_many_retries_return_only_latest_response_and_preserve_aggregate_evidence,
    test_same_version_rebinding_does_not_inherit_checkpoint_evidence,
    test_server_checks_saves_replays_and_keeps_formal_tables_unchanged,
    test_stale_scope_foreign_block_and_revoked_access_are_rejected,
)
from test_lesson_practice_metrics import (  # noqa: F401
    test_metrics_are_course_scoped_and_exclude_qa_and_keep_generations_separate,
)

from os_agent_system.core.config import Settings
from os_agent_system.main import create_app
from os_agent_system.modules.learning.models import LearningEvent


@pytest.fixture
def database():
    import os
    if not os.environ.get("LEARNING_PRODUCT_PG_SOCKET"):
        pytest.skip("Run scripts/learning_product/run_pg_checks.py")
    yield from owned_database()


@pytest.fixture
def client(database, tmp_path):
    document = tmp_path / "synthetic-consent.md"
    document.write_text(FIXTURE_CONSENT_DOCUMENT)
    settings = Settings(environment="test", database_url=str(database.engine.url),
        cors_origins=["http://testserver"], model_provider="disabled",
        auth_token_pepper=SecretStr(FIXTURE_PEPPER), pilot_consent_document_file=document,
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1", "STG-01-2"],
        final_review_stage_source_ids=["STG-01-1", "STG-01-2"],
        final_review_anchor_stage_source_ids=["STG-01-1", "STG-01-2"])
    with TestClient(create_app(settings=settings, database=database)) as instance:
        instance.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
        yield instance


def test_concurrent_checkpoint_replay_and_independent_evidence(client, database, seeded_ids):
    context = _payload(database, seeded_ids)
    body = {**context, "client_event_id": f"checkpoint:{uuid4()}",
            "block_source_id": "CP-2", "selected": "A"}
    barrier = Barrier(2)

    def submit(payload):
        barrier.wait(timeout=5)
        return client.post("/api/v1/learning/checkpoint-attempts", json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit, body) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert [result.status_code for result in results] == [200, 200]
    assert results[0].json() == results[1].json()
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(LearningEvent)) == 1
    # Two distinct first submissions to another block must not both count independent.
    barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit, {**body, "block_source_id": "CP-1",
            "client_event_id": f"checkpoint:{uuid4()}"}) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert [result.status_code for result in results] == [200, 200]
    assert sum(result.json()["independent"] for result in results) == 1
