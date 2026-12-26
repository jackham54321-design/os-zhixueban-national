from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Base, Database
from os_agent_system.identity_main import create_identity_app
from os_agent_system.main import create_runtime_app


def _settings(database: Database, tmp_path: Path) -> Settings:
    consent = tmp_path / "consent.md"
    consent.write_text("identity route isolation", encoding="utf-8")
    import hashlib

    digest = hashlib.sha256(consent.read_bytes()).hexdigest()
    return Settings(
        environment="test",
        database_url=str(database.engine.url),
        identity_database_url=str(database.engine.url),
        auth_token_pepper=SecretStr("i" * 32),
        pilot_consent_document_file=consent,
        pilot_consent_policy_sha256=digest,
        beginner_stage_source_ids=["STG-01-1"],
        final_review_stage_source_ids=["STG-01-1"],
        final_review_anchor_stage_source_ids=["STG-01-1"],
    )


def test_runtime_and_identity_apps_have_disjoint_route_surfaces(tmp_path: Path) -> None:
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'identity-app.db'}")
    Base.metadata.create_all(database.engine)
    settings = _settings(database, tmp_path)
    try:
        with TestClient(
            create_runtime_app(settings=settings, database=database)
        ) as runtime_client:
            assert runtime_client.get("/api/v1/auth/session").status_code == 404
            assert runtime_client.get("/api/v1/learning/overview").status_code != 404

        identity_database = Database(str(database.engine.url))
        with TestClient(
            create_identity_app(settings=settings, database=identity_database)
        ) as identity_client:
            assert identity_client.get("/api/v1/auth/session").status_code != 404
            assert identity_client.get("/api/v1/learning/overview").status_code == 404
            assert identity_client.get("/api/v1/pilot/status").status_code == 404
            attestation = identity_client.get(
                "/internal/deployment-attestation"
            )
            assert attestation.status_code == 200
            payload = attestation.json()
            assert payload["schema_version"] == (
                "os-agent-identity-attestation-v1"
            )
            assert payload["process_id"] > 0
            assert payload["startup_package_sha256"] == payload[
                "current_disk_package_sha256"
            ]
    finally:
        database.engine.dispose()
