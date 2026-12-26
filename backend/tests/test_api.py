from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

import os_agent_system.main as main_module
from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION, Settings
from os_agent_system.core.database import Database
from os_agent_system.main import (
    PRODUCTION_IDENTITY_FUNCTIONS,
    PRODUCTION_READINESS_TABLES,
    PRODUCTION_RUNTIME_IDENTITY_FUNCTIONS,
    _identity_service_is_ready,
    _production_database_url_error,
    create_app,
)
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentStagingRow,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    User,
    UserRole,
)
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.identity.models import AccessToken, RateLimitWindow
from os_agent_system.modules.identity.provisioning import (
    disable_participant_access,
    revoke_access_token,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningSession,
    MasteryState,
    QuestionAttempt,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent


def _assemble_stage(client: TestClient, session_id: str) -> dict[str, object]:
    response = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert response.status_code == 200
    return response.json()


def _fixture_answer(question_source_id: str) -> str:
    return {"Q-0001": "A", "Q-0002": "C", "Q-9999": "B"}[question_source_id]


def _secure_attempt_payload(
    stage_attempt: dict[str, object],
    *,
    client_event_id: str,
    response: str | None = None,
    confidence: float | None = None,
) -> dict[str, object]:
    question_source_id = str(stage_attempt["question_source_ids"][0])
    payload: dict[str, object] = {
        "client_event_id": client_event_id,
        "stage_attempt_id": stage_attempt["stage_attempt_id"],
        "question_source_id": question_source_id,
        "response": response if response is not None else _fixture_answer(question_source_id),
    }
    if confidence is not None:
        payload["confidence"] = confidence
    return payload


def test_health_and_capabilities(client: TestClient) -> None:
    first_live = client.get("/health/live")
    second_live = client.get("/health/live")
    assert first_live.json()["status"] == "ok"
    assert first_live.headers["X-Request-ID"]
    assert first_live.headers["X-Request-ID"] != second_live.headers["X-Request-ID"]
    assert client.get("/health/ready").json() == {
        "status": "ready",
        "database": "available",
    }

    capabilities = client.get("/api/v1/system/capabilities").json()
    assert capabilities["architecture"]["backend"] == "fastapi-modular-monolith"
    assert capabilities["runtime"]["database_kind"] == "sqlite+pysqlite"
    assert capabilities["runtime"]["model_provider"] == "disabled"
    assert capabilities["runtime"]["model_ready"] is False
    assert isinstance(client.app.state.model_gateway, DisabledModelGateway)


def test_lifespan_disposes_database_even_when_gateway_close_fails(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disposed = False
    original_dispose = database.engine.dispose

    def tracking_dispose() -> None:
        nonlocal disposed
        disposed = True
        original_dispose()

    class ExplodingGateway:
        def close(self) -> None:
            raise RuntimeError("close failed")

    monkeypatch.setattr(database.engine, "dispose", tracking_dispose)
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=str(database.engine.url),
        model_provider="disabled",
    )
    application = create_app(settings=settings, database=database)

    with pytest.raises(RuntimeError, match="close failed"), TestClient(application):
        application.state.model_gateway = ExplodingGateway()

    assert disposed is True


def test_cors_preflight_allows_the_qa_memory_delete_contract(
    client: TestClient,
) -> None:
    response = client.options(
        "/api/v1/learning/qa/memory/interaction-1",
        headers={
            "Origin": "http://testserver",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == 200
    assert "DELETE" in response.headers["Access-Control-Allow-Methods"]


def test_internal_deployment_attestation_uses_the_live_process_and_database(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    assets = tmp_path / "attested-assets"
    assets.mkdir()
    (assets / "diagram.txt").write_text("synthetic diagram", encoding="utf-8")
    client.app.state.settings.content_assets = assets
    client.app.state.settings.content_asset_roots = []
    assert seeded_ids["course_id"]
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert user_id is not None
        historical_version = ContentVersion(
            label="historical-assets",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/historical.xlsx",
            source_assets="/fixture/historical.assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        draft_version = ContentVersion(
            label="teacher-review-assets",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/teacher-review.xlsx",
            source_assets="/fixture/teacher-review.assets",
            status="staging",
            validation_status="ready",
            validation_report={},
            teacher_approved=False,
        )
        session.add_all([historical_version, draft_version])
        session.flush()
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="exam_408",
                content_version_id=draft_version.id,
                status="draft",
                bound_by_user_id=user_id,
            )
        )
        session.add(
            LearningSession(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=historical_version.id,
                status="completed",
            )
        )
    with database.engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        connection.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:revision)"),
            {"revision": EXPECTED_ALEMBIC_REVISION},
        )

    response = client.get("/internal/deployment-attestation")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert payload["schema_version"] == "os-agent-runtime-attestation-v1"
    assert payload["process_id"] > 0
    assert payload["package_root"].endswith("/os_agent_system")
    assert payload["import_origin"].endswith("/os_agent_system/__init__.py")
    assert len(payload["package_sha256"]) == 64
    assert payload["package_file_count"] > 0
    assert payload["startup_package_sha256"] == payload["package_sha256"]
    assert payload["current_disk_package_sha256"] == payload["package_sha256"]
    assert payload["alembic_revision"] == EXPECTED_ALEMBIC_REVISION
    assert payload["database_content_asset_sha256s"] == [
        "b" * 64,
        "d" * 64,
        "f" * 64,
    ]
    assert len(payload["runtime_content_asset_roots"]) == 1
    assert payload["runtime_content_asset_roots"][0]["path"] == str(assets.resolve())
    assert all(
        len(item["assets_sha256"]) == 64 and item["file_count"] > 0
        for item in payload["runtime_content_asset_roots"]
    )


