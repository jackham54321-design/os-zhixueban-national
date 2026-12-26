from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.content.release_policy import (
    content_redistribution_rights_verified,
)
from os_agent_system.modules.release.signing import (
    verify_release_authorization_signature,
)

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PRODUCTION_INSTANCE_ID = "lhins-fkzfrlxk"
PRODUCTION_ORIGIN = "https://os.uplinkwolf.cn"
PRODUCTION_APPLICATION_PATH = "/"
REQUIRED_RELEASE_GATES = (
    "consent_policy",
    "authentication_rbac",
    "production_qwen_models",
    "database_migration",
    "backup_restore",
    "server_access_hardening",
    "tls_renewal",
    "monitoring_alert_delivery",
    "teacher_preview_acceptance",
    "root_site_regression",
    "student_pilot_authorization",
)
FORMAL_RELEASE_CONTRACT = "formal_production_v1"
FORMAL_RELEASE_GATES = tuple(
    "monitoring_readiness" if name == "monitoring_alert_delivery" else name
    for name in REQUIRED_RELEASE_GATES
    if name != "student_pilot_authorization"
)
POST_RELEASE_MONITORING_RELEASE_PREFIX = "os-agent-three-paths-20260906-"
POST_RELEASE_MONITORING_DATE = "2026-09-06"
GATE_MAX_AGE = {
    "owner_content_acceptance": timedelta(days=7),
    "consent_policy": timedelta(days=30),
    "authentication_rbac": timedelta(days=7),
    "production_qwen_models": timedelta(days=7),
    "database_migration": timedelta(hours=24),
    "backup_restore": timedelta(days=7),
    "server_access_hardening": timedelta(days=7),
    "tls_renewal": timedelta(days=7),
    "monitoring_alert_delivery": timedelta(days=7),
    "monitoring_readiness": timedelta(hours=24),
    "teacher_preview_acceptance": timedelta(days=7),
    "root_site_regression": timedelta(hours=24),
    "student_pilot_authorization": timedelta(hours=24),
}
GATE_REQUIRED_CHECKS = {
    "owner_content_acceptance": (
        "owner_identity_authenticated",
        "content_preview_completed",
        "runtime_grading_accepted",
        "blueprint_constraints_accepted",
        "teacher_pending_disclosed",
        "acceptance_signed",
    ),
    "consent_policy": (
        "final_document_complete",
        "document_sha256_bound",
        "backup_retention_disclosed",
        "withdrawal_channel_verified",
        "collection_not_started_before_finalization",
    ),
    "authentication_rbac": (
        "production_pepper_file",
        "student_scope_enforced",
        "teacher_scope_enforced",
        "release_actor_non_login",
        "revocation_test_passed",
        "unauthorized_access_test_passed",
    ),
    "production_qwen_models": (
        "dedicated_production_key",
        "configured_model_roles_verified",
        "purpose_routing_verified",
        "production_qa_smoke",
        "telemetry_and_budget_reviewed",
        "no_secret_in_receipt",
    ),
    "database_migration": (
        "target_identity_verified",
        "alembic_head",
        "least_privilege_audit",
        "production_readiness_200",
    ),
    "backup_restore": (
        "standard_cos_private",
        "versioning_enabled",
        "sse_aes256",
        "lifecycle_35_plus_7",
        "backup_upload_verified",
        "isolated_restore_verified",
        "privacy_tombstones_reconciled",
        "rpo_met",
        "rto_met",
    ),
    "server_access_hardening": (
        "non_root_ops_login",
        "root_login_restricted",
        "port_8888_restricted",
        "host_security_online",
        "host_security_alerts_triaged",
        "firewall_rules_reviewed",
    ),
    "tls_renewal": (
        "single_renewal_controller",
        "certificate_matches_origin",
        "renewal_dry_run",
        "nginx_deploy_hook",
        "expiry_thresholds_configured",
    ),
    "monitoring_alert_delivery": (
        "cpu_alert_delivered",
        "memory_alert_delivered",
        "disk_alert_delivered",
        "service_alert_delivered",
        "backup_alert_delivered",
        "tls_alert_delivered",
        "deletion_sla_alert_delivered",
    ),
    "monitoring_readiness": (
        "scheduler_enabled",
        "service_backup_tls_deletion_probes_healthy",
        "cloud_resource_rules_enabled",
        "notification_routes_configured",
        "monitoring_kept_enabled",
    ),
    "teacher_preview_acceptance": (
        "teacher_identity_authenticated",
        "content_preview_completed",
        "runtime_grading_accepted",
        "blueprint_constraints_accepted",
        "acceptance_signed",
    ),
    "root_site_regression": (
        "legacy_origin_200",
        "dedicated_origin_200",
        "api_ready_200",
        "browser_console_clean",
        "tls_valid",
    ),
    "student_pilot_authorization": (
        "participant_scope_approved",
        "adult_eligibility_confirmed",
        "individual_consent_collected",
        "exit_channel_shared",
        "pilot_window_approved",
        "incident_contact_assigned",
    ),
}
MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
REQUIRED_DEPLOYMENT_COMPONENTS = (
    "backend_package",
    "backend_runtime",
    "frontend_dist",
    "frontend_lock",
    "reverse_proxy",
    "service_units",
    "database_privileges",
    "consent_document",
    "content_workbook",
    "content_assets",
    "teacher_approval",
)
COURSE_CURRENT_RECOVERY_COMPONENTS = (
    "maintenance_page", "recovery_database_dump", "recovery_backend_wheel",
    "recovery_source_archive", "recovery_previous_workbook", "recovery_previous_assets",
    "recovery_qa_ledger", "recovery_non_secret_env",
)
TARGET_NGINX_CHECKS = (
    "dedicated_https_server",
    "https_tls_listener",
    "https_certificates",
    "static_root_matches_dist",
    "spa_fallback",
    "api_proxy_same_server",
    "identity_auth_proxy_isolated",
    "identity_admin_proxy_isolated",
    "dedicated_http_redirect",
)
TARGET_ENVIRONMENT_CHECKS = (
    "required_keys",
    "no_inline_secrets",
    "production_mode",
    "runtime_database",
    "identity_database",
    "cors_origin",
    "workbook_path",
    "assets_path",
    "asset_roots_shape",
    "asset_roots_exact",
    "exam_408_scope_derived",
    "consent_path",
    "consent_digest_shape",
    "model_provider",
    "model_api_base",
    "base_model",
    "fast_model",
    "strong_model",
)
TARGET_RUNTIME_PACKAGE_CHECKS = (
    "live_process_attestation",
    "package_digest",
    "package_file_count",
    "startup_package_digest",
    "startup_package_file_count",
    "current_disk_package_digest",
    "current_disk_package_file_count",
    "within_application_venv",
    "import_origin",
    "startup_import_origin",
)


@dataclass(frozen=True)
class ReleaseAuthorizationBlocker:
    code: str
    message: str


