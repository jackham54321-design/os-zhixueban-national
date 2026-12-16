from __future__ import annotations

import hashlib
import os
import re
import stat
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

DEFAULT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
APPROVED_QWEN_API_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
APPROVED_QWEN_API_HOST = "dashscope.aliyuncs.com"
APPROVED_QWEN_API_PATH = "/compatible-mode/v1"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
EXPECTED_ALEMBIC_REVISION = "b9d4e5f6a7c8"
EXPECTED_PRODUCTION_DATABASE_CLUSTER = "os-agent-production-lhins-fkzfrlxk"
DEFAULT_BEGINNER_STAGE_SOURCE_IDS = [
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
DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS = list(DEFAULT_BEGINNER_STAGE_SOURCE_IDS)
DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS = [
    "STG-01-2",
    "STG-02-2",
    "STG-03-2",
    "STG-04-2",
    "STG-05-2",
    "STG-06-2",
    "STG-07-2",
    "STG-08-2",
]
STAGE_SOURCE_ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,63}$")


def approved_qwen_api_base(value: str) -> str | None:
    """Return the normalized approved endpoint without reflecting unsafe input."""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != APPROVED_QWEN_API_HOST
        or port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path.rstrip("/") != APPROVED_QWEN_API_PATH
        or parsed.query
        or parsed.fragment
    ):
        return None
    return APPROVED_QWEN_API_BASE


def valid_qwen_api_key(value: str) -> bool:
    """Accept documented Qwen key families without reflecting the credential."""
    return (
        value.startswith("sk-")
        and len(value) > len("sk-")
        and not any(character.isspace() for character in value)
    )