def test_internal_deployment_attestation_reports_startup_and_current_disk_digests(
    client: TestClient,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with database.engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        connection.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:revision)"),
            {"revision": EXPECTED_ALEMBIC_REVISION},
        )
    startup = dict(client.app.state.runtime_package_identity)
    live = {**startup, "package_sha256": "c" * 64}
    monkeypatch.setattr(main_module, "runtime_package_identity", lambda: live)

    response = client.get("/internal/deployment-attestation")

    assert response.status_code == 200
    assert response.json()["package_sha256"] == "c" * 64
    assert response.json()["current_disk_package_sha256"] == "c" * 64
    assert response.json()["startup_package_sha256"] == startup[
        "package_sha256"
    ]
    assert response.json()["startup_package_sha256"] != response.json()[
        "current_disk_package_sha256"
    ]


def test_production_readiness_uses_narrow_identity_functions() -> None:
    assert "course_path_content_bindings" in PRODUCTION_READINESS_TABLES
    assert "teaching_content_blocks" in PRODUCTION_READINESS_TABLES
    assert "email_verification_codes" not in PRODUCTION_READINESS_TABLES
    assert len(PRODUCTION_IDENTITY_FUNCTIONS) == 14
    assert PRODUCTION_RUNTIME_IDENTITY_FUNCTIONS == (
        "identity_api.authenticate_access_token(text,boolean)",
        "identity_api.lock_and_validate_token_subject(text,text)",
        "identity_api.revoke_authenticated_subject_tokens(text,text,text)",
    )
    assert not any(
        "issue_login_token" in signature
        for signature in PRODUCTION_RUNTIME_IDENTITY_FUNCTIONS
    )


def test_identity_service_readiness_requires_ready_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Response:
        status = 200

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return b'{"status":"ready","database":"available"}'

    monkeypatch.setattr(main_module, "urlopen", lambda *_args, **_kwargs: Response())

    assert _identity_service_is_ready() is True