class ReleaseAuthorizationBlocked(RuntimeError):
    def __init__(self, blockers: list[ReleaseAuthorizationBlocker]) -> None:
        super().__init__("production release is not authorized")
        self.blockers = blockers


@dataclass(frozen=True)
class ReleaseAuthorizationEvidence:
    release_id: str
    course_id: str
    publisher_user_id: str
    operation: str | None
    path_type: str | None
    reason: str | None
    approved_by: str
    approved_at: datetime
    expires_at: datetime
    authorization_file_sha256: str


def _load_authorization(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        file_lstat = path.lstat()
    except OSError as error:
        raise ReleaseAuthorizationBlocked(
            [ReleaseAuthorizationBlocker("release_authorization_unreadable", str(error))]
        ) from error
    if (
        stat.S_ISLNK(file_lstat.st_mode)
        or not stat.S_ISREG(file_lstat.st_mode)
        or file_lstat.st_mode & 0o022
    ):
        raise ReleaseAuthorizationBlocked(
            [
                ReleaseAuthorizationBlocker(
                    "release_authorization_permissions",
                    "release authorization must be a non-writable regular file",
                )
            ]
        )
    if file_lstat.st_size > 256 * 1024:
        raise ReleaseAuthorizationBlocked(
            [
                ReleaseAuthorizationBlocker(
                    "release_authorization_too_large",
                    "release authorization must not exceed 256 KiB",
                )
            ]
        )
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened_stat = os.fstat(handle.fileno())
            if (
                opened_stat.st_dev != file_lstat.st_dev
                or opened_stat.st_ino != file_lstat.st_ino
            ):
                raise OSError("authorization file changed during open")
            raw = handle.read(256 * 1024 + 1)
    except OSError as error:
        raise ReleaseAuthorizationBlocked(
            [ReleaseAuthorizationBlocker("release_authorization_unreadable", str(error))]
        ) from error
    if len(raw) > 256 * 1024:
        raise ReleaseAuthorizationBlocked(
            [
                ReleaseAuthorizationBlocker(
                    "release_authorization_too_large",
                    "release authorization must not exceed 256 KiB",
                )
            ]
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ReleaseAuthorizationBlocked(
            [ReleaseAuthorizationBlocker("release_authorization_invalid", str(error))]
        ) from error
    if not isinstance(payload, dict):
        raise ReleaseAuthorizationBlocked(
            [
                ReleaseAuthorizationBlocker(
                    "release_authorization_invalid",
                    "release authorization must be a JSON object",
                )
            ]
        )
    return payload, raw


def _mapping(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return value


def _string(value: object) -> str:
    return str(value or "").strip()


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _aware_datetime(value: object, field: str) -> datetime:
    rendered = _string(value)
    try:
        parsed = datetime.fromisoformat(rendered.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO-8601 datetime") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(UTC)


def _content_blockers(
    payload: dict[str, Any],
    version: ContentVersion,
    *,
    require_redistribution_rights: bool = True,
) -> list[ReleaseAuthorizationBlocker]:
    content = _mapping(payload.get("content"))
    expected = {
        "content_version_id": version.id,
        "label": version.label,
        "workbook_sha256": version.workbook_sha256,
        "assets_sha256": version.assets_sha256,
    }
    blockers: list[ReleaseAuthorizationBlocker] = []
    for field, expected_value in expected.items():
        if _string(content.get(field)) != expected_value:
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_content_mismatch",
                    f"content.{field} does not match the staged content version",
                )
            )
    if (
        require_redistribution_rights
        and not content_redistribution_rights_verified(version)
    ):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "content_redistribution_rights_unverified",
                "Wangdao content redistribution rights are not verified",
            )
        )
    return blockers


def _target_blockers(payload: dict[str, Any]) -> list[ReleaseAuthorizationBlocker]:
    target = _mapping(payload.get("deployment_target"))
    expected = {
        "instance_id": PRODUCTION_INSTANCE_ID,
        "public_origin": PRODUCTION_ORIGIN,
        "application_path": PRODUCTION_APPLICATION_PATH,
    }
    return [
        ReleaseAuthorizationBlocker(
            "release_target_mismatch",
            f"deployment_target.{field} must be {expected_value}",
        )
        for field, expected_value in expected.items()
        if _string(target.get(field)) != expected_value
    ]