def _read_secret_file(path: Path | None, *, require_owner_only: bool) -> str:
    if path is None:
        return ""
    try:
        if not hasattr(os, "O_NOFOLLOW"):
            return ""
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 16 * 1024:
                return ""
            if require_owner_only and (metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
                return ""
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(16 * 1024 + 1)
            return data.decode("utf-8").strip() if len(data) <= 16 * 1024 else ""
        finally:
            os.close(fd)
    except (OSError, UnicodeDecodeError):
        return ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OS_AGENT_",
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "development"
    course_library_dir: Path | None = None
    database_url: str = "postgresql+psycopg:///os_agent_dev"
    identity_database_url: str | None = None
    release_database_url: str | None = None
    release_prepare_database_url: str | None = None
    admin_database_url: str | None = None
    privacy_database_url: str | None = None
    content_admin_database_url: str | None = None
    content_review_database_url: str | None = None
    content_approval_database_url: str | None = None
    maintenance_database_url: str | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    content_workbook: Path | None = None
    content_assets: Path | None = None
    content_asset_roots: list[Path] = Field(default_factory=list)
    auth_token_pepper: SecretStr | None = None
    auth_token_pepper_file: Path | None = None
    pilot_consent_version: str = "pilot-consent-v1"
    pilot_consent_document_file: Path | None = None
    pilot_consent_policy_sha256: str = ""
    learning_notice_only: bool = False
    learning_notice_file: Path | None = None
    learning_notice_sha256: str = ""
    self_registration_closed: bool = False
    beginner_stage_source_ids: list[str] = Field(
        default_factory=lambda: list(DEFAULT_BEGINNER_STAGE_SOURCE_IDS)
    )
    final_review_stage_source_ids: list[str] = Field(
        default_factory=lambda: list(DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS)
    )
    final_review_anchor_stage_source_ids: list[str] = Field(
        default_factory=lambda: list(DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS)
    )
    exam_408_stage_source_ids: list[str] = Field(default_factory=list)
    school_final_local_bank_enabled: bool = False
    # Independent published bank; never enables the shared legacy final pool.
    school_final_bank_enabled: bool = False
    school_final_course_id: str | None = None
    school_final_bank_sha256: str | None = None
    # Student topic marks remain available when teacher disclosure is closed.
    school_final_topic_progress_enabled: bool = False
    teacher_final_progress_enabled: bool = False
    student_roster_required: bool = False
    teacher_final_progress_policy_sha256: str = ""
    pilot_withdrawal_journal_file: Path | None = None
    pilot_withdrawal_journal_key_file: Path | None = None
    pilot_withdrawal_cos_config_file: Path | None = None
    teacher_final_progress_notice_approved: bool = False
    api_rate_limit_per_minute: int = Field(default=60, ge=1, le=10_000)

    auth_code_ttl_minutes: int = Field(default=15, ge=5, le=60)
    auth_login_token_hours: int = Field(default=12, ge=1, le=72)
    auth_login_scope: str = "login_session"
    auth_smtp_host: str = "smtp.qq.com"
    auth_smtp_port: int = Field(default=465, ge=1, le=65535)
    auth_smtp_user: str = ""
    auth_smtp_auth_file: Path | None = None

    model_provider: str = "disabled"
    model_api_base: str = ""
    model_api_key: SecretStr | None = None
    model_api_key_file: Path | None = None
    model_base_model: str = ""
    model_fast_model: str = ""
    model_strong_model: str = ""
    model_max_completion_tokens: int = Field(default=4096, ge=128, le=65536)
    model_thinking_budget_tokens: int = Field(default=2048, ge=1, le=32768)
    model_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    global_qa_enabled: bool = False
    global_qa_allowed_user_ids: list[str] = Field(default_factory=list)
    # Positive values enable enrolled students and cap all course-agent reservations.
    # Zero retains the original allowlist-only policy.
    global_qa_student_site_budget_yuan: int = Field(default=0, ge=0, le=2000)
    # Official DeepSeek is opt-in. Images, memory and other modules stay on Bailian.
    # "off" uses the official model with thinking off. "disabled" keeps it off that route.
    global_qa_official_reading: Literal["disabled", "off", "low", "high"] = "disabled"
    global_qa_auto_clarify: bool = False
    global_qa_background_memory: bool = False
    global_qa_official_complex: Literal["disabled", "low", "high"] = "disabled"
    global_qa_official_key_file: Path | None = None
    global_qa_fast_model: str = "qwen3.8-flash"
    global_qa_strong_model: str = "deepseek-v4.1-flash-1017"
    global_qa_max_output_tokens: int = Field(default=8192, ge=128, le=16384)
    global_qa_daily_request_limit: int = Field(default=100, ge=0, le=1000)
    global_qa_daily_budget_yuan: float = Field(default=0, ge=0, le=10000)
    global_qa_memory_journal_file: Path | None = None
    # Opt-in local retrieval. Missing configuration fails the ask route closed;
    # other account and privacy routes remain available.
    global_qa_retrieval_mode: Literal["legacy", "hybrid"] = "legacy"
    # Experimental until student-facing follow-up quality is independently validated.
    global_qa_contextual_followup_enabled: bool = False
    # Reviewed relationship evidence is opt-in; ordinary RAG selection stays unchanged.
    global_qa_graph_enabled: bool = False
    global_qa_retrieval_model_dir: Path | None = None
    global_qa_retrieval_model_kind: Literal[
        "bge-small-zh-v1.5", "qwen3-embedding-0.6b", "bge-small-zh-v1.5-onnx"
    ] = "bge-small-zh-v1.5"
    global_qa_retrieval_device: Literal["cpu", "mps", "cuda"] = "cpu"
    global_qa_retrieval_min_similarity: float | None = Field(default=None, ge=-1, le=1)
    global_qa_retrieval_index_file: Path | None = None
    global_qa_retrieval_index_sha256: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$",
    )
    exam_feedback_enabled: bool = False
    exam_feedback_daily_limit: int = Field(default=20, ge=0, le=1000)

    @field_validator(
        "content_workbook",
        "content_assets",
        "auth_token_pepper_file",
        "model_api_key_file",
        "pilot_consent_document_file",
        "learning_notice_file",
        "auth_smtp_auth_file",
        mode="after",
    )
    @classmethod
    def resolve_content_path(cls, value: Path | None) -> Path | None:
        if value is None or value.is_absolute():
            return value
        return (DEFAULT_ENV_FILE.parent / value).resolve()

    @field_validator("content_asset_roots", mode="after")
    @classmethod
    def resolve_content_asset_roots(cls, value: list[Path]) -> list[Path]:
        resolved = [
            path if path.is_absolute() else (DEFAULT_ENV_FILE.parent / path).resolve()
            for path in value
        ]
        return list(dict.fromkeys(resolved))

    @field_validator(
        "beginner_stage_source_ids",
        "final_review_stage_source_ids",
        "final_review_anchor_stage_source_ids",
        mode="after",
    )
    @classmethod
    def validate_stage_source_ids(cls, value: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(item.strip() for item in value))
        if not normalized or any(
            not STAGE_SOURCE_ID_PATTERN.fullmatch(item) for item in normalized
        ):
            raise ValueError("stage source IDs must be non-empty safe IDs")
        return normalized

    @field_validator("exam_408_stage_source_ids", mode="after")
    @classmethod
    def validate_optional_stage_source_ids(cls, value: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(item.strip() for item in value if item.strip()))
        if any(not STAGE_SOURCE_ID_PATTERN.fullmatch(item) for item in normalized):
            raise ValueError("stage source IDs must be non-empty safe IDs")
        return normalized

    @model_validator(mode="after")
    def validate_final_review_scope(self) -> Self:
        if self.school_final_local_bank_enabled and self.environment not in {"development", "test"}:
            raise ValueError("school final local bank is restricted to development/test")
        if self.school_final_course_id is not None:
            from uuid import UUID

            try:
                if str(UUID(self.school_final_course_id)) != self.school_final_course_id:
                    raise ValueError("noncanonical UUID")
            except ValueError as error:
                raise ValueError("school final course binding must be a canonical UUID") from error
        if self.school_final_bank_enabled and (
            self.school_final_course_id is None
            or self.school_final_bank_sha256 is None
            or not SHA256_PATTERN.fullmatch(self.school_final_bank_sha256)
        ):
            raise ValueError("school final release requires an explicit course and bank digest")
        if not set(self.final_review_anchor_stage_source_ids).issubset(
            self.final_review_stage_source_ids
        ):
            raise ValueError("final review anchor stages must be inside its scope")
        if self.environment == "production" and self.exam_408_stage_source_ids:
            raise ValueError(
                "production exam 408 stage scope must be derived from released content"
            )
        return self

    def global_qa_may_dispatch(self, user_id: str) -> bool:
        """Coarse dispatch gate only. Course and identity checks still apply."""
        return self.global_qa_enabled and (
            self.global_qa_student_site_budget_yuan > 0
            or user_id in self.global_qa_allowed_user_ids
        )

    @property
    def direct_tutor_enabled(self) -> bool:
        return self.global_qa_enabled and (
            self.global_qa_official_reading != "disabled"
            or self.global_qa_official_complex != "disabled"
        )

    def official_tutor_secret(self) -> SecretStr | None:
        path = self.global_qa_official_key_file
        if not path or not path.is_absolute():
            return None
        value = _read_secret_file(path, require_owner_only=True)
        if not value or value == self.resolved_model_api_key:
            return None
        return SecretStr(value)

    @property
    def model_ready(self) -> bool:
        if (
            self.model_provider != "qwen"
            or approved_qwen_api_base(self.model_api_base) is None
            or (self.direct_tutor_enabled and not self.official_tutor_secret())
            or (self.environment == "production" and self.model_api_key is not None)
        ):
            return False
        api_key = self.resolved_model_api_key
        return bool(
            valid_qwen_api_key(api_key)
            and self.model_base_model
            and self.model_fast_model
            and self.model_strong_model
        )

    @property
    def resolved_model_api_key(self) -> str:
        if self.model_api_key_file:
            return _read_secret_file(
                self.model_api_key_file,
                require_owner_only=self.environment == "production",
            )
        if self.environment == "production":
            return ""
        if self.model_api_key and self.model_api_key.get_secret_value():
            return self.model_api_key.get_secret_value()
        return ""

    @property
    def resolved_auth_token_pepper(self) -> str:
        if self.auth_token_pepper_file:
            return _read_secret_file(
                self.auth_token_pepper_file,
                require_owner_only=self.environment == "production",
            )
        if self.environment == "production":
            return ""
        if self.auth_token_pepper:
            return self.auth_token_pepper.get_secret_value()
        return ""

    @property
    def resolved_auth_smtp_auth(self) -> str:
        if self.auth_smtp_auth_file:
            return _read_secret_file(
                self.auth_smtp_auth_file,
                require_owner_only=self.environment == "production",
            )
        return ""

    @property
    def resolved_pilot_consent_document(self) -> str:
        if self.pilot_consent_document_file:
            try:
                payload = self.pilot_consent_document_file.read_bytes()
            except OSError:
                return ""
            if len(payload) > 128 * 1024:
                return ""
            try:
                return payload.decode("utf-8")
            except UnicodeDecodeError:
                return ""
        return ""

    @property
    def pilot_consent_document_sha256(self) -> str:
        document = self.resolved_pilot_consent_document
        if not document:
            return ""
        return hashlib.sha256(document.encode("utf-8")).hexdigest()

    @property
    def security_ready(self) -> bool:
        return (
            not (self.environment == "production" and self.auth_token_pepper is not None)
            and len(self.resolved_auth_token_pepper) >= 32
            and bool(SHA256_PATTERN.fullmatch(self.pilot_consent_policy_sha256))
            and self.pilot_consent_document_sha256 == self.pilot_consent_policy_sha256
            and bool(self.pilot_consent_version.strip())
        )

    @property
    def database_kind(self) -> str:
        return self.database_url.split(":", maxsplit=1)[0]