@pytest.mark.parametrize(
    ("status_code", "payload"),
    (
        (503, b'{"status":"not_ready"}'),
        (200, b'{"status":"ok"}'),
        (200, b"not-json"),
    ),
)
def test_identity_service_readiness_fails_closed(
    status_code: int,
    payload: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Response:
        status = status_code

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return payload

    monkeypatch.setattr(main_module, "urlopen", lambda *_args, **_kwargs: Response())

    assert _identity_service_is_ready() is False


@pytest.mark.parametrize("reason,expected", [
    ("TimeoutError", "reason=TimeoutError"),
    ("synthetic-private-value", "reason=other"),
])
def test_identity_readiness_logs_only_safe_failure_reason(
    reason: str, expected: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    import io
    import json
    from urllib.error import HTTPError

    def unavailable(*_args, **_kwargs):
        body = json.dumps({"status": "not_ready", "reason": reason}).encode()
        raise HTTPError("http://127.0.0.1/health", 503, "unavailable", None, io.BytesIO(body))

    monkeypatch.setattr(main_module, "urlopen", unavailable)
    assert _identity_service_is_ready() is False
    assert expected in caplog.text
    assert "synthetic-private-value" not in caplog.text


def test_identity_readiness_logs_timeout_type_without_exception_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    from urllib.error import URLError

    def unavailable(*_args, **_kwargs):
        raise URLError(TimeoutError("synthetic-private-value"))

    monkeypatch.setattr(main_module, "urlopen", unavailable)
    assert _identity_service_is_ready() is False
    assert "network failure=TimeoutError" in caplog.text
    assert "synthetic-private-value" not in caplog.text


def test_production_database_url_validation_fails_closed_on_parse_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_url(_value: str) -> None:
        raise ValueError("invalid fixture")

    monkeypatch.setattr(main_module, "make_url", reject_url)

    assert _production_database_url_error(
        "redacted-invalid-url",
        expected_role="os_agent_runtime",
    ) == "database_url_invalid"


@pytest.mark.parametrize(
    ("database_url", "expected"),
    (
        (
            "postgresql+psycopg://other@127.0.0.1:5432/os_agent",
            "database_role_mismatch",
        ),
        (
            "postgresql+psycopg://os_agent_runtime:secret@127.0.0.1:5432/os_agent",
            "database_password_in_url",
        ),
        (
            "postgresql+psycopg://os_agent_runtime@db.internal:5432/os_agent",
            "database_host_not_local",
        ),
        (
            "postgresql+psycopg://os_agent_runtime@127.0.0.1:5432",
            "database_name_missing",
        ),
        (
            "postgresql+psycopg://os_agent_runtime@127.0.0.1:5432/os_agent",
            None,
        ),
    ),
)
def test_production_database_url_validation_contract(
    database_url: str,
    expected: str | None,
) -> None:
    assert _production_database_url_error(
        database_url,
        expected_role="os_agent_runtime",
    ) == expected


def test_sqlite_identity_adapter_refuses_postgres_rate_limit_contract(
    database: Database,
) -> None:
    with (
        database.session_factory() as session,
        pytest.raises(RuntimeError, match="SQLite rate limiting"),
    ):
        IdentityDatabaseApi(session).hit_auth_rate_limit(
            subject_digest="a" * 32,
            scope="auth",
            limit_per_minute=5,
        )


def test_production_readiness_fails_closed_without_security_configuration(
    database: Database,
) -> None:
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=str(database.engine.url),
        model_provider="disabled",
        auth_token_pepper=None,
        pilot_consent_policy_sha256="",
    )
    with TestClient(create_app(settings=settings, database=database)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "database": "available",
        "security": "unavailable",
        "reason": "security_configuration",
    }


def test_production_readiness_fails_closed_without_model_configuration(
    database: Database,
    tmp_path: Path,
) -> None:
    credential = tmp_path / "auth-token-pepper"
    credential.write_text(
        "production-test-pepper-0123456789abcdef0123456789abcdef",
        encoding="utf-8",
    )
    credential.chmod(0o600)
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# 测试知情同意\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=str(database.engine.url),
        model_provider="disabled",
        auth_token_pepper_file=credential,
        pilot_consent_document_file=consent,
        pilot_consent_policy_sha256=hashlib.sha256(consent.read_bytes()).hexdigest(),
    )
    with TestClient(create_app(settings=settings, database=database)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "database": "available",
        "model": "unavailable",
        "reason": "model_configuration",
    }


