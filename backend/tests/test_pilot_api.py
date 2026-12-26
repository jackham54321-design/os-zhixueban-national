from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from conftest import FIXTURE_PEPPER
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select
from sqlalchemy.orm import Session

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import Role, User, UserRole
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.pilot.models import DataDeletionRequest, PilotConsentEvent
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal
from os_agent_system.modules.qa.agent_request_lock import AgentRequestLocks, AgentWorkUnavailable

POLICY_SHA256 = hashlib.sha256(
    "# 测试知情同意\n\n仅供自动化测试。\n".encode()
).hexdigest()


def test_teacher_can_read_shared_onboarding_policy_and_role_status(
    client: TestClient,
    database: Database,
) -> None:
    teacher_token = "osa_teacher_onboarding_0123456789abcdef0123456789abcdef"
    with database.session_factory.begin() as db_session:
        teacher = User(external_subject="operator:teacher-onboarding")
        role = Role(code="teacher", name="教师")
        db_session.add_all([teacher, role])
        db_session.flush()
        db_session.add(
            UserRole(
                user_id=teacher.id,
                role_id=role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        db_session.add(
            AccessToken(
                user_id=teacher.id,
                label="teacher-onboarding",
                token_digest=digest_access_token(
                    teacher_token,
                    FIXTURE_PEPPER,
                ),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )

    headers = {"Authorization": f"Bearer {teacher_token}"}
    policy = client.get("/api/v1/pilot/policy", headers=headers)
    status = client.get("/api/v1/pilot/status", headers=headers)

    assert policy.status_code == 200, policy.json()
    assert policy.json()["policy_sha256"] == POLICY_SHA256
    assert status.status_code == 200, status.json()
    assert status.json() == {
        "roles": ["teacher"],
        "current_consent_granted": False,
        "latest_consent_decision": None,
        "deletion_request_status": None,
    }


def test_participant_can_read_exact_bound_consent_policy_and_status(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    policy = client.get("/api/v1/pilot/policy")
    status = client.get("/api/v1/pilot/status")

    assert policy.status_code == 200, policy.json()
    assert policy.json() == {
        "consent_version": "pilot-consent-v1",
        "policy_sha256": POLICY_SHA256,
        "document": "# 测试知情同意\n\n仅供自动化测试。\n",
    }
    assert status.status_code == 200
    assert status.json()["roles"] == ["student"]
    assert status.json()["current_consent_granted"] is True
    assert status.json()["latest_consent_decision"] == "granted"
    assert status.json()["deletion_request_status"] is None


def test_participant_can_grant_current_consent_before_starting_session(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(PilotConsentEvent))

    blocked = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "pilot_consent_required"

    granted = client.post(
        "/api/v1/pilot/consents",
        json={
            "consent_version": "pilot-consent-v1",
            "policy_sha256": POLICY_SHA256,
            "accepted": True,
            "adult_confirmed": True,
        },
    )

    assert granted.status_code == 201
    assert granted.json()["decision"] == "granted"
    assert granted.json()["consent_version"] == "pilot-consent-v1"
    assert granted.json()["policy_sha256"] == POLICY_SHA256
    allowed = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert allowed.status_code == 201


def test_consent_grant_rejects_noncurrent_document(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/pilot/consents",
        json={
            "consent_version": "pilot-consent-v1",
            "policy_sha256": "e" * 64,
            "accepted": True,
            "adult_confirmed": True,
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "consent_document_mismatch"


def test_normal_learning_requires_privacy_consent_without_adult_eligibility(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        session.execute(delete(PilotConsentEvent))
    assert client.post("/api/v1/learning/sessions", json=seeded_ids).status_code == 403
    grant = client.post("/api/v1/pilot/consents", json={
        "consent_version": "pilot-consent-v1",
        "policy_sha256": POLICY_SHA256,
        "accepted": True,
    })
    assert grant.status_code == 201
    assert grant.json()["adult_confirmed"] is False
    assert client.get("/api/v1/pilot/status").json()["current_consent_granted"] is True
    assert client.post("/api/v1/learning/sessions", json=seeded_ids).status_code == 201
    withdrawal = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    assert withdrawal.status_code == 201
    assert client.post("/api/v1/learning/sessions", json=seeded_ids).status_code == 401


def test_privacy_confirmation_cannot_be_skipped_by_omitting_age(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post("/api/v1/pilot/consents", json={
        "consent_version": "pilot-consent-v1",
        "policy_sha256": POLICY_SHA256,
        "accepted": False,
    })
    assert response.status_code == 422


def test_withdrawal_revokes_consent_and_opens_deletion_request(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    withdrawn = client.post(
        "/api/v1/pilot/withdrawals",
        json={"delete_data": True},
    )

    assert withdrawn.status_code == 201
    assert withdrawn.json()["consent_decision"] == "withdrawn"
    assert withdrawn.json()["deletion_request_status"] == "pending"
    assert withdrawn.json()["deletion_request_id"]

    blocked = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert blocked.status_code == 401
    assert blocked.json()["detail"]["code"] == "invalid_access_token"
    with database.session_factory() as db_session:
        audit = db_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "pilot_consent_withdrawn")
        )
        access_token = db_session.scalar(select(AccessToken))
    assert audit is not None
    assert audit.resource_id == withdrawn.json()["deletion_request_id"]
    assert access_token is not None
    assert access_token.status == "revoked"
    assert access_token.revoked_at is not None


def test_withdrawal_remains_available_when_consent_document_is_unreadable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    consent_path = client.app.state.settings.pilot_consent_document_file
    assert consent_path is not None
    consent_path.write_text("# 已被篡改\n", encoding="utf-8")
    assert client.app.state.settings.security_ready is False

    withdrawn = client.post(
        "/api/v1/pilot/withdrawals",
        json={"delete_data": True},
    )

    assert withdrawn.status_code == 201
    assert withdrawn.json()["deletion_request_status"] == "pending"
    with database.session_factory() as db_session:
        token = db_session.scalar(select(AccessToken))
        latest = db_session.scalar(
            select(PilotConsentEvent)
            .order_by(PilotConsentEvent.occurred_at.desc())
            .limit(1)
        )
    assert token is not None and token.status == "revoked"
    assert latest is not None and latest.decision == "withdrawn"
    assert latest.policy_sha256 == POLICY_SHA256


@pytest.mark.parametrize("missing_path", [True, False])
def test_withdrawal_fails_without_changing_account_when_agent_gate_is_unavailable(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path, missing_path: bool
) -> None:
    settings = client.app.state.settings
    settings.global_qa_enabled = True
    settings.global_qa_memory_journal_file = None if missing_path else tmp_path / "missing" / "log"
    with database.session_factory() as db_session:
        user_id = db_session.scalar(select(AccessToken.user_id))
        assert user_id is not None
        settings.global_qa_allowed_user_ids = [user_id]
    result = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    assert result.status_code == 503
    with database.session_factory() as db_session:
        token = db_session.scalar(select(AccessToken))
        assert token is not None and token.status == "active"
        assert db_session.scalar(select(func.count(DataDeletionRequest.id))) == 0


@pytest.mark.parametrize("missing_path", [True, False])
def test_withdrawal_without_agent_access_survives_unavailable_agent_gate(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path, missing_path: bool
) -> None:
    settings = client.app.state.settings
    settings.global_qa_enabled = True
    settings.global_qa_allowed_user_ids = []
    settings.global_qa_memory_journal_file = None if missing_path else tmp_path / "missing" / "log"
    result = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    assert result.status_code == 201
    with database.session_factory() as db_session:
        token = db_session.scalar(select(AccessToken))
        assert token is not None and token.status == "revoked"
        assert db_session.scalar(select(func.count(DataDeletionRequest.id))) == 1


@pytest.mark.parametrize("fault", ["unsafe_directory", "busy"])
def test_noneligible_withdrawal_fails_closed_for_unsafe_or_busy_existing_gate(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path, monkeypatch, fault
) -> None:
    settings = client.app.state.settings
    settings.global_qa_enabled = True
    settings.global_qa_allowed_user_ids = []
    settings.global_qa_memory_journal_file = tmp_path / "forget.jsonl"
    if fault == "unsafe_directory":
        directory = tmp_path / "request-locks.v1"
        directory.mkdir(mode=0o700)
        directory.chmod(0o755)
    else:
        def fail_busy(*_args, **_kwargs):
            raise AgentWorkUnavailable("agent_dispatch_busy")

        monkeypatch.setattr(AgentRequestLocks, "acquire_dispatch", fail_busy)
    result = client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    assert result.status_code == 503
    with database.session_factory() as db:
        token = db.scalar(select(AccessToken))
        assert token is not None and token.status == "active"
        assert db.scalar(select(func.count(DataDeletionRequest.id))) == 0


def test_withdrawal_commit_failure_is_not_reported_as_success(
    client: TestClient, database: Database, seeded_ids: dict[str, str], tmp_path
) -> None:
    settings = client.app.state.settings
    with database.session_factory() as db:
        user_id = db.scalar(select(AccessToken.user_id))
        assert user_id is not None
    settings.global_qa_enabled = True
    settings.global_qa_allowed_user_ids = [user_id]
    settings.global_qa_memory_journal_file = tmp_path / "forget.jsonl"
    journal = MemoryJournal(
        settings.global_qa_memory_journal_file, settings.resolved_auth_token_pepper
    )
    journal.initialize()

    def mark_withdrawal(session: Session, _context: object, _instances: object) -> None:
        if any(isinstance(row, PilotConsentEvent) and row.decision == "withdrawn"
               for row in session.new):
            session.info["synthetic_withdrawal_written"] = True

    def fail_commit(session: Session) -> None:
        if session.info.get("synthetic_withdrawal_written"):
            raise RuntimeError("synthetic withdrawal commit failure")

    event.listen(Session, "before_flush", mark_withdrawal)
    event.listen(Session, "before_commit", fail_commit)
    try:
        fault_client = TestClient(
            client.app, raise_server_exceptions=False, headers=dict(client.headers)
        )
        result = fault_client.post("/api/v1/pilot/withdrawals", json={"delete_data": True})
    finally:
        event.remove(Session, "before_flush", mark_withdrawal)
        event.remove(Session, "before_commit", fail_commit)
    assert result.status_code == 500
    with database.session_factory() as db:
        token = db.scalar(select(AccessToken))
        assert token is not None and token.status == "active"
        assert db.scalar(select(func.count(DataDeletionRequest.id))) == 0
    lease = AgentRequestLocks(tmp_path).acquire_dispatch(journal.owner_key(user_id), timeout=0.05)
    lease.release()


def test_repeat_withdrawal_reuses_the_single_open_deletion_request(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    first = client.post(
        "/api/v1/pilot/withdrawals",
        json={"delete_data": True},
    )
    assert first.status_code == 201

    replacement_token = "replacement-withdrawal-token"
    with database.session_factory.begin() as db_session:
        user = db_session.scalar(select(User))
        assert user is not None
        db_session.add(
            AccessToken(
                user_id=user.id,
                label="replacement",
                token_digest=digest_access_token(replacement_token, FIXTURE_PEPPER),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
    client.headers["Authorization"] = f"Bearer {replacement_token}"

    repeated = client.post(
        "/api/v1/pilot/withdrawals",
        json={"delete_data": True},
    )

    assert repeated.status_code == 201
    assert repeated.json()["deletion_request_id"] == first.json()["deletion_request_id"]
    with database.session_factory() as db_session:
        count = db_session.scalar(select(func.count(DataDeletionRequest.id)))
    assert count == 1


def test_new_token_cannot_regrant_consent_while_deletion_is_open(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    withdrawn = client.post(
        "/api/v1/pilot/withdrawals",
        json={"delete_data": True},
    )
    assert withdrawn.status_code == 201

    replacement_token = "replacement-consent-token"
    with database.session_factory.begin() as db_session:
        user = db_session.scalar(select(User))
        assert user is not None
        db_session.add(
            AccessToken(
                user_id=user.id,
                label="replacement",
                token_digest=digest_access_token(replacement_token, FIXTURE_PEPPER),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
    client.headers["Authorization"] = f"Bearer {replacement_token}"

    regrant = client.post(
        "/api/v1/pilot/consents",
        json={
            "consent_version": "pilot-consent-v1",
            "policy_sha256": POLICY_SHA256,
            "accepted": True,
            "adult_confirmed": True,
        },
    )

    assert regrant.status_code == 409
    assert regrant.json()["detail"]["code"] == "deletion_request_open"


def test_consent_grant_writes_sanitized_audit_event(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/pilot/consents",
        json={
            "consent_version": "pilot-consent-v1",
            "policy_sha256": POLICY_SHA256,
            "accepted": True,
            "adult_confirmed": True,
        },
    )
    assert response.status_code == 201

    with database.session_factory() as db_session:
        event = db_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "pilot_consent_granted")
        )
    assert event is not None
    assert event.outcome == "success"
    assert event.request_id == response.headers["X-Request-ID"]
    assert event.details == {
        "consent_version": "pilot-consent-v1",
        "policy_sha256": POLICY_SHA256,
    }


def test_pilot_consent_endpoint_is_rate_limited(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    client.app.state.settings.api_rate_limit_per_minute = 1
    payload = {
        "consent_version": "pilot-consent-v1",
        "policy_sha256": POLICY_SHA256,
        "accepted": True,
        "adult_confirmed": True,
    }

    first = client.post("/api/v1/pilot/consents", json=payload)
    limited = client.post("/api/v1/pilot/consents", json=payload)

    assert first.status_code == 201
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "rate_limit_exceeded"