def _evidence_file_bytes(
    evidence_ref: str,
    expected_sha256: str,
    evidence_root: Path,
) -> tuple[bytes | None, str | None]:
    if not evidence_ref.startswith("file:/"):
        return None, "release_gate_evidence_invalid"
    raw_path = Path(evidence_ref.removeprefix("file:"))
    if not raw_path.is_absolute():
        return None, "release_gate_evidence_invalid"
    try:
        file_lstat = raw_path.lstat()
        resolved_root = evidence_root.resolve(strict=True)
        resolved_path = raw_path.resolve(strict=True)
    except OSError:
        return None, "release_gate_evidence_invalid"
    if (
        stat.S_ISLNK(file_lstat.st_mode)
        or not stat.S_ISREG(file_lstat.st_mode)
        or not resolved_path.is_relative_to(resolved_root)
        or file_lstat.st_size < 1
        or file_lstat.st_size > MAX_EVIDENCE_BYTES
        or file_lstat.st_mode & 0o022
    ):
        return None, "release_gate_evidence_invalid"
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(raw_path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened_stat = os.fstat(handle.fileno())
            if (
                opened_stat.st_dev != file_lstat.st_dev
                or opened_stat.st_ino != file_lstat.st_ino
                or opened_stat.st_size != file_lstat.st_size
            ):
                return None, "release_gate_evidence_invalid"
            raw = handle.read(MAX_EVIDENCE_BYTES + 1)
    except OSError:
        return None, "release_gate_evidence_invalid"
    if len(raw) != file_lstat.st_size or len(raw) > MAX_EVIDENCE_BYTES:
        return None, "release_gate_evidence_invalid"
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        return None, "release_gate_evidence_mismatch"
    return raw, None


def _evidence_file_error(
    evidence_ref: str,
    expected_sha256: str,
    evidence_root: Path,
) -> str | None:
    return _evidence_file_bytes(
        evidence_ref,
        expected_sha256,
        evidence_root,
    )[1]


def _current_qwen_source_verified(raw: bytes, verified_at: datetime) -> bool:
    """Bind current-model acceptance to real, hash-checked QA evidence."""
    try:
        source = _mapping(json.loads(raw))
        checked_at = _aware_datetime(source.get("verified_at_utc"), "model receipt time")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False
    results = source.get("question_results")
    if not isinstance(results, list) or not results:
        return False
    receipt_times = [checked_at]
    has_actual_call_time = False
    try:
        if "historical_actual_call_checked_at" in source:
            receipt_times.append(_aware_datetime(
                source["historical_actual_call_checked_at"], "actual model call time"
            ))
            has_actual_call_time = True
        for item in results:
            if isinstance(item, dict):
                for field in ("created_at", "updated_at"):
                    if field in item:
                        receipt_times.append(
                            _aware_datetime(item[field], "model question " + field)
                        )
                        if field == "created_at":
                            has_actual_call_time = True
        if "current_configuration_observed_at" in source:
            if not has_actual_call_time:
                return False
            receipt_times.append(_aware_datetime(
                source["current_configuration_observed_at"], "model configuration time"
            ))
    except ValueError:
        return False
    return (
        source.get("target") == "os.uplinkwolf.cn / VM-0-7-opencloudos"
        and source.get("model") == "qwen3.8-flash"
        and source.get("loaded_process_model_fields_verified") is True
        and source.get("health_ready") is True
        and all(-timedelta(minutes=5) <= verified_at - stamp <= timedelta(days=7)
                for stamp in receipt_times)
        and source.get("updated_config_fields") == [
            "OS_AGENT_MODEL_BASE_MODEL", "OS_AGENT_MODEL_FAST_MODEL",
            "OS_AGENT_MODEL_STRONG_MODEL",
        ]
        and isinstance(results, list)
        and bool(results)
        and all(
            isinstance(item, dict)
            and item.get("model") == "qwen3.8-flash"
            and item.get("state") == "completed"
            and item.get("result") == "answered"
            and "error" in item and item["error"] is None
            and type(item.get("provider_call_receipts")) is int
            and item["provider_call_receipts"] >= 1
            for item in results
        )
    )


def _monitoring_readiness_source_verified(raw: bytes, verified_at: datetime) -> bool:
    """Formal maintenance checks operation/configuration, not a new mail receipt."""
    try:
        source = _mapping(json.loads(raw))
        checked_at = _aware_datetime(source.get("checked_at"), "monitoring checked_at")
        scheduler = _mapping(source.get("scheduler"))
        last_run = _aware_datetime(scheduler.get("last_completed_at"), "monitoring last run")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False
    probes = _mapping(source.get("probes"))
    rules = source.get("cloud_resource_rules")
    routes = _mapping(source.get("notification_routes"))
    smtp = _mapping(routes.get("local_smtp"))
    cloud = _mapping(routes.get("cloud"))
    credential = _mapping(smtp.get("credential_metadata"))
    if not isinstance(rules, list) or len(rules) != 3:
        return False
    kinds = {_string(_mapping(rule).get("kind")) for rule in rules}
    return (
        type(source.get("schema_version")) is int
        and source.get("schema_version") == 1
        and source.get("source") == "os-agent-monitoring-readiness-source"
        and not _target_blockers({"deployment_target": source.get("deployment_target")})
        and -timedelta(minutes=1) <= verified_at - checked_at <= timedelta(minutes=15)
        and timedelta(0) <= checked_at - last_run <= timedelta(minutes=20)
        and scheduler.get("timer_enabled") is True
        and scheduler.get("timer_active") is True
        and scheduler.get("last_result") == "success"
        and type(scheduler.get("last_exit_status")) is int
        and scheduler.get("last_exit_status") == 0
        and set(probes) == {"service", "backup", "tls", "deletion_sla"}
        and all(_mapping(probe).get("healthy") is True for probe in probes.values())
        and kinds == {"cpu", "memory", "disk"}
        and all(
            _mapping(rule).get("enabled") is True
            and _mapping(rule).get("instance_id") == PRODUCTION_INSTANCE_ID
            and bool(_string(_mapping(rule).get("policy_id")))
            for rule in rules
        )
        and smtp.get("configured") is True
        and SHA256_PATTERN.fullmatch(_string(smtp.get("configuration_sha256"))) is not None
        and credential.get("regular_file") is True
        and type(credential.get("owner_uid")) is int
        and credential.get("owner_uid") == 0
        and credential.get("mode") == "0600"
        and type(credential.get("size_bytes")) is int
        and 0 < credential["size_bytes"] <= 4096
        and cloud.get("configured") is True
        and cloud.get("email_channel_enabled") is True
        and cloud.get("recipient_verified") is True
        and source.get("monitoring_disabled") is False
        and source.get("new_delivery_claimed") is False
    )


def _gate_evidence_semantics_error(
    evidence_ref: str,
    evidence_raw: bytes,
    *,
    gate_name: str,
    verified_at: datetime,
    evidence_root: Path,
    evaluated_at: datetime | None = None,
) -> str | None:
    try:
        payload = json.loads(evidence_raw)
        checked_at = _aware_datetime(
            _mapping(payload).get("checked_at"),
            "gate evidence checked_at",
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return "release_gate_evidence_semantics_invalid"
    evidence = _mapping(payload)
    checks = _mapping(evidence.get("checks"))
    attestation = _mapping(evidence.get("attestation"))
    supporting = attestation.get("supporting_evidence")
    supporting_valid = isinstance(supporting, list) and 1 <= len(supporting) <= 20
    supporting_refs: set[str] = set()
    current_qwen_source = False
    current_monitoring_source = False
    if isinstance(supporting, list) and supporting_valid:
        for item in supporting:
            binding = _mapping(item)
            reference = _string(binding.get("evidence_ref"))
            digest = _string(binding.get("evidence_sha256"))
            if (
                not reference
                or reference == evidence_ref
                or reference in supporting_refs
                or not SHA256_PATTERN.fullmatch(digest)
                or _evidence_file_error(reference, digest, evidence_root)
                is not None
            ):
                supporting_valid = False
                break
            supporting_refs.add(reference)
            if gate_name == "production_qwen_models":
                source_raw, source_error = _evidence_file_bytes(reference, digest, evidence_root)
                if source_error is None and source_raw is not None:
                    # A later gate review cannot extend the actual call's TTL.
                    # Release evaluation must reject evidence that expired
                    # after the review, even while the review itself is fresh.
                    current_qwen_source |= _current_qwen_source_verified(
                        source_raw, evaluated_at if evaluated_at is not None else verified_at,
                    )
            if gate_name == "monitoring_readiness":
                source_raw, source_error = _evidence_file_bytes(reference, digest, evidence_root)
                if source_error is None and source_raw is not None:
                    current_monitoring_source |= _monitoring_readiness_source_verified(
                        source_raw, verified_at,
                    )
    if (
        evidence.get("schema_version") != 2
        or evidence.get("source") != "os-agent-release-gate-attestation"
        or evidence.get("gate") != gate_name
        or evidence.get("status") != "passed"
        or attestation.get("boundary") != "trusted_release_approver_review"
        or not supporting_valid
        or _target_blockers(
            {"deployment_target": evidence.get("deployment_target")}
        )
        or abs((checked_at - verified_at).total_seconds()) > 1
        or not all(
            checks.get(check_name) is True
            for check_name in GATE_REQUIRED_CHECKS[gate_name]
        )
    ):
        return "release_gate_evidence_semantics_invalid"
    if gate_name == "production_qwen_models" and (
        evidence.get("model_configuration") != {
            "provider": "qwen", "base": "qwen3.8-flash",
            "fast": "qwen3.8-flash", "strong": "qwen3.8-flash",
        }
        or not current_qwen_source
    ):
        return "release_gate_evidence_semantics_invalid"
    if gate_name == "monitoring_readiness" and not current_monitoring_source:
        return "release_gate_evidence_semantics_invalid"
    return None


def _pending_teacher_release(payload: dict[str, Any]) -> bool:
    return _mapping(payload.get("authorization")).get("release_mode") == "teacher_pending_public"


def _formal_production_release(payload: dict[str, Any]) -> bool:
    return _mapping(payload.get("authorization")).get("release_contract") == FORMAL_RELEASE_CONTRACT


def _release_contract_blockers(payload: dict[str, Any]) -> list[ReleaseAuthorizationBlocker]:
    authorization = _mapping(payload.get("authorization"))
    # Absence means the historical signed contract. Never change its meaning.
    if "release_contract" not in authorization:
        return []
    if authorization["release_contract"] != FORMAL_RELEASE_CONTRACT:
        return [ReleaseAuthorizationBlocker(
            "release_contract_unsupported", "unsupported signed release contract",
        )]
    return []


def _required_deployment_components(payload: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        name for name in REQUIRED_DEPLOYMENT_COMPONENTS
        if name != "teacher_approval" or not _pending_teacher_release(payload)
    ) + (COURSE_CURRENT_RECOVERY_COMPONENTS if _course_current_positive(payload) else ())


def _course_current_positive(payload: dict[str, Any]) -> bool:
    authorization = _mapping(payload.get("authorization"))
    return (authorization.get("path_type") == "course_current"
            and authorization.get("operation") != "disable_course_current") or (
                authorization.get("path_type") == "exam_408"
                and authorization.get("operation") == "publish_exam_408"
            )


def _post_release_monitoring_deferred(
    payload: dict[str, Any],
    now: datetime,
) -> bool:
    if _formal_production_release(payload):
        return False
    monitoring = payload.get("post_release_monitoring")
    if monitoring is None:
        return False
    if not isinstance(monitoring, dict) or set(monitoring) != {
        "gate", "decision", "release_id", "approved_by", "reason",
        "existing_monitoring_kept_enabled",
    }:
        return False
    authorization = _mapping(payload.get("authorization"))
    release_id = _string(payload.get("release_id"))
    approved_by = _string(authorization.get("approved_by"))
    try:
        approved_at = _aware_datetime(authorization.get("approved_at"), "approved_at")
    except ValueError:
        return False
    gates = _mapping(payload.get("gates"))
    legacy_scope = (
        release_id.startswith(POST_RELEASE_MONITORING_RELEASE_PREFIX)
        and now.date().isoformat() == POST_RELEASE_MONITORING_DATE
        and approved_at.date().isoformat() == POST_RELEASE_MONITORING_DATE
    )
    return (
        monitoring.get("gate") == "monitoring_alert_delivery"
        and monitoring.get("decision") == "defer_until_after_release"
        and monitoring.get("release_id") == release_id
        and (legacy_scope or _q0387_monitoring_deferral_scope(payload, now, approved_at))
        and monitoring.get("approved_by") == approved_by == "system-owner"
        and isinstance(monitoring.get("reason"), str)
        and bool(monitoring["reason"].strip())
        and monitoring.get("existing_monitoring_kept_enabled") is True
        and _pending_teacher_release(payload)
        and authorization.get("operation") in (
            "publish_course_current", "publish_exam_408",
        )
        and _mapping(gates.get("monitoring_alert_delivery")).get("status")
        == "deferred"
    )


def _q0387_monitoring_deferral_scope(
    payload: dict[str, Any], now: datetime, approved_at: datetime,
) -> bool:
    """Owner-approved one-release exception; no rolling or renewable time window."""
    authorization = _mapping(payload.get("authorization"))
    try:
        expires_at = _aware_datetime(authorization.get("expires_at"), "expires_at")
    except ValueError:
        return False
    return (
        payload.get("release_id") == "os-agent-q0387-20260912-course-current-publish"
        and authorization.get("course_id") == "8983cfa6-07d5-438c-8eba-b3f2b91a4398"
        and authorization.get("path_type") == "course_current"
        and authorization.get("operation") == "publish_course_current"
        and _mapping(payload.get("content")).get("workbook_sha256")
        == "5da82d6e3e54e1fc70c5c3d7f495c1565f9f6967bd7c4561a5922fe496619a9a"
        and datetime(2026, 9, 12, 6, 45, tzinfo=UTC)
        <= approved_at <= now < expires_at
        <= datetime(2026, 9, 12, 10, 45, tzinfo=UTC)
    )


def _gate_blockers(
    payload: dict[str, Any],
    now: datetime,
    evidence_root: Path,
) -> list[ReleaseAuthorizationBlocker]:
    gates = _mapping(payload.get("gates"))
    blockers: list[ReleaseAuthorizationBlocker] = []
    monitoring_deferred = _post_release_monitoring_deferred(payload, now)
    if payload.get("post_release_monitoring") is not None and not monitoring_deferred:
        blockers.append(ReleaseAuthorizationBlocker(
            "post_release_monitoring_deferral_invalid",
            "post-release monitoring deferral is invalid",
        ))
    if _pending_teacher_release(payload) and "teacher_preview_acceptance" in gates:
        blockers.append(ReleaseAuthorizationBlocker(
            "teacher_review_status_mismatch",
            "pending release cannot contain a teacher acceptance gate",
        ))
    base_gates = (
        FORMAL_RELEASE_GATES if _formal_production_release(payload) else REQUIRED_RELEASE_GATES
    )
    if _formal_production_release(payload) and any(
        name in gates for name in ("student_pilot_authorization", "monitoring_alert_delivery")
    ):
        blockers.append(ReleaseAuthorizationBlocker(
            "formal_release_obsolete_gate", "formal release must use production gates",
        ))
    required_gates = tuple(
        "owner_content_acceptance"
        if name == "teacher_preview_acceptance" and _pending_teacher_release(payload)
        else name
        for name in base_gates
    )
    for gate_name in required_gates:
        gate = _mapping(gates.get(gate_name))
        if gate_name == "monitoring_alert_delivery" and monitoring_deferred:
            continue
        if not gate:
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_missing",
                    f"required release gate is missing: {gate_name}",
                )
            )
            continue
        if _string(gate.get("status")) != "passed":
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_not_passed",
                    f"release gate is not passed: {gate_name}",
                )
            )
        evidence_ref = _string(gate.get("evidence_ref"))
        evidence_sha256 = _string(gate.get("evidence_sha256"))
        evidence_bytes_valid = True
        evidence_raw: bytes | None = None
        if not evidence_ref or not SHA256_PATTERN.fullmatch(evidence_sha256):
            evidence_bytes_valid = False
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_evidence_invalid",
                    f"release gate evidence is incomplete: {gate_name}",
                )
            )
        else:
            evidence_raw, evidence_error = _evidence_file_bytes(
                evidence_ref,
                evidence_sha256,
                evidence_root,
            )
            if evidence_error is not None:
                evidence_bytes_valid = False
                blockers.append(
                    ReleaseAuthorizationBlocker(
                        evidence_error,
                        f"release gate evidence bytes are invalid: {gate_name}",
                    )
                )
        try:
            verified_at = _aware_datetime(
                gate.get("verified_at"),
                f"gates.{gate_name}.verified_at",
            )
        except ValueError as error:
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_time_invalid",
                    str(error),
                )
            )
            continue
        if verified_at > now + timedelta(minutes=5):
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_time_invalid",
                    f"release gate is dated in the future: {gate_name}",
                )
            )
        elif now - verified_at > GATE_MAX_AGE[gate_name]:
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_gate_stale",
                    f"release gate evidence is stale: {gate_name}",
                )
            )
        if evidence_bytes_valid and evidence_raw is not None:
            semantics_error = _gate_evidence_semantics_error(
                evidence_ref,
                evidence_raw,
                gate_name=gate_name,
                verified_at=verified_at,
                evidence_root=evidence_root,
                evaluated_at=now,
            )
            if semantics_error is not None:
                blockers.append(
                    ReleaseAuthorizationBlocker(
                        semantics_error,
                        (
                            "release gate evidence semantics are invalid: "
                            f"{gate_name}"
                        ),
                    )
                )
    return blockers