def test_production_readiness_rejects_non_postgresql_runtime_even_with_other_config(
    database: Database,
    tmp_path: Path,
) -> None:
    pepper = tmp_path / "auth-token-pepper"
    pepper.write_text(
        "production-test-pepper-0123456789abcdef0123456789abcdef",
        encoding="utf-8",
    )
    pepper.chmod(0o600)
    model_key = tmp_path / "qwen-api-key"
    model_key.write_text("sk-production-fixture", encoding="utf-8")
    model_key.chmod(0o600)
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# 测试知情同意\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=str(database.engine.url),
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key_file=model_key,
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
        auth_token_pepper_file=pepper,
        pilot_consent_document_file=consent,
        pilot_consent_policy_sha256=hashlib.sha256(consent.read_bytes()).hexdigest(),
    )
    with TestClient(create_app(settings=settings, database=database)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "database": "misconfigured",
        "reason": "database_backend_not_postgresql",
    }


def test_production_readiness_rejects_non_postgresql_before_revision_check(
    database: Database,
    tmp_path: Path,
) -> None:
    pepper = tmp_path / "auth-token-pepper"
    pepper.write_text("p" * 64, encoding="utf-8")
    pepper.chmod(0o600)
    model_key = tmp_path / "qwen-api-key"
    model_key.write_text("sk-production-fixture", encoding="utf-8")
    model_key.chmod(0o600)
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# 测试知情同意\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=str(database.engine.url),
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key_file=model_key,
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
        auth_token_pepper_file=pepper,
        pilot_consent_document_file=consent,
        pilot_consent_policy_sha256=hashlib.sha256(
            consent.read_bytes()
        ).hexdigest(),
    )
    with database.engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        connection.execute(
            text("INSERT INTO alembic_version (version_num) VALUES ('stale')")
        )

    with TestClient(create_app(settings=settings, database=database)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["reason"] == "database_backend_not_postgresql"


def test_learning_api_requires_bearer_authentication(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/learning/sessions",
        headers={"Authorization": ""},
        json=seeded_ids,
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"


def test_learning_api_rejects_unknown_bearer_token(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/learning/sessions",
        headers={"Authorization": "Bearer definitely-invalid"},
        json=seeded_ids,
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_access_token"


def test_authentication_failure_writes_sanitized_audit_event(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/learning/sessions",
        headers={"Authorization": "Bearer never-log-this-token"},
        json=seeded_ids,
    )
    assert response.status_code == 401

    with database.session_factory() as db_session:
        event = db_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "http_access_denied")
        )
    assert event is not None
    assert event.actor_user_id is None
    assert event.outcome == "401"
    assert event.details == {
        "method": "POST",
        "path": "/api/v1/learning/sessions",
        "status_code": 401,
    }
    assert "never-log-this-token" not in str(event.details)


def test_audit_storage_failure_does_not_mask_access_denial(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    seeded_ids: dict[str, str],
) -> None:
    def fail_audit_write(*args: object, **kwargs: object) -> None:
        raise RuntimeError("simulated audit storage outage")

    monkeypatch.setattr(
        "os_agent_system.main.record_audit_event",
        fail_audit_write,
    )
    del client.headers["Authorization"]

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"
    assert response.headers["X-Request-ID"]


def test_learning_api_rejects_revoked_bearer_token(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        token = db_session.scalar(select(AccessToken))
        assert token is not None
        token.status = "revoked"
        token.revoked_at = datetime.now(UTC)

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_access_token"


def test_learning_api_rejects_expired_bearer_token(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        token = db_session.scalar(select(AccessToken))
        assert token is not None
        token.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_access_token"


def test_operator_token_revocation_takes_effect_on_the_next_request(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        token = db_session.scalar(select(AccessToken))
        assert token is not None
        revoke_access_token(
            db_session,
            token.id,
            reason_code="operator_emergency",
        )

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_access_token"


def test_operator_participant_disable_takes_effect_on_the_next_request(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        user = db_session.scalar(select(User))
        assert user is not None
        revoked_count = disable_participant_access(
            db_session,
            user.id,
            reason_code="participant_exit",
        )
    assert revoked_count == 1

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_access_token"


def test_learning_session_rejects_body_controlled_user_identity(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "user_id": "00000000-0000-0000-0000-000000000000"},
    )

    assert response.status_code == 422
    assert any(
        error["type"] == "extra_forbidden" and error["loc"][-1] == "user_id"
        for error in response.json()["detail"]
    )


def test_learning_session_requires_student_role(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(UserRole))

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_required"
    with database.session_factory() as db_session:
        audit = db_session.scalar(
            select(AuditEvent).where(AuditEvent.outcome == "403")
        )
    assert audit is not None
    assert audit.actor_user_id is not None


def test_learning_session_requires_active_course_enrollment(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(Enrollment))

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "active_enrollment_required"


def test_learning_session_requires_student_role_for_the_exact_course_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        other_course = Course(
            code="OS-OTHER",
            title="另一门课程",
            status="active",
        )
        db_session.add(other_course)
        db_session.flush()
        binding = db_session.scalar(select(UserRole))
        assert binding is not None
        binding.scope_type = "course"
        binding.scope_id = other_course.id

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_scope_required"
    assert response.json()["detail"]["scope_type"] == "course"


def test_learning_session_requires_current_pilot_consent(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(PilotConsentEvent))

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "pilot_consent_required"


def test_production_learning_api_blocks_when_bound_consent_file_changes(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    settings = client.app.state.settings
    consent_path = settings.pilot_consent_document_file
    assert consent_path is not None
    pepper_path = consent_path.parent / "production-test-auth-pepper"
    pepper_path.write_text(settings.resolved_auth_token_pepper, encoding="utf-8")
    pepper_path.chmod(0o600)
    settings.auth_token_pepper = None
    settings.auth_token_pepper_file = pepper_path
    settings.environment = "production"
    consent_path.write_text("# 已被篡改\n", encoding="utf-8")
    assert settings.security_ready is False

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "production_security_unavailable"


def test_learning_session_rejects_noncurrent_staging_content(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        staging = ContentVersion(
            label="staging-v1",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/staging.xlsx",
            source_assets="/fixture/staging-assets",
            status="staging",
            validation_status="conditionally_ready",
            validation_report={},
            teacher_approved=False,
        )
        db_session.add(staging)
        db_session.flush()
        staging_id = staging.id

    response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "content_version_id": staging_id},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"


def test_new_learning_session_rejects_old_published_content_after_course_pointer_switch(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        course = db_session.get(Course, seeded_ids["course_id"])
        assert course is not None
        next_version = ContentVersion(
            label="test-v2",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/content-v2.xlsx",
            source_assets="/fixture/assets-v2",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        db_session.add(next_version)
        db_session.flush()
        course.current_content_version_id = next_version.id

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"


def test_new_learning_session_fails_closed_when_course_has_no_current_pointer(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        course = db_session.get(Course, seeded_ids["course_id"])
        assert course is not None
        course.current_content_version_id = None

    response = client.post("/api/v1/learning/sessions", json=seeded_ids)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"


def test_learning_overview_uses_course_pointer_after_rollback(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        course = db_session.get(Course, seeded_ids["course_id"])
        assert course is not None
        rolled_back_version = ContentVersion(
            label="test-v2-rolled-back",
            workbook_sha256="g" * 64,
            assets_sha256="h" * 64,
            source_workbook="/fixture/content-v2-rolled-back.xlsx",
            source_assets="/fixture/assets-v2-rolled-back",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        db_session.add(rolled_back_version)
        db_session.flush()
        course.current_content_version_id = seeded_ids["content_version_id"]

    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    assert response.json()[0]["content_version_id"] == seeded_ids["content_version_id"]


def test_existing_learning_session_blocks_writes_after_course_pointer_switch(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert session_response.status_code == 201
    stage_attempt = _assemble_stage(client, session_response.json()["id"])
    current_replay = client.get(
        "/api/v1/learning/sessions/"
        f"{session_response.json()['id']}/stage-attempts/"
        f"{stage_attempt['stage_attempt_id']}"
    )
    assert current_replay.status_code == 200
    assert current_replay.json()["content_version_id"] == seeded_ids[
        "content_version_id"
    ]
    assert current_replay.json()["content_version_label"] == "test-v1"
    assert current_replay.json()["content_version_is_current"] is True

    with database.session_factory.begin() as db_session:
        course = db_session.get(Course, seeded_ids["course_id"])
        assert course is not None
        next_version = ContentVersion(
            label="test-v2-existing-session",
            workbook_sha256="i" * 64,
            assets_sha256="j" * 64,
            source_workbook="/fixture/content-v2-existing-session.xlsx",
            source_assets="/fixture/assets-v2-existing-session",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        db_session.add(next_version)
        db_session.flush()
        course.current_content_version_id = next_version.id

    response = client.post(
        f"/api/v1/learning/sessions/{session_response.json()['id']}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="pointer-switch:existing-session",
        ),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    replay = client.get(
        "/api/v1/learning/sessions/"
        f"{session_response.json()['id']}/stage-attempts/"
        f"{stage_attempt['stage_attempt_id']}"
    )

    assert replay.status_code == 200
    assert replay.json()["content_version_id"] == seeded_ids["content_version_id"]
    assert replay.json()["content_version_label"] == "test-v1"
    assert replay.json()["content_version_is_current"] is False


def test_learning_session_attempt_and_idempotency(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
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
    stage_attempt = _assemble_stage(client, session_id)
    attempt_payload = _secure_attempt_payload(
        stage_attempt,
        client_event_id="device-a:attempt-1",
    )
    first = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=attempt_payload,
    )
    repeated = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=attempt_payload,
    )

    assert first.status_code == 201
    assert repeated.status_code == 201
    assert first.json()["id"] == repeated.json()["id"]
    assert first.json() == repeated.json()
    assert first.json()["mastery"][0]["mastery"] == 0.25
    assert first.json()["confidence"] is None

    with database.session_factory() as db_session:
        assert len(list(db_session.scalars(select(QuestionAttempt)))) == 1
        assert len(list(db_session.scalars(select(MasteryState)))) == 1
        event_types = list(db_session.scalars(select(LearningEvent.event_type)))
        assert Counter(event_types) == Counter(["session_started", "question_attempted"])


def test_student_reported_confidence_is_stored_and_weights_mastery(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "stage_source_id": "STG-01-1",
            "current_chapter": "进程管理",
        },
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    payload = _secure_attempt_payload(
        stage_attempt,
        client_event_id="device-a:confident-attempt",
        confidence=1.0,
    )
    first = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=payload,
    )
    replay_conflict = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json={**payload, "confidence": 0.2},
    )
    invalid = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="device-a:invalid-confidence",
            confidence=1.5,
        ),
    )

    assert first.status_code == 201
    assert first.json()["confidence"] == 1.0
    assert first.json()["mastery"][0]["mastery"] == 0.35
    assert replay_conflict.status_code == 409
    assert replay_conflict.json()["detail"]["code"] == "client_event_id_conflict"
    assert invalid.status_code == 422


def test_attempt_preserves_max_length_client_event_id_in_audit_event(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert session_response.status_code == 201
    client_event_id = "x" * 120
    stage_attempt = _assemble_stage(client, session_response.json()["id"])

    response = client.post(
        f"/api/v1/learning/sessions/{session_response.json()['id']}/attempts",
        json=_secure_attempt_payload(stage_attempt, client_event_id=client_event_id),
    )

    assert response.status_code == 201
    with database.session_factory() as db_session:
        event = db_session.scalar(
            select(LearningEvent).where(
                LearningEvent.event_type == "question_attempted"
            )
        )
    assert event is not None
    assert event.client_event_id == client_event_id
    assert len(event.client_event_id) == 120


def test_rollback_blocks_writes_from_existing_learning_session(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)

    with database.session_factory.begin() as db_session:
        version = db_session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "approved"
        version.published_at = None
        version.published_by = None

    attempt = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="device-a:after-rollback",
        ),
    )
    assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_id,
            "stage_source_id": "STG-01-1",
        },
    )

    assert attempt.status_code == 409
    assert attempt.json()["detail"]["code"] == "content_generation_changed"
    assert assembly.status_code == 409
    assert assembly.json()["detail"]["code"] == "content_generation_changed"


def test_attempt_rejects_untrusted_question_mapping(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    payload = _secure_attempt_payload(
        stage_attempt,
        client_event_id="device-a:attempt-invalid-mapping",
    )
    payload["knowledge_point_source_ids"] = ["KP-01-002"]

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=payload,
    )

    assert response.status_code == 422
    assert any(
        item["type"] == "extra_forbidden"
        and item["loc"][-1] == "knowledge_point_source_ids"
        for item in response.json()["detail"]
    )


def test_attempt_rejects_cross_user_session_access(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    with database.session_factory.begin() as db_session:
        other_user = User(status="active")
        db_session.add(other_user)
        db_session.flush()
        learning_session = db_session.get(LearningSession, session_id)
        assert learning_session is not None
        learning_session.user_id = other_user.id

    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="device-a:cross-user",
        ),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "session_access_denied"


def test_attempt_idempotency_key_is_scoped_to_the_authenticated_user(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    own_session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    own_session_id = own_session_response.json()["id"]
    own_stage_attempt = _assemble_stage(client, own_session_id)
    with database.session_factory.begin() as db_session:
        other_user = User(status="active")
        other_session = LearningSession(
            user_id=other_user.id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
        )
        db_session.add(other_user)
        db_session.flush()
        other_session.user_id = other_user.id
        db_session.add(other_session)
        db_session.flush()
        other_stage_attempt = StageAttempt(
            session_id=other_session.id,
            user_id=other_user.id,
            course_id=other_session.course_id,
            content_version_id=seeded_ids["content_version_id"],
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-0001"],
        )
        db_session.add(other_stage_attempt)
        db_session.flush()
        other_attempt = QuestionAttempt(
            session_id=other_session.id,
            user_id=other_user.id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            stage_attempt_id=other_stage_attempt.id,
            stage_source_id="STG-01-1",
            question_source_id="Q-0001",
            knowledge_point_source_ids=["KP-01-001"],
            response="private-other-user-answer",
            correct=True,
            score=1.0,
            scoring_method="deterministic_exact",
            scoring_version="exact-v1",
            scoring_evidence={},
            client_event_id="shared-device:event-1",
            result_snapshot={
                "id": "private-other-user-attempt",
                "client_event_id": "shared-device:event-1",
                "question_source_id": "Q-0001",
                "correct": True,
                "score": 1.0,
                "confidence": None,
                "scoring_method": "server_normalized_exact",
                "scoring_version": "normalized-exact-v1",
                "review_status": "not_required",
                "mastery": [],
            },
        )
        db_session.add(other_attempt)
        db_session.flush()
        other_attempt_id = other_attempt.id

    response = client.post(
        f"/api/v1/learning/sessions/{own_session_id}/attempts",
        json=_secure_attempt_payload(
            own_stage_attempt,
            client_event_id="shared-device:event-1",
        ),
    )

    assert response.status_code == 201
    assert other_attempt_id not in response.text
    assert "private-other-user-answer" not in response.text


def test_incorrect_attempt_enters_wrong_book(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    response = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="device-a:attempt-wrong",
            response="definitely-wrong",
        ),
    )

    assert response.status_code == 201
    with database.session_factory() as db_session:
        wrong = db_session.scalar(select(WrongBookEntry))
        assert wrong is not None
        assert wrong.question_source_id == stage_attempt["question_source_ids"][0]
        assert wrong.error_count == 1


def test_stage_assembly_requires_evaluation_before_another_attempt(
    client: TestClient,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    seeded_ids: dict[str, str],
) -> None:
    monkeypatch.setattr(secrets, "randbits", lambda bits: (1 << bits) - 1)
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    first_stage_attempt = _assemble_stage(client, session_id)
    attempt = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            first_stage_attempt,
            client_event_id="device-a:persisted-exclusion",
        ),
    )
    assert attempt.status_code == 201

    blocked_open = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_id,
            "stage_source_id": "STG-01-1",
        },
    )
    assert blocked_open.status_code == 409
    assert blocked_open.json()["detail"]["code"] == "stage_attempt_in_progress"

    evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": first_stage_attempt["stage_attempt_id"],
        },
    )
    assert evaluation.status_code == 200
    assert evaluation.json()["passed"] is True
    blocked_passed = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert blocked_passed.status_code == 409
    assert blocked_passed.json()["detail"]["code"] == "stage_already_passed"


