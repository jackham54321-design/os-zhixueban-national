"""Synthetic regressions for old QA endpoints during formal assessment."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_learning_record_course_qa_api import _seed_course_explanations
from test_qa_api import ScriptedGateway, _candidate, _post, _response

from os_agent_system.core.database import Database
from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import ContentVersion, Course, CoursePathContentBinding, Enrollment, User
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError
from os_agent_system.modules.qa.service import QaService, QaServiceError
from os_agent_system.modules.qa.legacy_forget_import import import_and_seal_legacy_forgets


class GuardedSyntheticGateway(ScriptedGateway):
    def generate(self, request: ModelRequest) -> ModelResponse:
        if request.before_dispatch is not None:
            request.before_dispatch()
        return super().generate(request)


@pytest.fixture(autouse=True)
def _synthetic_journal(client: TestClient, tmp_path: Path) -> None:
    settings = client.app.state.settings
    path = tmp_path.resolve() / "synthetic-legacy-forget.jsonl"
    checkpoint_dir = tmp_path.resolve() / "independent-checkpoint"
    checkpoint_dir.mkdir(mode=0o700)
    checkpoint = checkpoint_dir / "head.json"
    MemoryJournal(path, settings.resolved_auth_token_pepper, checkpoint).initialize(ready=True)
    settings.global_qa_memory_journal_file = path
    settings.global_qa_memory_checkpoint_file = checkpoint


def _active_assessment(
    database: Database, seeded_ids: dict[str, str], *, retired: bool = False,
) -> str:
    with database.session_factory.begin() as session:
        owner = session.scalar(select(Enrollment.user_id))
        binding = session.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"],
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
        ))
        assert owner is not None and binding is not None
        if retired:
            binding = CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                path_type="course_current",
                status="retired",
            )
            session.add(binding)
            session.flush()
        learning = LearningSession(
            user_id=owner,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding.id,
        )
        session.add(learning)
        session.flush()
        attempt = StageAttempt(
            session_id=learning.id,
            user_id=owner,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding.id,
            path_type="final_review",
            stage_source_id="SYNTHETIC-LEGACY-GUARD",
            blueprint_source_id="SYNTHETIC",
            attempt_number=1,
            random_seed=1,
            question_source_ids=[],
        )
        session.add(attempt)
        session.flush()
        return attempt.id


def test_legacy_memory_is_not_read_during_assessment_but_can_be_forgotten(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    marker = "SYNTHETIC-OLD-ANSWER-VERIFY"
    client.app.state.model_gateway = GuardedSyntheticGateway([_response(_candidate(answer=marker))])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory() as session:
        row = session.scalar(select(AiInteraction).where(
            AiInteraction.purpose == "knowledge_point_qa"
        ))
        assert row is not None
        interaction_id = row.id
    _active_assessment(database, seeded_ids)
    params = {
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
        "path_type": "beginner",
    }
    listed = client.get("/api/v1/learning/qa/memory", params={**params, "keyword": marker})
    detail = client.get(f"/api/v1/learning/qa/memory/{interaction_id}", params=params)
    forgotten = client.delete(f"/api/v1/learning/qa/memory/{interaction_id}", params=params)
    assert listed.status_code == 409
    assert listed.json()["detail"]["code"] == "qa_assessment_in_progress"
    assert marker not in listed.text
    assert marker not in detail.text
    assert forgotten.status_code == 204


def test_legacy_forget_status_confirms_only_owned_exact_tombstone(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    client.app.state.model_gateway = GuardedSyntheticGateway([_response()])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        assert row is not None
        interaction_id = row.id
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
              "path_type": "beginner"}
    url = f"/api/v1/learning/qa/memory/{interaction_id}/forget-status"
    assert client.get(url, params=params).json() == {"confirmed": False}
    assert client.get(url, params={**params, "course_id": "wrong-course"}).status_code in (403, 404, 409)
    assert client.delete(f"/api/v1/learning/qa/memory/{interaction_id}", params=params).status_code == 204
    assert client.get(url, params=params).json() == {"confirmed": True}
    assert client.delete(f"/api/v1/learning/qa/memory/{interaction_id}", params=params).status_code == 204


def test_legacy_forget_recovery_survives_a_course_version_change(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    client.app.state.model_gateway = GuardedSyntheticGateway([_response()])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory.begin() as session:
        interaction = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        old = session.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == seeded_ids["course_id"],
            CoursePathContentBinding.path_type == "course_current", CoursePathContentBinding.status == "active"
        ))
        assert interaction is not None and old is not None
        interaction_id = interaction.id
        version = ContentVersion(label="synthetic-v2", workbook_sha256="c" * 64, assets_sha256="d" * 64,
                                 source_workbook="fixture", source_assets="fixture", status="published",
                                 validation_status="ready", validation_report={}, teacher_approved=True)
        session.add(version)
        old.status = "retired"
        session.flush()
        session.add(CoursePathContentBinding(course_id=seeded_ids["course_id"], path_type="course_current",
                                             content_version_id=version.id, status="active"))
        session.get(Course, seeded_ids["course_id"]).current_content_version_id = version.id
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
              "path_type": "beginner"}
    base = f"/api/v1/learning/qa/memory/{interaction_id}"
    assert client.get(base + "/forget-status", params=params).json() == {"confirmed": False}
    assert client.delete(base, params=params).status_code == 409
    assert client.post(base + "/forget-recovery", params=params).status_code == 204
    assert client.get(base + "/forget-status", params=params).json() == {"confirmed": True}
    assert client.post(base + "/forget-recovery", params={**params, "course_id": "wrong-course"}).status_code in (403, 404, 409)


def test_legacy_owner_can_recover_forget_after_course_archival(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    client.app.state.model_gateway = GuardedSyntheticGateway([_response()])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory.begin() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        assert row is not None
        interaction_id = row.id
        session.get(Course, seeded_ids["course_id"]).status = "archived"
        enrollment = session.scalar(select(Enrollment).where(Enrollment.course_id == seeded_ids["course_id"]))
        assert enrollment is not None
        enrollment.status = "inactive"
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
              "path_type": "beginner"}
    base = f"/api/v1/learning/qa/memory/{interaction_id}"
    assert client.get(base + "/forget-status", params=params).json() == {"confirmed": False}
    assert client.post(base + "/forget-recovery", params=params).status_code == 204
    assert client.get(base + "/forget-status", params=params).json() == {"confirmed": True}


def test_legacy_historical_recovery_rejects_another_user_and_revoked_token(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    client.app.state.model_gateway = GuardedSyntheticGateway([_response()])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory.begin() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        assert row is not None
        owner_id, interaction_id = row.user_id, row.id
        owner_token = session.scalar(select(AccessToken).where(AccessToken.user_id == owner_id))
        assert owner_token is not None
        owner_token_id = owner_token.id
        other = User(display_name="另一名合成学生")
        session.add(other)
        session.flush()
        token = AccessToken(user_id=other.id, label="synthetic", token_digest="e" * 64,
                            status="active", expires_at=utc_now() + timedelta(hours=1))
        session.add(token)
        session.flush()
        other_id, other_token_id = other.id, token.id
    service = QaService(session_factory=database.session_factory,
                        gateway=client.app.state.model_gateway, settings=client.app.state.settings)
    args = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
            "path_type": "beginner", "interaction_id": interaction_id}
    with pytest.raises(QaServiceError, match="qa_memory_not_found"):
        service.privacy_forget_status(user_id=other_id, access_token_id=other_token_id, **args)
    with pytest.raises(QaServiceError, match="qa_memory_not_found"):
        service.forget_memory(user_id=other_id, access_token_id=other_token_id,
                              allow_historical_version=True, **args)
    assert not service.privacy_forget_status(user_id=owner_id, access_token_id=owner_token_id, **args)
    saved_checkpoint = client.app.state.settings.global_qa_memory_checkpoint_file
    client.app.state.settings.global_qa_memory_checkpoint_file = None
    for identifier in (interaction_id, "00000000-0000-4000-8000-000000000000"):
        with pytest.raises(QaServiceError, match="qa_service_unavailable"):
            service.privacy_forget_status(user_id=other_id, access_token_id=other_token_id,
                                          **{**args, "interaction_id": identifier})
    client.app.state.settings.global_qa_memory_checkpoint_file = saved_checkpoint
    with database.session_factory.begin() as session:
        session.get(AccessToken, owner_token_id).revoked_at = utc_now()
    with pytest.raises(QaServiceError):
        service.privacy_forget_status(user_id=owner_id, access_token_id=owner_token_id, **args)
    with pytest.raises(QaServiceError):
        service.forget_memory(user_id=owner_id, access_token_id=owner_token_id,
                              allow_historical_version=True, **args)


@pytest.mark.parametrize("lost", ["row", "course_link"])
def test_legacy_tombstone_confirms_after_restored_row_is_missing(
    client: TestClient, database: Database, seeded_ids: dict[str, str], lost: str,
) -> None:
    client.app.state.model_gateway = GuardedSyntheticGateway([_response()])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        interaction_id = row.id
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
              "path_type": "beginner"}
    base = f"/api/v1/learning/qa/memory/{interaction_id}"
    assert client.delete(base, params=params).status_code == 204
    with database.session_factory.begin() as session:
        row = session.get(AiInteraction, interaction_id)
        if lost == "row":
            session.delete(row)
        else:
            row.course_id = None
    assert client.get(base + "/forget-status", params=params).json() == {"confirmed": True}


def test_legacy_missing_row_does_not_accept_a_global_memory_source_tombstone(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory() as session:
        owner = session.scalar(select(Enrollment.user_id))
    journal = MemoryJournal(client.app.state.settings.global_qa_memory_journal_file,
                            client.app.state.settings.resolved_auth_token_pepper,
                            client.app.state.settings.global_qa_memory_checkpoint_file)
    journal.forget(owner, records=("synthetic-global-record",), sources=("synthetic-global-source",))
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"],
              "path_type": "beginner"}
    result = client.get("/api/v1/learning/qa/memory/synthetic-global-source/forget-status", params=params)
    assert result.status_code == 404


def test_legacy_question_does_not_send_to_model_during_assessment(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    gateway = GuardedSyntheticGateway([_response()])
    client.app.state.model_gateway = gateway
    _active_assessment(database, seeded_ids)
    result = _post(client, seeded_ids)
    assert result.status_code == 409
    assert result.json()["detail"]["code"] == "qa_assessment_in_progress"
    assert not gateway.requests


def test_missing_journal_blocks_legacy_send_but_not_non_allowlisted_withdrawal(
    client: TestClient, seeded_ids: dict[str, str],
) -> None:
    settings = client.app.state.settings
    settings.global_qa_enabled = False
    settings.global_qa_allowed_user_ids = []
    settings.global_qa_memory_journal_file = None
    gateway = GuardedSyntheticGateway([_response()])
    client.app.state.model_gateway = gateway
    result = _post(client, seeded_ids)
    assert result.status_code == 503
    assert not gateway.requests
    withdrawal = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    assert withdrawal.status_code == 201


def test_qa_memory_readiness_is_separate_from_general_health(client: TestClient) -> None:
    settings = client.app.state.settings
    assert client.get("/health/qa-memory-ready").status_code == 200
    settings.global_qa_memory_checkpoint_file = None
    assert client.get("/health/qa-memory-ready").status_code == 503
    # A missing QA checkpoint must not hide general learning health.
    assert client.get("/health/ready").status_code == 200


def test_legacy_memory_hides_internal_privacy_epoch_from_api(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    gateway = GuardedSyntheticGateway([_response()])
    client.app.state.model_gateway = gateway
    posted = _post(client, seeded_ids)
    assert posted.status_code == 200
    params = {"course_id": seeded_ids["course_id"],
              "content_version_id": seeded_ids["content_version_id"]}
    listed = client.get("/api/v1/learning/qa/memory", params=params)
    assert listed.status_code == 200
    identifier = listed.json()["items"][0]["interaction_id"]
    read = client.get(f"/api/v1/learning/qa/memory/{identifier}", params=params)
    assert read.status_code == 200
    assert read.json() == posted.json()
    assert "_legacy_qa_forget_epoch" not in read.json()
    with database.session_factory() as session:
        row = session.get(AiInteraction, identifier)
        assert row is not None and row.structured_output is not None
        stored = dict(row.structured_output)
        assert len(stored.pop("_legacy_qa_forget_epoch")) == 64
        assert stored == posted.json()
    assert len(gateway.requests) == 1


def test_retired_binding_assessment_does_not_block_current_learning(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    gateway = GuardedSyntheticGateway([_response()])
    client.app.state.model_gateway = gateway
    _active_assessment(database, seeded_ids, retired=True)
    result = _post(client, seeded_ids)
    assert result.status_code == 200
    assert len(gateway.requests) == 1


def test_isolated_old_final_assessment_does_not_block_beginner_learning(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    gateway = GuardedSyntheticGateway([_response()])
    client.app.state.model_gateway = gateway
    client.app.state.settings.school_final_course_id = seeded_ids["course_id"]
    _active_assessment(database, seeded_ids)
    result = _post(client, seeded_ids)
    assert result.status_code == 200
    assert len(gateway.requests) == 1


@pytest.mark.parametrize("change", ["forgotten", "revoked"])
def test_legacy_question_rechecks_after_registration_before_send(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    gateway = GuardedSyntheticGateway([_response(), _response()])
    client.app.state.model_gateway = gateway
    first_id = "qa:00000000-0000-4000-8000-000000000951"
    second_id = "qa:00000000-0000-4000-8000-000000000952"
    assert _post(client, seeded_ids, request_id=first_id).status_code == 200
    original = QaService._register_or_replay

    def register_then_change(service: QaService, **kwargs: object) -> object:
        result = original(service, **kwargs)
        if kwargs["command"].client_request_id == second_id:
            with database.session_factory.begin() as session:
                if change == "forgotten":
                    source = session.scalar(select(AiInteraction).where(
                        AiInteraction.client_request_id == first_id
                    ))
                    assert source is not None
                    source.processing_status = "forgotten"
                else:
                    token = session.scalar(select(AccessToken))
                    assert token is not None
                    token.revoked_at = utc_now()
        return result

    monkeypatch.setattr(QaService, "_register_or_replay", register_then_change)
    result = _post(
        client, seeded_ids, request_id=second_id,
        previous_turns=[
            {"client_request_id": first_id, "question": "为什么操作系统需要进程控制块?"}
        ],
    )
    assert result.status_code >= 400
    assert len(gateway.requests) == 1


def test_forgotten_source_cannot_be_recovered_through_old_derived_answer(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    marker = "SYNTHETIC-DERIVED-ANSWER-VERIFY"
    gateway = GuardedSyntheticGateway([
        _response(), _response(_candidate(answer=marker)), _response()
    ])
    client.app.state.model_gateway = gateway
    first_id = "qa:00000000-0000-4000-8000-000000000961"
    second_id = "qa:00000000-0000-4000-8000-000000000962"
    assert _post(client, seeded_ids, request_id=first_id).status_code == 200
    assert _post(
        client, seeded_ids, request_id=second_id,
        previous_turns=[
            {"client_request_id": first_id, "question": "为什么操作系统需要进程控制块?"}
        ],
    ).status_code == 200
    with database.session_factory() as session:
        source = session.scalar(select(AiInteraction).where(
            AiInteraction.client_request_id == first_id
        ))
        derived = session.scalar(select(AiInteraction).where(
            AiInteraction.client_request_id == second_id
        ))
        assert source is not None and derived is not None
        source_id, derived_id = source.id, derived.id
    params = {
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
    }
    before = client.get("/api/v1/learning/qa/memory", params=params)
    assert before.status_code == 200
    assert before.json()["privacy_filtered"] is False
    revision_before = before.json()["privacy_revision"]
    assert len(revision_before) == 64
    forgotten = client.delete(f"/api/v1/learning/qa/memory/{source_id}", params=params)
    assert forgotten.status_code == 204
    listed = client.get("/api/v1/learning/qa/memory", params={**params, "keyword": marker})
    detail = client.get(f"/api/v1/learning/qa/memory/{derived_id}", params=params)
    assert listed.json()["privacy_filtered"] is True
    assert listed.json()["privacy_revision"] != revision_before
    # The boolean describes the whole authorized scope, not whether the
    # search term matches hidden content or the requested result page.
    for filters in ({}, {"keyword": "NO-SUCH-SYNTHETIC-TEXT"}, {"offset": 50}):
        result = client.get("/api/v1/learning/qa/memory", params={**params, **filters})
        assert result.status_code == 200
        assert result.json()["privacy_filtered"] is True
        assert result.json()["privacy_revision"] == listed.json()["privacy_revision"]
        assert marker not in result.text
    assert marker not in listed.text
    assert marker not in detail.text
    replay = _post(
        client, seeded_ids, request_id=second_id,
        previous_turns=[
            {"client_request_id": first_id, "question": "为什么操作系统需要进程控制块?"}
        ],
    )
    assert marker not in replay.text
    assert replay.status_code >= 400

    # Simulate restoring an older DB snapshot: the independent journal must
    # continue suppressing a source whose DB row appears completed again.
    with database.session_factory.begin() as session:
        restored = session.get(AiInteraction, source_id)
        assert restored is not None
        restored.processing_status = "completed"
    assert client.get(f"/api/v1/learning/qa/memory/{source_id}", params=params).status_code >= 400
    assert marker not in client.get(
        f"/api/v1/learning/qa/memory/{derived_id}", params=params
    ).text

    fresh_id = "qa:00000000-0000-4000-8000-000000000963"
    assert _post(client, seeded_ids, request_id=fresh_id).status_code == 200
    fresh_list = client.get("/api/v1/learning/qa/memory", params=params)
    assert fresh_list.status_code == 200
    assert fresh_list.json()["privacy_filtered"] is True
    assert [item["client_request_id"] for item in fresh_list.json()["items"]] == [fresh_id]


def test_forgotten_request_cannot_be_retried_after_db_rollback(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path: Path,
) -> None:
    gateway = GuardedSyntheticGateway([_response(), _response()])
    client.app.state.model_gateway = gateway
    request_id = "qa:00000000-0000-4000-8000-000000000981"
    assert _post(client, seeded_ids, request_id=request_id).status_code == 200
    with database.session_factory() as session:
        row = session.scalar(select(AiInteraction).where(
            AiInteraction.client_request_id == request_id
        ))
        assert row is not None
        identifier = row.id
    params = {"course_id": seeded_ids["course_id"],
              "content_version_id": seeded_ids["content_version_id"]}
    url = f"/api/v1/learning/qa/memory/{identifier}"
    assert client.delete(url, params=params).status_code == 204
    journal = tmp_path.resolve() / "synthetic-legacy-forget.jsonl"
    first_bytes = journal.read_bytes()
    assert client.delete(url, params=params).status_code == 204
    assert journal.read_bytes() == first_bytes
    with database.session_factory.begin() as session:
        restored = session.get(AiInteraction, identifier)
        assert restored is not None
        restored.processing_status = "retryable_failed"
    assert _post(client, seeded_ids, request_id=request_id).status_code >= 400
    assert len(gateway.requests) == 1


def test_student_can_forget_owned_legacy_answer_after_same_version_rebinding(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    marker = "SYNTHETIC_OLD_BINDING_TO_FORGET"
    client.app.state.model_gateway = GuardedSyntheticGateway([_response(_candidate(answer=marker))])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory.begin() as session:
        row = session.scalar(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa"))
        old = session.get(CoursePathContentBinding, row.course_path_binding_id)
        assert old is not None
        identifier = row.id
        old.status = "retired"
        session.flush()
        session.add(CoursePathContentBinding(course_id=old.course_id, path_type=old.path_type,
                                             content_version_id=old.content_version_id, status="active"))
    params = {"course_id": seeded_ids["course_id"],
              "content_version_id": seeded_ids["content_version_id"]}
    assert marker in client.get("/api/v1/learning/qa/memory", params=params).text
    assert client.delete(f"/api/v1/learning/qa/memory/{identifier}", params=params).status_code == 204
    assert marker not in client.get("/api/v1/learning/qa/memory", params=params).text


def test_import_of_old_forgets_is_resumable_and_never_opens_partially(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = "SYNTHETIC_BEFORE_SWITCH_FORGET"
    client.app.state.model_gateway = GuardedSyntheticGateway([
        _response(_candidate(answer=marker)), _response(_candidate(answer=marker))
    ])
    for number in (1, 2):
        assert _post(client, seeded_ids, request_id=f"qa:00000000-0000-4000-8000-{number:012}").status_code == 200
    with database.session_factory.begin() as session:
        rows = list(session.scalars(select(AiInteraction).where(AiInteraction.purpose == "knowledge_point_qa")))
        identifiers = [row.id for row in rows]
        for row in rows:
            row.processing_status = "forgotten"  # Simulates the pre-upgrade version.
    journal_dir = tmp_path / "migration-log"
    anchor_dir = tmp_path / "migration-anchor"
    journal_dir.mkdir()
    anchor_dir.mkdir(mode=0o700)
    settings = client.app.state.settings
    journal = MemoryJournal(journal_dir / "forget.jsonl", settings.resolved_auth_token_pepper,
                            anchor_dir / "head.json", maintenance=True)
    journal.initialize()
    settings.global_qa_memory_journal_file = journal.path
    settings.global_qa_memory_checkpoint_file = journal.checkpoint_path
    params = {"course_id": seeded_ids["course_id"], "content_version_id": seeded_ids["content_version_id"]}
    assert client.get("/api/v1/learning/qa/memory", params=params).status_code == 503
    with database.session_factory() as session, pytest.raises(MemoryJournalError, match="database_unsupported"):
        import_and_seal_legacy_forgets(session, journal)
    assert journal.import_phase() == "importing"
    original = journal.forget
    calls = 0
    def interrupt(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic interruption")
        return original(*args, **kwargs)
    monkeypatch.setattr(journal, "forget", interrupt)
    with database.session_factory() as session, pytest.raises(RuntimeError, match="interruption"):
        import_and_seal_legacy_forgets(session, journal, batch_size=1, allow_synthetic_sqlite=True)
    assert client.get("/api/v1/learning/qa/memory", params=params).status_code == 503
    monkeypatch.setattr(journal, "forget", original)
    with database.session_factory() as session:
        counts = import_and_seal_legacy_forgets(session, journal, batch_size=1, allow_synthetic_sqlite=True)
    assert counts == {"owners": 1, "forgotten_records": 2, "appended_records": 1}
    # A pre-forget DB restore cannot revive those old answers.
    with database.session_factory.begin() as session:
        for identifier in identifiers:
            session.get(AiInteraction, identifier).processing_status = "completed"
    listed = client.get("/api/v1/learning/qa/memory", params=params)
    assert listed.status_code == 200 and marker not in listed.text
    for identifier in identifiers:
        assert client.get(f"/api/v1/learning/qa/memory/{identifier}", params=params).status_code >= 400


def test_unknown_journal_source_hides_existing_legacy_answers(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    marker = "SYNTHETIC-UNKNOWN-SOURCE-VERIFY"
    gateway = GuardedSyntheticGateway([_response(_candidate(answer=marker))])
    client.app.state.model_gateway = gateway
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory() as session:
        answer = session.scalar(select(AiInteraction).where(
            AiInteraction.purpose == "knowledge_point_qa"
        ))
        assert answer is not None and answer.user_id is not None
        user_id, identifier = answer.user_id, answer.id
    settings = client.app.state.settings
    journal = MemoryJournal(
        settings.global_qa_memory_journal_file, settings.resolved_auth_token_pepper,
        settings.global_qa_memory_checkpoint_file,
    )
    journal.forget(user_id, sources=("missing-synthetic-source",))
    params = {"course_id": seeded_ids["course_id"],
              "content_version_id": seeded_ids["content_version_id"]}
    assert marker not in client.get(
        "/api/v1/learning/qa/memory", params={**params, "keyword": marker}
    ).text
    assert marker not in client.get(f"/api/v1/learning/qa/memory/{identifier}", params=params).text


def test_large_journal_is_checked_in_bounded_batches(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    marker = "SYNTHETIC-LARGE-JOURNAL-VERIFY"
    client.app.state.model_gateway = GuardedSyntheticGateway([
        _response(_candidate(answer=marker))
    ])
    assert _post(client, seeded_ids).status_code == 200
    with database.session_factory() as session:
        answer = session.scalar(select(AiInteraction).where(
            AiInteraction.purpose == "knowledge_point_qa"
        ))
        assert answer is not None and answer.user_id is not None
        user_id = answer.user_id
    settings = client.app.state.settings
    journal = MemoryJournal(
        settings.global_qa_memory_journal_file, settings.resolved_auth_token_pepper,
        settings.global_qa_memory_checkpoint_file,
    )
    for start in range(0, 1001, 500):
        journal.forget(user_id, sources=tuple(
            f"missing-{number:04d}" for number in range(start, min(start + 500, 1001))
        ))
    result = client.get("/api/v1/learning/qa/memory", params={
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
    })
    assert result.status_code == 200
    assert result.json()["privacy_filtered"] is True
    assert marker not in result.text


@pytest.mark.parametrize("route", ["record/qa", "record/course-qa"])
def test_record_qa_does_not_publish_when_checkpoint_fails_in_flight(
    client: TestClient, database: Database, seeded_ids: dict[str, str], route: str,
) -> None:
    _seed_course_explanations(database, seeded_ids)
    marker = "进程状态描述进程当前处于什么运行情形。"
    gateway = GuardedSyntheticGateway([_response(_candidate(answer=marker))])
    gateway.on_generate = lambda: setattr(client.app.state.settings, "global_qa_memory_checkpoint_file", None)
    client.app.state.model_gateway = gateway
    prefix = "record-qa:" if route == "record/qa" else "record-course-qa:"
    question = "下一步该做什么?" if route == "record/qa" else "什么是进程状态?"
    result = client.post("/api/v1/learning/" + route,
        headers={"Idempotency-Key": prefix + "00000000-0000-4000-8000-000000000982"},
        json={"course_id": seeded_ids["course_id"], "question": question})
    assert result.status_code == 503 and marker not in result.text
    assert len(gateway.requests) == 1


@pytest.mark.parametrize("route", ["record/qa", "record/course-qa"])
def test_record_qa_replay_is_closed_if_forgetting_checkpoint_is_unavailable(
    client: TestClient, database: Database, seeded_ids: dict[str, str], route: str,
) -> None:
    _seed_course_explanations(database, seeded_ids)
    marker = "进程状态描述进程当前处于什么运行情形。"
    gateway = GuardedSyntheticGateway([_response(_candidate(answer=marker))])
    client.app.state.model_gateway = gateway
    prefix = "record-qa:" if route == "record/qa" else "record-course-qa:"
    question = "下一步该做什么?" if route == "record/qa" else "什么是进程状态?"
    def ask():
        return client.post("/api/v1/learning/" + route,
            headers={"Idempotency-Key": prefix + "00000000-0000-4000-8000-000000000981"},
            json={"course_id": seeded_ids["course_id"], "question": question})
    first = ask()
    assert first.status_code == 200 and marker in first.text
    client.app.state.settings.global_qa_memory_checkpoint_file = None
    replay = ask()
    assert replay.status_code == 503 and marker not in replay.text
    assert len(gateway.requests) == 1


@pytest.mark.parametrize("route", ["record/qa", "record/course-qa"])
def test_legacy_record_qa_is_blocked_during_assessment(
    client: TestClient, database: Database, seeded_ids: dict[str, str], route: str,
) -> None:
    _seed_course_explanations(database, seeded_ids)
    gateway = GuardedSyntheticGateway([
        _response(_candidate(answer="进程状态描述进程当前处于什么运行情形。")),
        _response(_candidate(answer="进程状态描述进程当前处于什么运行情形。")),
    ])
    client.app.state.model_gateway = gateway
    prefix = "record-qa:" if route == "record/qa" else "record-course-qa:"
    question = "下一步该做什么?" if route == "record/qa" else "什么是进程状态?"

    def ask(suffix: str):
        return client.post(
            "/api/v1/learning/" + route,
            headers={"Idempotency-Key": prefix + suffix},
            json={"course_id": seeded_ids["course_id"], "question": question},
        )

    first = ask("00000000-0000-4000-8000-000000000971")
    assert first.status_code == 200
    assert len(gateway.requests) == 1
    _active_assessment(database, seeded_ids)
    second = ask("00000000-0000-4000-8000-000000000972")
    assert second.status_code >= 400
    assert len(gateway.requests) == 1
