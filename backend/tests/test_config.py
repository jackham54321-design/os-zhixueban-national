import hashlib
from pathlib import Path

import pytest
from pydantic import SecretStr

from os_agent_system.core.config import (
    DEFAULT_BEGINNER_STAGE_SOURCE_IDS,
    DEFAULT_ENV_FILE,
    DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS,
    DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS,
    Settings,
    privileged_database_url,
)


def test_relative_content_paths_are_resolved_from_backend_env_directory() -> None:
    settings = Settings(
        model_provider="disabled",
        content_workbook=Path("../fixtures/content.xlsx"),
        content_assets=Path("../fixtures/assets"),
        content_asset_roots=[
            Path("../fixtures/assets"),
            Path("../fixtures/wangdao-assets"),
        ],
    )

    assert settings.content_workbook == (
        DEFAULT_ENV_FILE.parent / "../fixtures/content.xlsx"
    ).resolve()
    assert settings.content_assets == (DEFAULT_ENV_FILE.parent / "../fixtures/assets").resolve()
    assert settings.content_asset_roots == [
        (DEFAULT_ENV_FILE.parent / "../fixtures/assets").resolve(),
        (DEFAULT_ENV_FILE.parent / "../fixtures/wangdao-assets").resolve(),
    ]


def test_learning_path_scopes_have_safe_independent_defaults() -> None:
    settings = Settings(_env_file=None, model_provider="disabled")

    assert settings.beginner_stage_source_ids == DEFAULT_BEGINNER_STAGE_SOURCE_IDS
    assert settings.beginner_stage_source_ids == [
        "STG-01-1",
        "STG-01-2",
        "STG-01-3",
        "STG-02-1",
        "STG-02-2",
        "STG-03-2",
        "STG-03-3",
        "STG-04-1",
        "STG-04-2",
        "STG-04-3",
        "STG-05-1",
        "STG-05-2",
        "STG-05-3",
        "STG-06-1",
        "STG-06-2",
        "STG-07-1",
        "STG-07-2",
        "STG-07-3",
        "STG-08-1",
        "STG-08-2",
        "STG-08-3",
    ]
    assert settings.final_review_stage_source_ids == (
        DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS
    )
    assert settings.final_review_stage_source_ids == (
        DEFAULT_BEGINNER_STAGE_SOURCE_IDS
    )
    assert settings.final_review_anchor_stage_source_ids == (
        DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS
    )
    assert settings.final_review_anchor_stage_source_ids == [
        "STG-01-2",
        "STG-02-2",
        "STG-03-2",
        "STG-04-2",
        "STG-05-2",
        "STG-06-2",
        "STG-07-2",
        "STG-08-2",
    ]
    assert settings.exam_408_stage_source_ids == []

    with pytest.raises(ValueError, match="stage source IDs"):
        Settings(
            _env_file=None,
            model_provider="disabled",
            beginner_stage_source_ids=[],
        )
    with pytest.raises(ValueError, match="stage source IDs"):
        Settings(
            _env_file=None,
            model_provider="disabled",
            beginner_stage_source_ids=["../outside"],
        )
    with pytest.raises(ValueError, match="stage source IDs"):
        Settings(
            _env_file=None,
            model_provider="disabled",
            final_review_stage_source_ids=[],
        )
    with pytest.raises(ValueError, match="stage source IDs"):
        Settings(
            _env_file=None,
            model_provider="disabled",
            final_review_anchor_stage_source_ids=[],
        )
    with pytest.raises(ValueError, match="anchor stages must be inside"):
        Settings(
            _env_file=None,
            model_provider="disabled",
            final_review_stage_source_ids=["STG-01-1"],
            final_review_anchor_stage_source_ids=["STG-02-1"],
        )


def test_production_rejects_exam_408_stage_scope_override() -> None:
    with pytest.raises(ValueError, match="derived from released content"):
        Settings(
            _env_file=None,
            environment="production",
            model_provider="disabled",
            exam_408_stage_source_ids=["WD408-STG-01-00"],
        )


def test_production_security_can_load_auth_pepper_from_credential_file(
    tmp_path: Path,
) -> None:
    credential = tmp_path / "auth_token_pepper"
    credential.write_text(
        "production-test-pepper-0123456789abcdef0123456789abcdef\n",
        encoding="utf-8",
    )
    credential.chmod(0o600)
    consent_document = tmp_path / "pilot-consent-v1.md"
    consent_document.write_text("# 测试知情同意\n", encoding="utf-8")
    consent_sha256 = hashlib.sha256(consent_document.read_bytes()).hexdigest()
    settings = Settings(
        _env_file=None,
        environment="production",
        model_provider="disabled",
        auth_token_pepper_file=credential,
        pilot_consent_document_file=consent_document,
        pilot_consent_policy_sha256=consent_sha256,
    )

    assert settings.security_ready is True

    consent_document.write_text("# 已被修改\n", encoding="utf-8")
    assert settings.security_ready is False