def _deployment_artifact_blockers(
    payload: dict[str, Any],
    evidence_root: Path,
    now: datetime,
) -> list[ReleaseAuthorizationBlocker]:
    artifact = _mapping(payload.get("deployment_artifact"))
    manifest_ref = _string(artifact.get("manifest_ref"))
    manifest_sha256 = _string(artifact.get("manifest_sha256"))
    manifest_raw, manifest_error = _evidence_file_bytes(
        manifest_ref,
        manifest_sha256,
        evidence_root,
    )
    if (
        not manifest_ref
        or not SHA256_PATTERN.fullmatch(manifest_sha256)
        or manifest_error is not None
        or manifest_raw is None
    ):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_invalid",
                "deployment artifact manifest bytes are not securely bound",
            )
        ]
    try:
        manifest = json.loads(manifest_raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_invalid",
                "deployment artifact manifest is not valid JSON",
            )
        ]
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_invalid",
                "deployment artifact schema is unsupported",
            )
        ]
    if (
        _pending_teacher_release(payload)
        and "teacher_approval" in _mapping(manifest.get("components"))
    ):
        return [ReleaseAuthorizationBlocker(
            "teacher_review_status_mismatch", "pending manifest cannot contain teacher approval",
        )]
    target_blockers = _target_blockers(
        {"deployment_target": manifest.get("deployment_target")}
    )
    if target_blockers:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_target_mismatch",
                "deployment artifact target does not match the release target",
            )
        ]
    from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION

    if _string(manifest.get("alembic_revision")) != EXPECTED_ALEMBIC_REVISION:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_revision_mismatch",
                "deployment artifact Alembic revision is not the packaged head",
            )
        ]
    manifest_content = _mapping(manifest.get("content_binding"))
    release_content = _mapping(payload.get("content"))
    if (
        _string(manifest_content.get("workbook_sha256"))
        != _string(release_content.get("workbook_sha256"))
        or _string(manifest_content.get("assets_sha256"))
        != _string(release_content.get("assets_sha256"))
        or (
            (
                manifest_content.get("teacher_review_status") != "pending"
                or manifest_content.get("teacher_approval_sha256") is not None
            )
            if _pending_teacher_release(payload)
            else SHA256_PATTERN.fullmatch(
                _string(manifest_content.get("teacher_approval_sha256"))
            ) is None
        )
    ):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_content_mismatch",
                "deployment artifact content does not match the approved version",
            )
        ]
    manifest_asset_roots = manifest.get("content_asset_roots")
    manifest_asset_root_entries = (
        manifest_asset_roots if isinstance(manifest_asset_roots, list) else []
    )
    valid_asset_roots = (
        isinstance(manifest_asset_roots, list)
        and 1 <= len(manifest_asset_roots) <= 16
        and all(
            isinstance(entry, dict)
            and SHA256_PATTERN.fullmatch(
                _string(entry.get("assets_sha256"))
            )
            is not None
            and SHA256_PATTERN.fullmatch(
                _string(entry.get("component_sha256"))
            )
            is not None
            and _positive_int(entry.get("file_count")) is not None
            and _positive_int(entry.get("size_bytes")) is not None
            for entry in manifest_asset_roots
        )
        and len(
            {
                _string(entry.get("assets_sha256"))
                for entry in manifest_asset_roots
                if isinstance(entry, dict)
            }
        )
        == len(manifest_asset_roots)
        and sum(
            1
            for entry in manifest_asset_roots
            if isinstance(entry, dict)
            and _string(entry.get("assets_sha256"))
            == _string(manifest_content.get("assets_sha256"))
        )
        == 1
    )
    if not valid_asset_roots:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_asset_roots_invalid",
                "deployment artifact does not bind the exact content asset roots",
            )
        ]
    components = _mapping(manifest.get("components"))
    if (_course_current_positive(payload)
            and manifest.get("recovery_contract") != "course-current-recovery-v1"):
        return [ReleaseAuthorizationBlocker(
            "course_current_recovery_required", "course-current recovery materials are required",
        )]
    invalid_components = [
        name
        for name in _required_deployment_components(payload)
        if not isinstance(components.get(name), dict)
        or not SHA256_PATTERN.fullmatch(
            _string(_mapping(components.get(name)).get("sha256"))
        )
        or _positive_int(
            _mapping(components.get(name)).get("file_count")
        )
        is None
    ]
    if invalid_components:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_manifest_component_missing",
                "deployment artifact components are incomplete",
            )
        ]
    receipt_ref = _string(artifact.get("target_receipt_ref"))
    receipt_sha256 = _string(artifact.get("target_receipt_sha256"))
    receipt_raw, receipt_error = _evidence_file_bytes(
        receipt_ref,
        receipt_sha256,
        evidence_root,
    )
    if (
        not receipt_ref
        or not SHA256_PATTERN.fullmatch(receipt_sha256)
        or receipt_error is not None
        or receipt_raw is None
    ):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_target_receipt_invalid",
                "target-side deployment receipt is not securely bound",
            )
        ]
    try:
        receipt = json.loads(receipt_raw)
        checked_at = _aware_datetime(
            _mapping(receipt).get("checked_at"),
            "deployment target receipt checked_at",
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_target_receipt_invalid",
                "target-side deployment receipt is invalid",
            )
        ]
    target_receipt = _mapping(receipt)
    component_matches = _mapping(target_receipt.get("component_matches"))
    if _pending_teacher_release(payload) and "teacher_approval" in component_matches:
        return [ReleaseAuthorizationBlocker(
            "teacher_review_status_mismatch", "pending target cannot contain teacher approval",
        )]
    installed_units = _mapping(
        target_receipt.get("installed_service_units")
    )
    effective_nginx = _mapping(target_receipt.get("effective_nginx"))
    nginx_checks = _mapping(effective_nginx.get("checks"))
    environment_config = _mapping(
        target_receipt.get("environment_config")
    )
    environment_checks = _mapping(environment_config.get("checks"))
    runtime_package = _mapping(target_receipt.get("runtime_package"))
    runtime_package_checks = _mapping(runtime_package.get("checks"))
    identity_package = _mapping(target_receipt.get("identity_package"))
    identity_package_checks = _mapping(identity_package.get("checks"))
    database_revision = _mapping(
        target_receipt.get("database_revision")
    )
    receipt_database_asset_digests = target_receipt.get(
        "database_content_asset_sha256s"
    )
    receipt_required_asset_digests = target_receipt.get(
        "required_content_asset_sha256s"
    )
    manifest_asset_digests = sorted(
        _string(entry.get("assets_sha256"))
        for entry in manifest_asset_root_entries
        if isinstance(entry, dict)
    )
    asset_requirements_are_valid = (
        isinstance(receipt_database_asset_digests, list)
        and isinstance(receipt_required_asset_digests, list)
        and len(receipt_database_asset_digests) <= 16
        and all(
            isinstance(value, str)
            and SHA256_PATTERN.fullmatch(value) is not None
            for value in receipt_database_asset_digests
        )
        and all(
            isinstance(value, str)
            and SHA256_PATTERN.fullmatch(value) is not None
            for value in receipt_required_asset_digests
        )
        and receipt_database_asset_digests
        == sorted(set(receipt_database_asset_digests))
        and receipt_required_asset_digests
        == sorted(
            {
                *receipt_database_asset_digests,
                _string(manifest_content.get("assets_sha256")),
            }
        )
        and manifest_asset_digests == receipt_required_asset_digests
    )
    receipt_runtime_asset_roots = target_receipt.get(
        "runtime_content_asset_roots"
    )
    manifest_asset_file_counts = {
        _string(entry.get("assets_sha256")): _positive_int(
            entry.get("file_count")
        )
        for entry in manifest_asset_root_entries
        if isinstance(entry, dict)
    }
    configured_asset_roots = environment_config.get(
        "configured_asset_roots"
    )
    runtime_asset_roots_are_valid = (
        isinstance(receipt_runtime_asset_roots, list)
        and isinstance(configured_asset_roots, list)
        and 1 <= len(receipt_runtime_asset_roots) <= 16
        and all(
            isinstance(entry, dict)
            and isinstance(entry.get("path"), str)
            and Path(entry["path"]).is_absolute()
            and SHA256_PATTERN.fullmatch(
                _string(entry.get("assets_sha256"))
            )
            is not None
            and _positive_int(entry.get("file_count")) is not None
            for entry in receipt_runtime_asset_roots
        )
        and len(
            {
                _string(entry.get("path"))
                for entry in receipt_runtime_asset_roots
                if isinstance(entry, dict)
            }
        )
        == len(receipt_runtime_asset_roots)
        and len(
            {
                _string(entry.get("assets_sha256"))
                for entry in receipt_runtime_asset_roots
                if isinstance(entry, dict)
            }
        )
        == len(receipt_runtime_asset_roots)
        and sorted(
            _string(entry.get("path"))
            for entry in receipt_runtime_asset_roots
            if isinstance(entry, dict)
        )
        == sorted(_string(path) for path in configured_asset_roots)
        and sorted(
            _string(entry.get("assets_sha256"))
            for entry in receipt_runtime_asset_roots
            if isinstance(entry, dict)
        )
        == receipt_required_asset_digests
        and all(
            manifest_asset_file_counts.get(
                _string(entry.get("assets_sha256"))
            )
            == _positive_int(entry.get("file_count"))
            for entry in receipt_runtime_asset_roots
            if isinstance(entry, dict)
        )
    )
    target_is_valid = (
        target_receipt.get("schema_version") == 2
        and target_receipt.get("source")
        == "os-agent-target-deployment-verification"
        and target_receipt.get("status") == "passed"
        and target_receipt.get("release_gate_eligible") is True
        and not _target_blockers(
            {
                "deployment_target": target_receipt.get(
                    "deployment_target"
                )
            }
        )
        and _string(target_receipt.get("source_manifest_sha256"))
        == manifest_sha256
        and _string(target_receipt.get("alembic_revision"))
        == EXPECTED_ALEMBIC_REVISION
        and _mapping(target_receipt.get("content_binding"))
        == manifest_content
        and target_receipt.get("content_asset_roots")
        == manifest_asset_roots
        and target_receipt.get("asset_root_matches") is True
        and target_receipt.get("required_asset_roots_match") is True
        and asset_requirements_are_valid
        and target_receipt.get("runtime_asset_roots_match") is True
        and runtime_asset_roots_are_valid
        and checked_at <= now + timedelta(minutes=5)
        and now - checked_at <= timedelta(hours=24)
        and all(
            component_matches.get(name) is True
            for name in _required_deployment_components(payload)
        )
        and (not _course_current_positive(payload) or (
            set(component_matches) == set(components)
            and all(value is True for value in component_matches.values())
        ))
        and installed_units.get("status") == "verified"
        and _string(installed_units.get("sha256"))
        == _string(_mapping(components.get("service_units")).get("sha256"))
        and installed_units.get("file_count")
        == _mapping(components.get("service_units")).get("file_count")
        and effective_nginx.get("status") == "verified"
        and SHA256_PATTERN.fullmatch(
            _string(effective_nginx.get("sha256"))
        )
        is not None
        and all(nginx_checks.get(name) is True for name in TARGET_NGINX_CHECKS)
        and environment_config.get("status") == "verified"
        and SHA256_PATTERN.fullmatch(
            _string(environment_config.get("sha256"))
        )
        is not None
        and all(
            environment_checks.get(name) is True
            for name in TARGET_ENVIRONMENT_CHECKS
        )
        and runtime_package.get("status") == "verified"
        and SHA256_PATTERN.fullmatch(
            _string(runtime_package.get("source_sha256"))
        )
        is not None
        and runtime_package.get("source_sha256")
        == runtime_package.get("installed_sha256")
        == runtime_package.get("startup_installed_sha256")
        == runtime_package.get("current_disk_installed_sha256")
        and runtime_package.get("source_sha256")
        == _mapping(components.get("backend_package")).get("sha256")
        and _positive_int(runtime_package.get("source_file_count"))
        == _positive_int(runtime_package.get("installed_file_count"))
        == _positive_int(
            runtime_package.get("startup_installed_file_count")
        )
        == _positive_int(
            runtime_package.get("current_disk_installed_file_count")
        )
        and _positive_int(runtime_package.get("source_file_count"))
        is not None
        and all(
            runtime_package_checks.get(name) is True
            for name in TARGET_RUNTIME_PACKAGE_CHECKS
        )
        and identity_package.get("status") == "verified"
        and SHA256_PATTERN.fullmatch(
            _string(identity_package.get("source_sha256"))
        )
        is not None
        and identity_package.get("source_sha256")
        == identity_package.get("installed_sha256")
        == identity_package.get("startup_installed_sha256")
        == identity_package.get("current_disk_installed_sha256")
        and identity_package.get("source_sha256")
        == _mapping(components.get("backend_package")).get("sha256")
        and _positive_int(identity_package.get("source_file_count"))
        == _positive_int(identity_package.get("installed_file_count"))
        == _positive_int(
            identity_package.get("startup_installed_file_count")
        )
        == _positive_int(
            identity_package.get("current_disk_installed_file_count")
        )
        and _positive_int(identity_package.get("source_file_count"))
        is not None
        and all(
            identity_package_checks.get(name) is True
            for name in TARGET_RUNTIME_PACKAGE_CHECKS
        )
        and database_revision.get("status") == "verified"
        and database_revision.get("expected")
        == EXPECTED_ALEMBIC_REVISION
        and database_revision.get("actual")
        == EXPECTED_ALEMBIC_REVISION
    )
    if not target_is_valid:
        return [
            ReleaseAuthorizationBlocker(
                "deployment_target_receipt_invalid",
                "target-side deployment receipt checks are incomplete",
            )
        ]
    return []