def privileged_database_url(settings: Settings, purpose: str) -> str:
    field_by_purpose = {
        "identity": "identity_database_url",
        "release": "release_database_url",
        "release_prepare": "release_prepare_database_url",
        "admin": "admin_database_url",
        "privacy": "privacy_database_url",
        "content_admin": "content_admin_database_url",
        "content_review": "content_review_database_url",
        "content_approval": "content_approval_database_url",
        "maintenance": "maintenance_database_url",
    }
    try:
        field_name = field_by_purpose[purpose]
    except KeyError as error:
        raise ValueError("unsupported privileged database purpose") from error
    configured = getattr(settings, field_name)
    if settings.environment == "production" and not configured:
        raise ValueError(f"{purpose} database URL is required in production")
    resolved = configured or settings.database_url
    try:
        runtime_url = make_url(settings.database_url)
        parsed = make_url(resolved)
    except Exception as error:
        raise ValueError(f"{purpose} database URL is invalid") from error
    if parsed.password is not None:
        raise ValueError(f"{purpose} database URL must not contain a password")
    if settings.environment == "production":
        expected_user = {
            "identity": "os_agent_identity",
            "release": "os_agent_release",
            "release_prepare": "os_agent_release_prepare",
            "admin": "os_agent_provision",
            "privacy": "os_agent_privacy",
            "content_admin": "os_agent_content",
            "content_review": "os_agent_content_review",
            "content_approval": "os_agent_content_approval",
            "maintenance": "os_agent_maintenance",
        }[purpose]
        if runtime_url.get_backend_name() != "postgresql":
            raise ValueError("production runtime database must use PostgreSQL")
        if runtime_url.username != "os_agent_runtime":
            raise ValueError("production runtime database must use os_agent_runtime")
        if runtime_url.password is not None:
            raise ValueError("production runtime database URL must not contain a password")
        if parsed.get_backend_name() != "postgresql":
            raise ValueError(f"{purpose} database URL must use PostgreSQL in production")
        if parsed.username != expected_user:
            raise ValueError(f"{purpose} database URL must use {expected_user}")
        runtime_target = (
            runtime_url.host,
            runtime_url.port,
            runtime_url.database,
        )
        privileged_target = (parsed.host, parsed.port, parsed.database)
        if privileged_target != runtime_target:
            raise ValueError(f"{purpose} database URL must target the runtime database")
    return resolved


@lru_cache
def get_settings() -> Settings:
    return Settings()