def test_production_rejects_inline_secrets_and_insecure_secret_files(
    tmp_path: Path,
) -> None:
    consent_document = tmp_path / "pilot-consent-v1.md"
    consent_document.write_text("# 测试知情同意\n", encoding="utf-8")
    consent_sha256 = hashlib.sha256(consent_document.read_bytes()).hexdigest()
    insecure_pepper = tmp_path / "insecure-pepper"
    insecure_pepper.write_text("p" * 64, encoding="utf-8")
    insecure_pepper.chmod(0o644)

    inline = Settings(
        _env_file=None,
        environment="production",
        auth_token_pepper=SecretStr("p" * 64),
        pilot_consent_document_file=consent_document,
        pilot_consent_policy_sha256=consent_sha256,
    )
    insecure_file = Settings(
        _env_file=None,
        environment="production",
        auth_token_pepper_file=insecure_pepper,
        pilot_consent_document_file=consent_document,
        pilot_consent_policy_sha256=consent_sha256,
    )

    assert inline.resolved_auth_token_pepper == ""
    assert inline.security_ready is False
    assert insecure_file.resolved_auth_token_pepper == ""
    assert insecure_file.security_ready is False


def test_production_model_key_requires_an_owner_only_regular_file(
    tmp_path: Path,
) -> None:
    key_file = tmp_path / "qwen-production-key"
    key_file.write_text("sk-production-fixture", encoding="utf-8")
    key_file.chmod(0o644)
    settings = Settings(
        _env_file=None,
        environment="production",
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key_file=key_file,
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
    )

    assert settings.model_ready is False
    key_file.chmod(0o600)
    assert settings.model_ready is True


@pytest.mark.parametrize(
    ("purpose", "field_name", "expected_user"),
    [
        ("release", "release_database_url", "os_agent_release"),
        ("admin", "admin_database_url", "os_agent_provision"),
        ("privacy", "privacy_database_url", "os_agent_privacy"),
        ("content_admin", "content_admin_database_url", "os_agent_content"),
        ("content_review", "content_review_database_url", "os_agent_content_review"),
        ("content_approval", "content_approval_database_url", "os_agent_content_approval"),
        ("maintenance", "maintenance_database_url", "os_agent_maintenance"),
    ],
)
def test_production_privileged_database_roles_are_explicit(
    purpose: str,
    field_name: str,
    expected_user: str,
) -> None:
    settings = Settings(
        environment="production",
        database_url="postgresql://os_agent_runtime@127.0.0.1/os_agent",
    )
    with pytest.raises(ValueError, match="database URL is required"):
        privileged_database_url(settings, purpose)

    configured = settings.model_copy(
        update={
            field_name: (
                f"postgresql://{expected_user}@127.0.0.1/os_agent"
            )
        }
    )
    assert expected_user in privileged_database_url(configured, purpose)


def test_privileged_database_urls_reject_embedded_passwords() -> None:
    settings = Settings(
        release_database_url="postgresql://release:secret@127.0.0.1/os_agent"
    )

    with pytest.raises(ValueError, match="must not contain a password"):
        privileged_database_url(settings, "release")


def test_production_privileged_database_roles_reject_alias_and_target_drift() -> None:
    runtime = "postgresql://os_agent_runtime@db.internal/os_agent"
    same_role = Settings(
        environment="production",
        database_url=runtime,
        release_database_url=runtime,
    )
    with pytest.raises(ValueError, match="must use os_agent_release"):
        privileged_database_url(same_role, "release")

    other_target = Settings(
        environment="production",
        database_url=runtime,
        release_database_url=(
            "postgresql://os_agent_release@other.internal/os_agent"
        ),
    )
    with pytest.raises(ValueError, match="must target the runtime database"):
        privileged_database_url(other_target, "release")

    sqlite_alias = Settings(
        environment="production",
        database_url=runtime,
        release_database_url="sqlite+pysqlite:///release.db",
    )
    with pytest.raises(ValueError, match="must use PostgreSQL"):
        privileged_database_url(sqlite_alias, "release")