def _live_runtime_generation_blockers(
    payload: dict[str, Any],
    evidence_root: Path,
) -> list[ReleaseAuthorizationBlocker]:
    artifact = _mapping(payload.get("deployment_artifact"))
    receipt_ref = _string(artifact.get("target_receipt_ref"))
    receipt_sha256 = _string(artifact.get("target_receipt_sha256"))
    receipt_raw, receipt_error = _evidence_file_bytes(
        receipt_ref,
        receipt_sha256,
        evidence_root,
    )
    if (
        not receipt_ref
        or not SHA256_PATTERN.fullmatch(receipt_sha256)
        or receipt_error is not None
        or receipt_raw is None
    ):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_live_runtime_unavailable",
                "the signed target receipt cannot be rechecked live",
            )
        ]
    try:
        receipt = json.loads(receipt_raw)
        from os_agent_system.modules.release.deployment_manifest import (
            _fetch_identity_attestation,
            _fetch_runtime_attestation,
        )

        live = _fetch_runtime_attestation()
        live_identity = _fetch_identity_attestation()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return [
            ReleaseAuthorizationBlocker(
                "deployment_live_runtime_unavailable",
                "the running production process cannot be attested",
            )
        ]
    receipt_runtime = _mapping(_mapping(receipt).get("runtime_package"))
    receipt_identity = _mapping(_mapping(receipt).get("identity_package"))
    receipt_database = _mapping(_mapping(receipt).get("database_revision"))
    live_database_asset_digests = live.get("database_content_asset_sha256s")
    receipt_database_asset_digests = _mapping(receipt).get(
        "database_content_asset_sha256s"
    )
    receipt_required_asset_digests = _mapping(receipt).get(
        "required_content_asset_sha256s"
    )
    authorization = _mapping(payload.get("authorization"))
    expected_live_database_asset_digests = (
        receipt_required_asset_digests
        if _string(authorization.get("operation")) == "disable_course_path"
        else receipt_database_asset_digests
    )
    database_asset_generation_unchanged = (
        isinstance(live_database_asset_digests, list)
        and isinstance(expected_live_database_asset_digests, list)
        and all(
            isinstance(value, str)
            and SHA256_PATTERN.fullmatch(value) is not None
            for value in live_database_asset_digests
        )
        and all(
            isinstance(value, str)
            and SHA256_PATTERN.fullmatch(value) is not None
            for value in expected_live_database_asset_digests
        )
        and sorted(set(live_database_asset_digests))
        == sorted(set(expected_live_database_asset_digests))
    )
    live_runtime_asset_roots = live.get("runtime_content_asset_roots")
    receipt_runtime_asset_roots = _mapping(receipt).get(
        "runtime_content_asset_roots"
    )
    runtime_asset_generation_unchanged = (
        isinstance(live_runtime_asset_roots, list)
        and isinstance(receipt_runtime_asset_roots, list)
        and all(
            isinstance(entry, dict)
            and isinstance(entry.get("path"), str)
            and SHA256_PATTERN.fullmatch(
                _string(entry.get("assets_sha256"))
            )
            is not None
            and _positive_int(entry.get("file_count")) is not None
            for entry in [
                *live_runtime_asset_roots,
                *receipt_runtime_asset_roots,
            ]
        )
        and sorted(
            (
                _string(entry.get("path")),
                _string(entry.get("assets_sha256")),
                _positive_int(entry.get("file_count")),
            )
            for entry in live_runtime_asset_roots
            if isinstance(entry, dict)
        )
        == sorted(
            (
                _string(entry.get("path")),
                _string(entry.get("assets_sha256")),
                _positive_int(entry.get("file_count")),
            )
            for entry in receipt_runtime_asset_roots
            if isinstance(entry, dict)
        )
    )
    identity_generation_unchanged = (
        live_identity.get("schema_version")
        == "os-agent-identity-attestation-v1"
        and live_identity.get("package_sha256")
        == receipt_identity.get("installed_sha256")
        and live_identity.get("package_file_count")
        == receipt_identity.get("installed_file_count")
        and live_identity.get("startup_package_sha256")
        == receipt_identity.get("startup_installed_sha256")
        == receipt_identity.get("source_sha256")
        and live_identity.get("startup_package_file_count")
        == receipt_identity.get("startup_installed_file_count")
        == receipt_identity.get("source_file_count")
        and live_identity.get("current_disk_package_sha256")
        == receipt_identity.get("current_disk_installed_sha256")
        == receipt_identity.get("source_sha256")
        and live_identity.get("current_disk_package_file_count")
        == receipt_identity.get("current_disk_installed_file_count")
        == receipt_identity.get("source_file_count")
        and live_identity.get("startup_import_origin")
        == receipt_identity.get("import_origin")
        and live_identity.get("import_origin")
        == receipt_identity.get("import_origin")
    )
    unchanged = (
        live.get("schema_version") == "os-agent-runtime-attestation-v1"
        and live.get("package_sha256")
        == receipt_runtime.get("installed_sha256")
        and live.get("package_file_count")
        == receipt_runtime.get("installed_file_count")
        and live.get("startup_package_sha256")
        == receipt_runtime.get("startup_installed_sha256")
        == receipt_runtime.get("source_sha256")
        and live.get("startup_package_file_count")
        == receipt_runtime.get("startup_installed_file_count")
        == receipt_runtime.get("source_file_count")
        and live.get("current_disk_package_sha256")
        == receipt_runtime.get("current_disk_installed_sha256")
        == receipt_runtime.get("source_sha256")
        and live.get("current_disk_package_file_count")
        == receipt_runtime.get("current_disk_installed_file_count")
        == receipt_runtime.get("source_file_count")
        and live.get("startup_import_origin")
        == receipt_runtime.get("import_origin")
        and live.get("import_origin") == receipt_runtime.get("import_origin")
        and live.get("alembic_revision")
        == receipt_database.get("actual")
        == _mapping(receipt).get("alembic_revision")
        and database_asset_generation_unchanged
        and runtime_asset_generation_unchanged
        and identity_generation_unchanged
    )
    if unchanged:
        return []
    return [
        ReleaseAuthorizationBlocker(
            "deployment_live_runtime_changed",
            "the running production process changed after target verification",
        )
    ]