def test_stage_assembly_rejects_client_supplied_question_pool(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
            "question_source_ids": ["Q-0001", "Q-UNTRUSTED"],
        },
    )

    assert response.status_code == 422
    assert any(
        error["type"] == "extra_forbidden"
        and error["loc"][-1] == "question_source_ids"
        for error in response.json()["detail"]
    )


def test_stage_assembly_rejects_cross_user_session_access(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    with database.session_factory.begin() as db_session:
        other_user = User(status="active")
        db_session.add(other_user)
        db_session.flush()
        learning_session = db_session.get(LearningSession, session_id)
        assert learning_session is not None
        learning_session.user_id = other_user.id

    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_id,
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "session_access_denied"


def test_stage_assembly_derives_pool_from_stage_knowledge_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    from os_agent_system.modules.content.models import StageBlueprint

    with database.session_factory.begin() as db_session:
        blueprint = db_session.scalar(select(StageBlueprint))
        assert blueprint is not None
        blueprint.question_count = 2

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert set(response.json()["question_source_ids"]) == {"Q-0001", "Q-0002"}
    assert "Q-9999" not in response.json()["question_source_ids"]


def test_stage_assembly_uses_normalized_scope_without_staging_payload(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(ContentStagingRow))

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["question_source_ids"][0] in {"Q-0001", "Q-0002"}


def test_learning_session_rejects_stage_outside_content_version(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-UNKNOWN"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "stage_not_in_content_version"


def test_stage_evaluation_requires_student_role(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    recorded = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="role-check:attempt",
        ),
    )
    assert recorded.status_code == 201
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(UserRole))

    evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
        },
    )

    assert evaluation.status_code == 403
    assert evaluation.json()["detail"]["code"] == "role_required"