def _authorization_evidence(
    payload: dict[str, Any],
    raw: bytes,
    now: datetime,
    approval_trust_path: Path | None,
) -> tuple[ReleaseAuthorizationEvidence | None, list[ReleaseAuthorizationBlocker]]:
    authorization = _mapping(payload.get("authorization"))
    blockers: list[ReleaseAuthorizationBlocker] = []
    approved_by = _string(authorization.get("approved_by"))
    course_id = _string(authorization.get("course_id"))
    publisher_user_id = _string(authorization.get("publisher_user_id"))
    trust_path = approval_trust_path
    if trust_path is None:
        configured_trust = os.environ.get(
            "OS_AGENT_RELEASE_APPROVAL_TRUST_FILE",
            "",
        ).strip()
        trust_path = Path(configured_trust) if configured_trust else None
    if trust_path is None:
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_approval_trust_missing",
                "a pinned release approval trust file is required",
            )
        )
    else:
        try:
            verify_release_authorization_signature(
                payload,
                trust_path=trust_path,
            )
        except ValueError as error:
            blockers.append(
                ReleaseAuthorizationBlocker(
                    "release_approval_signature_invalid",
                    str(error),
                )
            )
    if (
        _string(authorization.get("decision")) != "approved"
        or not approved_by
        or not course_id
        or not publisher_user_id
    ):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "final_release_approval_missing",
                "authorization requires an approved decision, course, approver, "
                "and bound publisher",
            )
        )
    try:
        approved_at = _aware_datetime(authorization.get("approved_at"), "approved_at")
        expires_at = _aware_datetime(authorization.get("expires_at"), "expires_at")
    except ValueError as error:
        blockers.append(
            ReleaseAuthorizationBlocker("final_release_approval_time_invalid", str(error))
        )
        return None, blockers
    if approved_at > now + timedelta(minutes=5) or now - approved_at > timedelta(hours=24):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "final_release_approval_stale",
                "final release approval must be issued within the preceding 24 hours",
            )
        )
    if expires_at <= now or expires_at > approved_at + timedelta(hours=24):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "final_release_approval_expired",
                "final release approval must be current and expire within 24 hours",
            )
        )
    if blockers:
        return None, blockers
    return (
        ReleaseAuthorizationEvidence(
            release_id=_string(payload.get("release_id")),
            course_id=course_id,
            publisher_user_id=publisher_user_id,
            operation=_string(authorization.get("operation")) or None,
            path_type=_string(authorization.get("path_type")) or None,
            reason=_string(authorization.get("reason")) or None,
            approved_by=approved_by,
            approved_at=approved_at,
            expires_at=expires_at,
            authorization_file_sha256=hashlib.sha256(raw).hexdigest(),
        ),
        [],
    )


def validate_release_authorization(
    authorization_path: Path,
    version: ContentVersion,
    *,
    course_id: str | None = None,
    now: datetime | None = None,
    approval_trust_path: Path | None = None,
    expected_operation: str | None = None,
    expected_path_type: str | None = None,
    expected_reason: str | None = None,
    require_live_runtime: bool = False,
) -> ReleaseAuthorizationEvidence:
    payload, raw = _load_authorization(authorization_path)
    return _validate_loaded_release_authorization(
        payload, raw, authorization_path=authorization_path, version=version,
        course_id=course_id, now=now, approval_trust_path=approval_trust_path,
        expected_operation=expected_operation, expected_path_type=expected_path_type,
        expected_reason=expected_reason, require_live_runtime=require_live_runtime,
    )


def _validate_loaded_release_authorization(
    payload: dict[str, Any],
    raw: bytes,
    *,
    authorization_path: Path,
    version: ContentVersion,
    course_id: str | None = None,
    now: datetime | None = None,
    approval_trust_path: Path | None = None,
    expected_operation: str | None = None,
    expected_path_type: str | None = None,
    expected_reason: str | None = None,
    require_live_runtime: bool = False,
) -> ReleaseAuthorizationEvidence:
    """Share a single securely-read authorization snapshot with preparation."""
    checked_at = (now or datetime.now(UTC)).astimezone(UTC)
    emergency_disable = expected_operation in {
        "disable_course_path", "disable_course_current", "disable_exam_408",
    }
    blockers: list[ReleaseAuthorizationBlocker] = _release_contract_blockers(payload)
    if _pending_teacher_release(payload) and version.teacher_approved:
        blockers.append(ReleaseAuthorizationBlocker(
            "teacher_review_status_mismatch", "pending release cannot conceal existing approval",
        ))
    if _string(payload.get("schema_version")) != "1.0":
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_schema_unsupported",
                "schema_version must be 1.0",
            )
        )
    if not _string(payload.get("release_id")):
        blockers.append(
            ReleaseAuthorizationBlocker("release_id_missing", "release_id is required")
        )
    if _string(payload.get("environment")) != "production":
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_environment_invalid",
                "environment must be production",
            )
        )
    blockers.extend(
        _content_blockers(
            payload,
            version,
            require_redistribution_rights=not emergency_disable,
        )
    )
    blockers.extend(_target_blockers(payload))
    if not emergency_disable:
        blockers.extend(
            _gate_blockers(
                payload,
                checked_at,
                authorization_path.resolve().parent / "evidence",
            )
        )
        blockers.extend(
            _deployment_artifact_blockers(
                payload,
                authorization_path.resolve().parent / "evidence",
                checked_at,
            )
        )
    if require_live_runtime or (
        os.environ.get("OS_AGENT_ENVIRONMENT", "").strip() == "production"
    ):
        blockers.extend(
            _live_runtime_generation_blockers(
                payload,
                authorization_path.resolve().parent / "evidence",
            )
        )
    evidence, authorization_blockers = _authorization_evidence(
        payload,
        raw,
        checked_at,
        approval_trust_path,
    )
    blockers.extend(authorization_blockers)
    if evidence is not None and course_id is not None and evidence.course_id != course_id:
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_course_mismatch",
                "authorization is not bound to the requested course",
            )
        )
    if (
        evidence is not None
        and expected_operation is not None
        and evidence.operation != expected_operation
    ):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_operation_mismatch",
                "authorization is not bound to the requested release operation",
            )
        )
    if (
        evidence is not None
        and expected_reason is not None
        and evidence.reason != expected_reason
    ):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_reason_mismatch",
                "authorization is not bound to the requested rollback reason",
            )
        )
    if (
        evidence is not None
        and expected_path_type is not None
        and evidence.path_type != expected_path_type
    ):
        blockers.append(
            ReleaseAuthorizationBlocker(
                "release_path_mismatch",
                "authorization is not bound to the requested learning path",
            )
        )
    if blockers:
        raise ReleaseAuthorizationBlocked(blockers)
    assert evidence is not None
    return evidence