def test_learning_rate_limit_returns_429_with_retry_after(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    recorded = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="rate-limit:attempt",
        ),
    )
    assert recorded.status_code == 201
    with database.session_factory.begin() as db_session:
        db_session.execute(delete(RateLimitWindow))
    client.app.state.settings.api_rate_limit_per_minute = 2
    payload = {
        "session_id": session_id,
        "stage_attempt_id": stage_attempt["stage_attempt_id"],
    }

    first = client.post("/api/v1/stages/evaluate", json=payload)
    second = client.post("/api/v1/stages/evaluate", json=payload)
    limited = client.post("/api/v1/stages/evaluate", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "60"
    assert limited.json()["detail"]["code"] == "rate_limit_exceeded"
    with database.session_factory() as db_session:
        audit = db_session.scalar(
            select(AuditEvent).where(AuditEvent.outcome == "429")
        )
    assert audit is not None
    assert audit.actor_user_id is not None


def test_stage_evaluation(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    session_response = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    session_id = session_response.json()["id"]
    stage_attempt = _assemble_stage(client, session_id)
    recorded = client.post(
        f"/api/v1/learning/sessions/{session_id}/attempts",
        json=_secure_attempt_payload(
            stage_attempt,
            client_event_id="stage-evaluation:attempt",
        ),
    )
    assert recorded.status_code == 201
    evaluation = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": session_id,
            "stage_attempt_id": stage_attempt["stage_attempt_id"],
        },
    )
    assert evaluation.status_code == 200
    assert evaluation.json()["passed"] is True
    assert evaluation.json()["weak_knowledge_point_source_ids"] == []
