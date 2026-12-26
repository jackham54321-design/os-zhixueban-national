from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from Crypto.PublicKey import ECC  # type: ignore[import-untyped]
from sqlalchemy import func, select

from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION
from os_agent_system.core.database import Database
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.publisher import (
    ContentReleaseBlocked,
    publish_content_version,
    rollback_content_version,
)
from os_agent_system.modules.learning.models import MasteryInheritanceRun
from os_agent_system.modules.release.assessment import (
    FORMAL_RELEASE_CONTRACT,
    FORMAL_RELEASE_GATES,
    GATE_REQUIRED_CHECKS,
    REQUIRED_RELEASE_GATES,
    ReleaseAuthorizationBlocked,
    _gate_blockers,
    _gate_evidence_semantics_error,
    _monitoring_readiness_source_verified,
    _post_release_monitoring_deferred,
    validate_release_authorization,
)
from os_agent_system.modules.release.models import ReleaseConsumption
from os_agent_system.modules.release.signing import (
    sign_release_authorization_payload,
)

TEST_RELEASE_KEY_ID = "os-agent-release-test"
TEST_RELEASE_APPROVER = "system-owner"
TEST_RELEASE_PRIVATE_KEY = ECC.generate(curve="Ed25519")
TEST_RELEASE_COURSE_ID = "00000000-0000-0000-0000-000000000991"


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "old_model",
        "mixed_model",
        "missing_binding",
        "missing_source",
        "stale_source",
        "fake_calls",
        "refreshed_stale_actual_smoke",
        "refreshed_stale_question",
        "refreshed_without_original_time",
        "malformed_actual_smoke_time",
        "naive_actual_smoke_time",
        "refreshed_only_update_time",
    ],
)
def test_current_flash_gate_requires_matching_production_source(
    tmp_path: Path, defect: str | None
) -> None:
    now = datetime.now(UTC)
    source = {
        "verified_at_utc": now.isoformat(),
        "target": "os.uplinkwolf.cn / VM-0-7-opencloudos",
        "model": "qwen3.8-flash",
        "loaded_process_model_fields_verified": True,
        "health_ready": True,
        "updated_config_fields": [
            "OS_AGENT_MODEL_BASE_MODEL",
            "OS_AGENT_MODEL_FAST_MODEL",
            "OS_AGENT_MODEL_STRONG_MODEL",
        ],
        "question_results": [
            {
                "model": "qwen3.8-flash",
                "state": "completed",
                "result": "answered",
                "error": None,
                "provider_call_receipts": 1,
            }
        ],
    }
    if defect == "old_model":
        source["model"] = "qwen3.7-plus"
    if defect == "mixed_model":
        source["question_results"][0]["model"] = "qwen-max"
    if defect == "fake_calls":
        source["question_results"][0]["provider_call_receipts"] = True
    if defect == "stale_source":
        source["verified_at_utc"] = (now - timedelta(days=8)).isoformat()
    if defect == "refreshed_stale_actual_smoke":
        source["historical_actual_call_checked_at"] = (now - timedelta(days=30)).isoformat()
        source["current_configuration_observed_at"] = now.isoformat()
    if defect == "refreshed_stale_question":
        source["current_configuration_observed_at"] = now.isoformat()
        source["question_results"][0]["created_at"] = (now - timedelta(days=30)).isoformat()
        source["question_results"][0]["updated_at"] = now.isoformat()
    if defect == "refreshed_without_original_time":
        source["current_configuration_observed_at"] = now.isoformat()
    if defect == "malformed_actual_smoke_time":
        source["historical_actual_call_checked_at"] = "not-a-date"
    if defect == "naive_actual_smoke_time":
        source["historical_actual_call_checked_at"] = now.replace(tzinfo=None).isoformat()
    if defect == "refreshed_only_update_time":
        source["current_configuration_observed_at"] = now.isoformat()
        source["question_results"][0]["updated_at"] = now.isoformat()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    raw_path = evidence / "model-source.json"
    raw_path.write_text(json.dumps({} if defect == "missing_source" else source))
    raw_path.chmod(0o600)
    gate = {
        "schema_version": 2,
        "source": "os-agent-release-gate-attestation",
        "status": "passed",
        "gate": "production_qwen_models",
        "checked_at": now.isoformat(),
        "deployment_target": {
            "instance_id": "lhins-fkzfrlxk",
            "public_origin": "https://os.uplinkwolf.cn",
            "application_path": "/",
        },
        "checks": {key: True for key in GATE_REQUIRED_CHECKS["production_qwen_models"]},
        "model_configuration": {
            "provider": "qwen",
            "base": "qwen3.8-flash",
            "fast": "qwen3.8-flash",
            "strong": "qwen3.8-flash",
        },
        "attestation": {
            "boundary": "trusted_release_approver_review",
            "supporting_evidence": [
                {
                    "evidence_ref": "file:" + str(raw_path),
                    "evidence_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                },
            ],
        },
    }
    if defect == "missing_binding":
        gate.pop("model_configuration")
    result = _gate_evidence_semantics_error(
        "file:" + str(evidence / "gate.json"),
        json.dumps(gate).encode(),
        gate_name="production_qwen_models",
        verified_at=now,
        evidence_root=evidence,
    )
    assert result == (None if defect is None else "release_gate_evidence_semantics_invalid")


@pytest.mark.parametrize(
    ("call_offset", "expected"),
    [
        (timedelta(days=-7), True),
        (timedelta(days=-7, seconds=-1), False),
        (timedelta(days=-30), False),
        (timedelta(days=-1), True),
        (timedelta(minutes=5), True),
        (timedelta(minutes=5, seconds=1), False),
    ],
)
def test_current_flash_source_preserves_original_call_age(
    call_offset: timedelta, expected: bool
) -> None:
    from os_agent_system.modules.release.assessment import _current_qwen_source_verified

    now = datetime(2026, 10, 9, 12, tzinfo=UTC)
    original = (now + call_offset).isoformat()
    source = {
        "verified_at_utc": now.isoformat(),
        "historical_actual_call_checked_at": original,
        "current_configuration_observed_at": now.isoformat(),
        "target": "os.uplinkwolf.cn / VM-0-7-opencloudos",
        "model": "qwen3.8-flash",
        "loaded_process_model_fields_verified": True,
        "health_ready": True,
        "updated_config_fields": ["OS_AGENT_MODEL_BASE_MODEL", "OS_AGENT_MODEL_FAST_MODEL",
                                  "OS_AGENT_MODEL_STRONG_MODEL"],
        "question_results": [{"model": "qwen3.8-flash", "state": "completed",
                              "result": "answered", "error": None, "provider_call_receipts": 1,
                              "created_at": original, "updated_at": original}],
    }
    assert _current_qwen_source_verified(json.dumps(source).encode(), now) is expected


@pytest.fixture(autouse=True)
def _pinned_release_approval_trust(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trust = tmp_path / "release-approval-trust.json"
    trust.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "os-agent-release-approval-trust",
                "algorithm": "ed25519",
                "key_id": TEST_RELEASE_KEY_ID,
                "approver_id": TEST_RELEASE_APPROVER,
                "public_key_pem": TEST_RELEASE_PRIVATE_KEY.public_key().export_key(format="PEM"),
            }
        ),
        encoding="utf-8",
    )
    trust.chmod(0o600)
    monkeypatch.setenv(
        "OS_AGENT_RELEASE_APPROVAL_TRUST_FILE",
        str(trust),
    )


def _resign(payload: dict[str, object]) -> dict[str, object]:
    return sign_release_authorization_payload(
        payload,
        private_key=TEST_RELEASE_PRIVATE_KEY,
        key_id=TEST_RELEASE_KEY_ID,
    )


def _monitoring_deferral_payload(
    now: datetime,
    *,
    operation: str = "publish_course_current",
) -> dict[str, object]:
    release_id = "os-agent-three-paths-20260906-monitoring"
    return {
        "release_id": release_id,
        "gates": {"monitoring_alert_delivery": {"status": "deferred"}},
        "authorization": {
            "approved_by": "system-owner",
            "approved_at": now.isoformat(),
            "release_mode": "teacher_pending_public",
            "operation": operation,
        },
        "post_release_monitoring": {
            "gate": "monitoring_alert_delivery",
            "decision": "defer_until_after_release",
            "release_id": release_id,
            "approved_by": "system-owner",
            "reason": "post-release alert delivery verification is scheduled",
            "existing_monitoring_kept_enabled": True,
        },
    }


@pytest.mark.parametrize("operation", ["publish_course_current", "publish_exam_408"])
def test_post_release_monitoring_deferral_is_limited_to_current_pending_publish(
    operation: str,
) -> None:
    now = datetime(2026, 9, 6, 12, tzinfo=UTC)
    assert _post_release_monitoring_deferred(
        _monitoring_deferral_payload(now, operation=operation), now
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload["post_release_monitoring"].update(gate="backup_restore"),
        lambda payload: payload["post_release_monitoring"].pop("reason"),
        lambda payload: payload["post_release_monitoring"].update(release_id="other"),
        lambda payload: payload["post_release_monitoring"].update(approved_by="other"),
        lambda payload: payload["post_release_monitoring"].update(
            existing_monitoring_kept_enabled=False
        ),
        lambda payload: payload["authorization"].update(operation="disable_course_current"),
        lambda payload: payload["authorization"].update(release_mode="approved_public"),
        lambda payload: payload["gates"]["monitoring_alert_delivery"].update(status="passed"),
    ],
)
def test_post_release_monitoring_deferral_rejects_any_boundary_change(mutation) -> None:
    now = datetime(2026, 9, 6, 12, tzinfo=UTC)
    payload = _monitoring_deferral_payload(now)
    mutation(payload)
    assert _post_release_monitoring_deferred(payload, now) is False


def test_post_release_monitoring_deferral_only_skips_monitoring_gate() -> None:
    now = datetime(2026, 9, 6, 12, tzinfo=UTC)
    payload = _monitoring_deferral_payload(now)
    blockers = _gate_blockers(payload, now, Path.cwd())
    missing = {
        blocker.message.rsplit(": ", 1)[-1]
        for blocker in blockers
        if blocker.code == "release_gate_missing"
    }
    assert "monitoring_alert_delivery" not in missing
    assert set(REQUIRED_RELEASE_GATES) - {
        "monitoring_alert_delivery",
        "teacher_preview_acceptance",
    } <= missing


def test_release_without_deferral_still_requires_monitoring_gate() -> None:
    blockers = _gate_blockers({"gates": {}, "authorization": {}}, datetime.now(UTC), Path.cwd())
    assert "monitoring_alert_delivery" in {
        blocker.message.rsplit(": ", 1)[-1]
        for blocker in blockers
        if blocker.code == "release_gate_missing"
    }


def _q0387_deferral_payload() -> dict:
    now = datetime(2026, 9, 12, 7, tzinfo=UTC)
    payload = _monitoring_deferral_payload(now)
    payload["release_id"] = "os-agent-q0387-20260912-course-current-publish"
    payload["post_release_monitoring"]["release_id"] = payload["release_id"]
    payload["authorization"].update(
        course_id="8983cfa6-07d5-438c-8eba-b3f2b91a4398",
        path_type="course_current",
        expires_at="2026-09-12T10:45:00+00:00",
    )
    payload["content"] = {
        "workbook_sha256": "5da82d6e3e54e1fc70c5c3d7f495c1565f9f6967bd7c4561a5922fe496619a9a"
    }
    return payload


def _formal_monitoring_source(now: datetime) -> dict:
    return {
        "schema_version": 1,
        "source": "os-agent-monitoring-readiness-source",
        "checked_at": now.isoformat(),
        "deployment_target": {
            "instance_id": "lhins-fkzfrlxk",
            "public_origin": "https://os.uplinkwolf.cn",
            "application_path": "/",
        },
        "scheduler": {
            "timer_enabled": True, "timer_active": True,
            "last_completed_at": (now - timedelta(minutes=2)).isoformat(),
            "last_result": "success", "last_exit_status": 0,
        },
        "probes": {
            name: {"healthy": True} for name in ("service", "backup", "tls", "deletion_sla")
        },
        "cloud_resource_rules": [
            {"kind": name, "enabled": True, "instance_id": "lhins-fkzfrlxk",
             "policy_id": "fixture-resource-policy"}
            for name in ("cpu", "memory", "disk")
        ],
        "notification_routes": {
            "local_smtp": {
                "configured": True, "configuration_sha256": "c" * 64,
                "credential_metadata": {
                    "regular_file": True, "owner_uid": 0, "mode": "0600", "size_bytes": 16,
                },
            },
            "cloud": {
                "configured": True, "email_channel_enabled": True, "recipient_verified": True,
            },
        },
        "monitoring_disabled": False,
        "new_delivery_claimed": False,
    }


def _formal_authorization_payload(
    version: ContentVersion, now: datetime, evidence_dir: Path, payload: dict | None = None,
) -> dict:
    if payload is None:
        payload = _authorization_payload(version, now=now, evidence_dir=evidence_dir)
    payload["authorization"]["release_contract"] = FORMAL_RELEASE_CONTRACT
    payload["gates"].pop("student_pilot_authorization")
    payload["gates"].pop("monitoring_alert_delivery")
    source = evidence_dir / "monitoring-readiness.raw.json"
    source.write_text(json.dumps(_formal_monitoring_source(now)))
    source.chmod(0o600)
    evidence = {
        "schema_version": 2, "source": "os-agent-release-gate-attestation",
        "gate": "monitoring_readiness", "status": "passed", "checked_at": now.isoformat(),
        "deployment_target": payload["deployment_target"],
        "checks": {name: True for name in GATE_REQUIRED_CHECKS["monitoring_readiness"]},
        "attestation": {
            "boundary": "trusted_release_approver_review",
            "supporting_evidence": [{
                "evidence_ref": "file:" + str(source.resolve()),
                "evidence_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            }],
        },
    }
    receipt = evidence_dir / "monitoring-readiness.json"
    receipt.write_text(json.dumps(evidence))
    receipt.chmod(0o600)
    payload["gates"]["monitoring_readiness"] = {
        "status": "passed", "verified_at": now.isoformat(),
        "evidence_ref": "file:" + str(receipt.resolve()),
        "evidence_sha256": hashlib.sha256(receipt.read_bytes()).hexdigest(),
    }
    return _resign(payload)


def test_formal_contract_releases_without_participant_or_trial_delivery_gate(database, tmp_path):
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        payload = _formal_authorization_payload(version, now, tmp_path / "evidence")
    path = tmp_path / "formal.json"
    path.write_text(json.dumps(payload))
    assert len(FORMAL_RELEASE_GATES) == 10
    assert "student_pilot_authorization" not in payload["gates"]
    assert (
        validate_release_authorization(path, version, now=now).release_id == payload["release_id"]
    )
    payload["gates"].pop("backup_restore")
    _resign(payload)
    path.write_text(json.dumps(payload))
    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(path, version, now=now)
    assert "release_gate_missing" in {b.code for b in blocked.value.blockers}


@pytest.mark.parametrize("contract", [None, "", "formal_production_v2", True, []])
def test_unknown_explicit_release_contract_rejected(database, tmp_path, contract):
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        payload = _authorization_payload(version, now=now, evidence_dir=tmp_path / "evidence")
    payload["authorization"]["release_contract"] = contract
    _resign(payload)
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(path, version, now=now)
    assert "release_contract_unsupported" in {b.code for b in blocked.value.blockers}


def test_adding_formal_contract_without_new_signature_is_rejected(database, tmp_path):
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        payload = _authorization_payload(version, now=now, evidence_dir=tmp_path / "evidence")
    payload["authorization"]["release_contract"] = FORMAL_RELEASE_CONTRACT
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(path, version, now=now)
    assert "release_approval_signature_invalid" in {b.code for b in blocked.value.blockers}


@pytest.mark.parametrize("mutate", [
    lambda s: s.update(source="self_report"),
    lambda s: s.update(checked_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat()),
    lambda s: s.update(checked_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat()),
    lambda s: s["scheduler"].update(last_exit_status=False),
    lambda s: s["scheduler"].update(timer_active=False),
    lambda s: s["scheduler"].update(
        last_completed_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat()
    ),
    lambda s: s["scheduler"].update(
        last_completed_at=(datetime.now(UTC) + timedelta(minutes=1)).isoformat()
    ),
    lambda s: s["probes"].pop("deletion_sla"),
    lambda s: s["probes"]["tls"].update(healthy=False),
    lambda s: s["cloud_resource_rules"].pop(),
    lambda s: s["cloud_resource_rules"][0].update(kind="memory"),
    lambda s: s["cloud_resource_rules"][0].update(instance_id="foreign"),
    lambda s: s["cloud_resource_rules"][0].update(enabled=False),
    lambda s: s["notification_routes"]["cloud"].update(recipient_verified=False),
    lambda s: s["notification_routes"]["local_smtp"]["credential_metadata"].update(mode="0644"),
    lambda s: s["notification_routes"]["local_smtp"]["credential_metadata"].update(owner_uid=False),
    lambda s: s.update(monitoring_disabled=True),
    lambda s: s.update(new_delivery_claimed=True),
])
def test_formal_monitoring_requires_current_operating_source(mutate):
    now = datetime.now(UTC)
    source = _formal_monitoring_source(now)
    assert _monitoring_readiness_source_verified(json.dumps(source).encode(), now)
    mutate(source)
    assert not _monitoring_readiness_source_verified(json.dumps(source).encode(), now)


def test_formal_monitoring_all_true_checks_need_structured_source(tmp_path):
    now = datetime.now(UTC)
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps({
        "checks": {name: True for name in GATE_REQUIRED_CHECKS["monitoring_readiness"]}
    }))
    raw.chmod(0o600)
    receipt = {
        "schema_version": 2, "source": "os-agent-release-gate-attestation",
        "gate": "monitoring_readiness", "status": "passed", "checked_at": now.isoformat(),
        "deployment_target": _formal_monitoring_source(now)["deployment_target"],
        "checks": {name: True for name in GATE_REQUIRED_CHECKS["monitoring_readiness"]},
        "attestation": {"boundary": "trusted_release_approver_review", "supporting_evidence": [
            {"evidence_ref": "file:" + str(raw.resolve()),
             "evidence_sha256": hashlib.sha256(raw.read_bytes()).hexdigest()},
        ]},
    }
    assert _gate_evidence_semantics_error(
        "receipt.json", json.dumps(receipt).encode(), gate_name="monitoring_readiness",
        verified_at=now, evidence_root=tmp_path,
    ) == "release_gate_evidence_semantics_invalid"


def test_q0387_deferral_is_exact_and_does_not_skip_other_gates() -> None:
    now = datetime(2026, 9, 12, 7, tzinfo=UTC)
    payload = _q0387_deferral_payload()
    assert _post_release_monitoring_deferred(payload, now)
    missing = {
        b.message.rsplit(": ", 1)[-1]
        for b in _gate_blockers(payload, now, Path.cwd())
        if b.code == "release_gate_missing"
    }
    assert "monitoring_alert_delivery" not in missing
    assert "backup_restore" in missing
    assert "authentication_rbac" in missing


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(release_id="os-agent-q0387-20260912-course-current-publish-extra"),
    lambda p: p["content"].update(workbook_sha256="0" * 64),
    lambda p: p["authorization"].update(course_id="other"),
    lambda p: p["authorization"].update(path_type="exam_408"),
    lambda p: p["authorization"].update(operation="publish_exam_408"),
    lambda p: p["authorization"].update(expires_at="2026-09-12T10:45:01+00:00"),
    lambda p: p["authorization"].pop("expires_at"),
    lambda p: p["authorization"].update(approved_at="2026-09-12T06:44:59+00:00"),
    lambda p: p["authorization"].update(approved_at="2026-09-12T07:00:01+00:00"),
    lambda p: p["post_release_monitoring"].update(existing_monitoring_kept_enabled=False),
])
def test_q0387_deferral_rejects_scope_changes(mutation) -> None:
    payload = _q0387_deferral_payload()
    mutation(payload)
    assert not _post_release_monitoring_deferred(payload, datetime(2026, 9, 12, 7, tzinfo=UTC))


@pytest.mark.parametrize("now", [
    datetime(2026, 9, 12, 6, 44, tzinfo=UTC),
    datetime(2026, 9, 12, 10, 45, tzinfo=UTC),
    datetime(2026, 9, 13, 7, tzinfo=UTC),
])
def test_q0387_deferral_cannot_outlive_the_approved_window(now) -> None:
    assert not _post_release_monitoring_deferred(_q0387_deferral_payload(), now)


def test_unsigned_post_release_monitoring_modification_is_rejected(
    database: Database,
    tmp_path: Path,
) -> None:
    now = datetime(2026, 9, 6, 12, tzinfo=UTC)
    version_id, _ = _ready_version(database)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version, now=now, evidence_dir=tmp_path / "evidence"
        )
    payload["post_release_monitoring"] = _monitoring_deferral_payload(now)[
        "post_release_monitoring"
    ]
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)
    assert "release_approval_signature_invalid" in {
        item.code for item in blocked.value.blockers
    }


def _authorization_payload(
    version: ContentVersion,
    *,
    now: datetime,
    evidence_dir: Path,
    course_id: str = TEST_RELEASE_COURSE_ID,
) -> dict[str, object]:
    evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    gates: dict[str, dict[str, str]] = {}
    for gate in REQUIRED_RELEASE_GATES:
        supporting = evidence_dir / f"{gate}.raw.json"
        supporting.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "source": "test-source-receipt",
                    "gate": gate,
                    "status": "verified",
                    "checked_at": now.isoformat(),
                    **(
                        {
                            "verified_at_utc": now.isoformat(),
                            "target": "os.uplinkwolf.cn / VM-0-7-opencloudos",
                            "model": "qwen3.8-flash",
                            "updated_config_fields": [
                                "OS_AGENT_MODEL_BASE_MODEL",
                                "OS_AGENT_MODEL_FAST_MODEL",
                                "OS_AGENT_MODEL_STRONG_MODEL",
                            ],
                            "loaded_process_model_fields_verified": True,
                            "health_ready": True,
                            "question_results": [
                                {
                                    "model": "qwen3.8-flash",
                                    "state": "completed",
                                    "result": "answered",
                                    "error": None,
                                    "provider_call_receipts": 1,
                                }
                            ],
                        }
                        if gate == "production_qwen_models"
                        else {}
                    ),
                }
            ),
            encoding="utf-8",
        )
        supporting.chmod(0o600)
        receipt = evidence_dir / f"{gate}.json"
        receipt.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "source": "os-agent-release-gate-attestation",
                    "gate": gate,
                    "status": "passed",
                    "checked_at": now.isoformat(),
                    "deployment_target": {
                        "instance_id": "lhins-fkzfrlxk",
                        "public_origin": "https://os.uplinkwolf.cn",
                        "application_path": "/",
                    },
                    "checks": {check: True for check in GATE_REQUIRED_CHECKS[gate]},
                    **(
                        {
                            "model_configuration": {
                                "provider": "qwen",
                                "base": "qwen3.8-flash",
                                "fast": "qwen3.8-flash",
                                "strong": "qwen3.8-flash",
                            }
                        }
                        if gate == "production_qwen_models"
                        else {}
                    ),
                    "attestation": {
                        "boundary": "trusted_release_approver_review",
                        "supporting_evidence": [
                            {
                                "evidence_ref": (f"file:{supporting.resolve()}"),
                                "evidence_sha256": hashlib.sha256(
                                    supporting.read_bytes()
                                ).hexdigest(),
                            }
                        ],
                    },
                }
            ),
            encoding="utf-8",
        )
        receipt.chmod(0o600)
        gates[gate] = {
            "status": "passed",
            "verified_at": now.isoformat(),
            "evidence_ref": f"file:{receipt.resolve()}",
            "evidence_sha256": hashlib.sha256(receipt.read_bytes()).hexdigest(),
        }
    deployment_manifest = evidence_dir / "deployment-manifest.json"
    deployment_manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "artifact_id": "fixture-deployment",
                "alembic_revision": EXPECTED_ALEMBIC_REVISION,
                "deployment_target": {
                    "instance_id": "lhins-fkzfrlxk",
                    "public_origin": "https://os.uplinkwolf.cn",
                    "application_path": "/",
                },
                "content_binding": {
                    "workbook_sha256": version.workbook_sha256,
                    "assets_sha256": version.assets_sha256,
                    "teacher_approval_sha256": "f" * 64,
                },
                "content_asset_roots": [
                    {
                        "assets_sha256": version.assets_sha256,
                        "component_sha256": "e" * 64,
                        "file_count": 1,
                        "size_bytes": 1,
                    }
                ],
                "components": {
                    name: {
                        "sha256": hashlib.sha256(name.encode()).hexdigest(),
                        "file_count": 1,
                        "size_bytes": 1,
                    }
                    for name in (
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
                },
            }
        ),
        encoding="utf-8",
    )
    deployment_manifest.chmod(0o600)
    deployment_manifest_sha256 = hashlib.sha256(
        deployment_manifest.read_bytes()
    ).hexdigest()
    manifest_payload = json.loads(
        deployment_manifest.read_text(encoding="utf-8")
    )
    target_receipt = evidence_dir / "target-deployment-receipt.json"
    target_receipt.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "source": "os-agent-target-deployment-verification",
                "status": "passed",
                "checked_at": now.isoformat(),
                "deployment_target": {
                    "instance_id": "lhins-fkzfrlxk",
                    "public_origin": "https://os.uplinkwolf.cn",
                    "application_path": "/",
                },
                "source_manifest_sha256": deployment_manifest_sha256,
                "alembic_revision": EXPECTED_ALEMBIC_REVISION,
                "content_binding": manifest_payload["content_binding"],
                "content_asset_roots": manifest_payload[
                    "content_asset_roots"
                ],
                "asset_root_matches": True,
                "database_content_asset_sha256s": [],
                "required_content_asset_sha256s": [version.assets_sha256],
                "required_asset_roots_match": True,
                "runtime_content_asset_roots": [
                    {
                        "path": "/srv/os-agent/assets",
                        "assets_sha256": version.assets_sha256,
                        "file_count": 1,
                    }
                ],
                "runtime_asset_roots_match": True,
                "component_matches": {
                    name: True
                    for name in manifest_payload["components"]
                },
                "installed_service_units": {
                    "status": "verified",
                    "sha256": manifest_payload["components"]["service_units"][
                        "sha256"
                    ],
                    "file_count": manifest_payload["components"][
                        "service_units"
                    ]["file_count"],
                },
                "effective_nginx": {
                    "status": "verified",
                    "sha256": "a" * 64,
                    "checks": {
                        "dedicated_https_server": True,
                        "https_tls_listener": True,
                        "https_certificates": True,
                        "static_root_matches_dist": True,
                        "spa_fallback": True,
                        "api_proxy_same_server": True,
                        "identity_auth_proxy_isolated": True,
                        "identity_admin_proxy_isolated": True,
                        "dedicated_http_redirect": True,
                    },
                },
                "environment_config": {
                    "status": "verified",
                    "sha256": "b" * 64,
                    "checks": {
                        "required_keys": True,
                        "no_inline_secrets": True,
                        "production_mode": True,
                        "runtime_database": True,
                        "identity_database": True,
                        "cors_origin": True,
                        "workbook_path": True,
                        "assets_path": True,
                        "asset_roots_shape": True,
                        "asset_roots_exact": True,
                        "exam_408_scope_derived": True,
                        "consent_path": True,
                        "consent_digest_shape": True,
                        "model_provider": True,
                        "model_api_base": True,
                        "base_model": True,
                        "fast_model": True,
                        "strong_model": True,
                    },
                    "configured_asset_roots": ["/srv/os-agent/assets"],
                },
                "runtime_package": {
                    "status": "verified",
                    "source_sha256": manifest_payload["components"][
                        "backend_package"
                    ]["sha256"],
                    "installed_sha256": manifest_payload["components"][
                        "backend_package"
                    ]["sha256"],
                    "source_file_count": 93,
                    "installed_file_count": 93,
                    "startup_installed_sha256": manifest_payload["components"][
                        "backend_package"
                    ]["sha256"],
                    "startup_installed_file_count": 93,
                    "current_disk_installed_sha256": manifest_payload[
                        "components"
                    ]["backend_package"]["sha256"],
                    "current_disk_installed_file_count": 93,
                    "import_origin": (
                        "/www/os-agent-system/backend/.venv/lib/python3.12/"
                        "site-packages/os_agent_system/__init__.py"
                    ),
                    "process_id": 4242,
                    "process_started_at": now.isoformat(),
                    "startup_process_started_at": now.isoformat(),
                    "checks": {
                        "live_process_attestation": True,
                        "package_digest": True,
                        "package_file_count": True,
                        "startup_package_digest": True,
                        "startup_package_file_count": True,
                        "current_disk_package_digest": True,
                        "current_disk_package_file_count": True,
                        "within_application_venv": True,
                        "import_origin": True,
                        "startup_import_origin": True,
                    },
                },
                "database_revision": {
                    "status": "verified",
                    "expected": EXPECTED_ALEMBIC_REVISION,
                    "actual": EXPECTED_ALEMBIC_REVISION,
                },
                "release_gate_eligible": True,
            }
        ),
        encoding="utf-8",
    )
    target_receipt_payload = json.loads(
        target_receipt.read_text(encoding="utf-8")
    )
    target_receipt_payload["identity_package"] = {
        **target_receipt_payload["runtime_package"],
        "process_id": 4343,
    }
    target_receipt.write_text(
        json.dumps(target_receipt_payload),
        encoding="utf-8",
    )
    target_receipt.chmod(0o600)
    payload: dict[str, object] = {
        "schema_version": "1.0",
        "release_id": "production-pilot-20260730-01",
        "environment": "production",
        "content": {
            "content_version_id": version.id,
            "label": version.label,
            "workbook_sha256": version.workbook_sha256,
            "assets_sha256": version.assets_sha256,
        },
        "deployment_target": {
            "instance_id": "lhins-fkzfrlxk",
            "public_origin": "https://os.uplinkwolf.cn",
            "application_path": "/",
        },
        "deployment_artifact": {
            "manifest_ref": f"file:{deployment_manifest.resolve()}",
            "manifest_sha256": deployment_manifest_sha256,
            "target_receipt_ref": f"file:{target_receipt.resolve()}",
            "target_receipt_sha256": hashlib.sha256(
                target_receipt.read_bytes()
            ).hexdigest(),
        },
        "gates": gates,
        "authorization": {
            "decision": "approved",
            "publisher_user_id": version.created_by,
            "approved_by": TEST_RELEASE_APPROVER,
            "approved_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=4)).isoformat(),
        },
    }
    authorization = payload["authorization"]
    assert isinstance(authorization, dict)
    authorization["course_id"] = course_id
    return _resign(payload)


def _identity_live_attestation(
    receipt: dict[str, object],
) -> dict[str, object]:
    identity = receipt["identity_package"]
    assert isinstance(identity, dict)
    return {
        "schema_version": "os-agent-identity-attestation-v1",
        "process_id": int(identity["process_id"]) + 1,
        "process_started_at": identity["process_started_at"],
        "package_root": str(Path(str(identity["import_origin"])).parent),
        "import_origin": identity["import_origin"],
        "package_sha256": identity["installed_sha256"],
        "package_file_count": identity["installed_file_count"],
        "startup_package_sha256": identity["startup_installed_sha256"],
        "startup_package_file_count": identity[
            "startup_installed_file_count"
        ],
        "startup_import_origin": identity["import_origin"],
        "startup_process_started_at": identity["process_started_at"],
        "current_disk_package_sha256": identity[
            "current_disk_installed_sha256"
        ],
        "current_disk_package_file_count": identity[
            "current_disk_installed_file_count"
        ],
    }


def _ready_version(database: Database) -> tuple[str, str]:
    with database.session_factory.begin() as session:
        publisher = User(external_subject="operator:test", status="active")
        role = Role(code="admin", name="管理员")
        course = Course(
            id=TEST_RELEASE_COURSE_ID,
            code="OS-RELEASE-FIXTURE",
            title="发布测试课程",
        )
        version = ContentVersion(
            label="v1.9",
            workbook_sha256="b" * 64,
            assets_sha256="c" * 64,
            source_workbook="/fixture/v1.9.xlsx",
            source_assets="/fixture/assets",
            status="approved",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([publisher, role, course, version])
        session.flush()
        version.created_by = publisher.id
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version.id,
        )
        session.add(UserRole(user_id=publisher.id, role_id=role.id))
        return version.id, publisher.id


def test_release_authorization_binds_every_gate_and_exact_content(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    evidence = validate_release_authorization(
        authorization,
        version,
        now=now,
    )

    assert evidence.release_id == "production-pilot-20260730-01"
    assert len(evidence.authorization_file_sha256) == 64

    payload["gates"].pop("backup_restore")  # type: ignore[union-attr]
    _resign(payload)
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)
    assert "release_gate_missing" in {item.code for item in blocked.value.blockers}


def test_release_authorization_rejects_unsigned_or_forged_approval(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization_data = payload["authorization"]
    assert isinstance(authorization_data, dict)
    authorization_data.pop("signature")
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReleaseAuthorizationBlocked) as unsigned:
        validate_release_authorization(authorization, version, now=now)
    assert "release_approval_signature_invalid" in {
        item.code for item in unsigned.value.blockers
    }

    authorization_data["approved_by"] = "arbitrary-operator"
    _resign(payload)
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReleaseAuthorizationBlocked) as forged:
        validate_release_authorization(authorization, version, now=now)
    assert "release_approval_signature_invalid" in {
        item.code for item in forged.value.blockers
    }


def test_release_authorization_rejects_stale_high_risk_evidence(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    payload["gates"]["root_site_regression"]["verified_at"] = (  # type: ignore[index]
        now - timedelta(hours=25)
    ).isoformat()
    _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert "release_gate_stale" in {item.code for item in blocked.value.blockers}


def test_publish_requires_current_authorization_and_records_its_digest(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
        )
    assert {item.code for item in blocked.value.blockers} == {
        "release_authorization_missing"
    }

    with database.session_factory.begin() as session:
        published = publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )
        recorded_digest = published.validation_report["release_authorization"][
            "authorization_file_sha256"
        ]

    with database.session_factory() as session:
        persisted = session.scalar(
            select(ContentVersion).where(ContentVersion.id == version_id)
        )
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "content.publish",
                AuditEvent.actor_user_id == publisher_id,
            )
        )
        assert persisted is not None
        assert persisted.status == "published"
        assert persisted.published_at is not None
        assert len(recorded_digest) == 64
        assert audit is not None
        assert audit.resource_id == version_id
        assert audit.details["authorization_file_sha256"] == recorded_digest


def test_publish_moves_course_pointer_and_keeps_previous_version_readable(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        target = session.get(ContentVersion, version_id)
        assert target is not None
        previous = ContentVersion(
            label="v1.8",
            workbook_sha256="d" * 64,
            assets_sha256="e" * 64,
            source_workbook="/fixture/v1.8.xlsx",
            source_assets="/fixture/v1.8-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
            published_by=publisher_id,
            published_at=now - timedelta(days=1),
        )
        course = Course(code="OS-RELEASE", title="发布切换课程")
        session.add_all([previous, course])
        session.flush()
        course.current_content_version_id = previous.id
        course_id = course.id
        previous_id = previous.id
        payload = _authorization_payload(
            target,
            now=now,
            evidence_dir=tmp_path / "evidence",
            course_id=course_id,
        )

    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with database.session_factory.begin() as session:
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=course_id,
            authorization_path=authorization,
            now=now,
        )

    with database.session_factory() as session:
        course = session.get(Course, course_id)
        previous = session.get(ContentVersion, previous_id)
        audit = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "content.publish")
        )
        assert course is not None
        assert course.current_content_version_id == version_id
        assert previous is not None
        assert previous.status == "published"
        assert audit is not None
        assert audit.details["course_id"] == course_id
        assert audit.details["previous_content_version_id"] == previous_id
        assert (
            session.scalar(select(func.count()).select_from(MasteryInheritanceRun))
            == 0
        )


def test_publish_rejects_authorization_bound_to_another_course(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        target = session.get(ContentVersion, version_id)
        assert target is not None
        authorized_course = Course(code="OS-AUTHORIZED", title="授权课程")
        other_course = Course(code="OS-OTHER", title="其他课程")
        session.add_all([authorized_course, other_course])
        session.flush()
        authorized_course_id = authorized_course.id
        other_course_id = other_course.id
        payload = _authorization_payload(
            target,
            now=now,
            evidence_dir=tmp_path / "evidence",
            course_id=authorized_course_id,
        )

    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=other_course_id,
            authorization_path=authorization,
            now=now,
        )

    assert {item.code for item in blocked.value.blockers} == {
        "release_course_mismatch"
    }
    with database.session_factory() as session:
        target = session.get(ContentVersion, version_id)
        other_course = session.get(Course, other_course_id)
        assert target is not None
        assert target.status == "approved"
        assert other_course is not None
        assert other_course.current_content_version_id is None


def test_publish_rejects_active_user_without_privileged_role(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        unprivileged = User(external_subject="student:test", status="active")
        session.add(unprivileged)
        session.flush()
        unprivileged_id = unprivileged.id
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
        authorization_data = payload["authorization"]
        assert isinstance(authorization_data, dict)
        authorization_data["publisher_user_id"] = unprivileged_id
        _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            session,
            version_id,
            unprivileged_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )

    assert {item.code for item in blocked.value.blockers} == {
        "publisher_not_authorized"
    }


def test_course_scoped_teacher_cannot_publish_content(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        teacher = User(external_subject="teacher:test", status="active")
        role = Role(code="teacher", name="教师")
        session.add_all([teacher, role])
        session.flush()
        session.add(
            UserRole(
                user_id=teacher.id,
                role_id=role.id,
                scope_type="course",
                scope_id="course-fixture",
            )
        )
        teacher_id = teacher.id
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
        authorization_data = payload["authorization"]
        assert isinstance(authorization_data, dict)
        authorization_data["publisher_user_id"] = teacher_id
        _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            session,
            version_id,
            teacher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )

    assert {item.code for item in blocked.value.blockers} == {
        "publisher_not_authorized"
    }


def test_emergency_rollback_moves_only_the_course_pointer_and_keeps_audit(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)
        course = session.get(Course, TEST_RELEASE_COURSE_ID)
        assert version is not None
        assert course is not None
        previous = ContentVersion(
            label="v1.8",
            workbook_sha256="f" * 64,
            assets_sha256="a" * 64,
            source_workbook="/fixture/v1.8.xlsx",
            source_assets="/fixture/v1.8-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
            published_by=publisher_id,
            published_at=now - timedelta(days=1),
        )
        session.add(previous)
        session.flush()
        course.current_content_version_id = previous.id
        previous_id = previous.id
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    with database.session_factory.begin() as session:
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )
    with database.session_factory.begin() as session:
        rolled_back = rollback_content_version(
            session,
            course_id=TEST_RELEASE_COURSE_ID,
            target_content_version_id=previous_id,
            actor_id=publisher_id,
            reason="production health gate failed",
            now=now + timedelta(minutes=1),
        )
        assert rolled_back.current_content_version_id == previous_id

    with database.session_factory() as session:
        current = session.get(ContentVersion, version_id)
        previous = session.get(ContentVersion, previous_id)
        audit = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "content.rollback")
        )
        consumption = session.scalar(
            select(ReleaseConsumption).where(
                ReleaseConsumption.content_version_id == version_id
            )
        )
        assert current is not None
        assert current.status == "published"
        assert current.published_at is not None
        assert previous is not None
        assert previous.status == "published"
        assert audit is not None
        assert audit.resource_type == "course"
        assert audit.resource_id == TEST_RELEASE_COURSE_ID
        assert audit.details["reason"] == "production health gate failed"
        assert audit.details["previous_content_version_id"] == version_id
        assert audit.details["target_content_version_id"] == previous_id
        assert consumption is not None
        assert consumption.rolled_back_at == (
            now + timedelta(minutes=1)
        ).replace(tzinfo=None)


def test_release_authorization_cannot_be_replayed_after_rollback(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)
        course = session.get(Course, TEST_RELEASE_COURSE_ID)
        assert version is not None
        assert course is not None
        previous = ContentVersion(
            label="v1.8-replay",
            workbook_sha256="9" * 64,
            assets_sha256="8" * 64,
            source_workbook="/fixture/v1.8-replay.xlsx",
            source_assets="/fixture/v1.8-replay-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
            published_by=publisher_id,
            published_at=now - timedelta(days=1),
        )
        session.add(previous)
        session.flush()
        course.current_content_version_id = previous.id
        previous_id = previous.id
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with database.session_factory.begin() as session:
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )
    with database.session_factory.begin() as session:
        rollback_content_version(
            session,
            course_id=TEST_RELEASE_COURSE_ID,
            target_content_version_id=previous_id,
            actor_id=publisher_id,
            reason="rollback before replay test",
        )
    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now + timedelta(minutes=1),
        )

    assert {item.code for item in blocked.value.blockers} == {
        "release_authorization_replayed"
    }
    with database.session_factory() as session:
        consumption = session.scalar(select(ReleaseConsumption))
        assert consumption is not None
        assert consumption.rolled_back_at is not None


def test_database_allows_multiple_published_content_versions(
    database: Database,
) -> None:
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        session.add_all(
            [
                ContentVersion(
                    label="published-a",
                    workbook_sha256="1" * 64,
                    assets_sha256="2" * 64,
                    source_workbook="/fixture/a.xlsx",
                    source_assets="/fixture/a-assets",
                    status="published",
                    validation_status="ready",
                    validation_report={},
                    teacher_approved=True,
                    published_at=now,
                ),
                ContentVersion(
                    label="published-b",
                    workbook_sha256="3" * 64,
                    assets_sha256="4" * 64,
                    source_workbook="/fixture/b.xlsx",
                    source_assets="/fixture/b-assets",
                    status="published",
                    validation_status="ready",
                    validation_report={},
                    teacher_approved=True,
                    published_at=now,
                ),
            ]
        )

    with database.session_factory() as session:
        published_versions = list(
            session.scalars(
                select(ContentVersion).where(ContentVersion.status == "published")
            )
        )
    assert len(published_versions) == 2


def test_release_authorization_verifies_referenced_evidence_bytes(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    (evidence_dir / "backup_restore.json").write_text(
        '{"gate":"backup_restore","status":"tampered"}',
        encoding="utf-8",
    )

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert "release_gate_evidence_mismatch" in {
        item.code for item in blocked.value.blockers
    }


def test_release_authorization_parses_only_the_bytes_it_securely_opened(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    original_read_text = Path.read_text

    def reject_second_evidence_read(
        path: Path,
        *args: object,
        **kwargs: object,
    ) -> str:
        if path.resolve().is_relative_to(evidence_dir.resolve()):
            raise AssertionError("verified evidence path was reopened")
        return original_read_text(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", reject_second_evidence_read)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        evidence = validate_release_authorization(
            authorization,
            version,
            now=now,
        )

    assert evidence.release_id == payload["release_id"]


def test_release_authorization_verifies_supporting_evidence_bytes(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    (evidence_dir / "backup_restore.raw.json").write_text(
        '{"status":"tampered"}',
        encoding="utf-8",
    )

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert "release_gate_evidence_semantics_invalid" in {
        item.code for item in blocked.value.blockers
    }


def test_release_authorization_rejects_status_only_gate_receipt(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    receipt_path = evidence_dir / "backup_restore.json"
    receipt_path.write_text(
        '{"gate":"backup_restore","status":"passed"}',
        encoding="utf-8",
    )
    payload["gates"]["backup_restore"]["evidence_sha256"] = hashlib.sha256(  # type: ignore[index]
        receipt_path.read_bytes()
    ).hexdigest()
    _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert "release_gate_evidence_semantics_invalid" in {
        item.code for item in blocked.value.blockers
    }


def test_release_authorization_rejects_non_integer_manifest_file_count(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    manifest_path = evidence_dir / "deployment-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["components"]["backend_runtime"]["file_count"] = "not-an-integer"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    payload["deployment_artifact"]["manifest_sha256"] = hashlib.sha256(  # type: ignore[index]
        manifest_path.read_bytes()
    ).hexdigest()
    _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert {item.code for item in blocked.value.blockers} == {
        "deployment_manifest_component_missing"
    }


def test_release_authorization_requires_verified_target_receipt(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    receipt_path = evidence_dir / "target-deployment-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["effective_nginx"]["checks"]["dedicated_https_server"] = False
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    payload["deployment_artifact"]["target_receipt_sha256"] = hashlib.sha256(  # type: ignore[index]
        receipt_path.read_bytes()
    ).hexdigest()
    _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert {item.code for item in blocked.value.blockers} == {
        "deployment_target_receipt_invalid"
    }


@pytest.mark.parametrize(
    "tamper",
    (
        "runtime_package",
        "identity_package",
        "database_revision",
        "legacy_schema",
    ),
)
def test_release_authorization_binds_effective_runtime_and_database_revision(
    database: Database,
    tmp_path: Path,
    tamper: str,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    evidence_dir = tmp_path / "evidence"
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=evidence_dir,
        )
    receipt_path = evidence_dir / "target-deployment-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if tamper == "runtime_package":
        receipt["runtime_package"]["installed_sha256"] = "d" * 64
    elif tamper == "identity_package":
        receipt["identity_package"]["installed_sha256"] = "d" * 64
    elif tamper == "database_revision":
        receipt["database_revision"]["actual"] = "c4e6a8b2d4f6"
    else:
        receipt["schema_version"] = 1
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    payload["deployment_artifact"]["target_receipt_sha256"] = hashlib.sha256(  # type: ignore[index]
        receipt_path.read_bytes()
    ).hexdigest()
    _resign(payload)
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert {item.code for item in blocked.value.blockers} == {
        "deployment_target_receipt_invalid"
    }


def test_production_release_accepts_another_worker_running_the_same_generation(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from os_agent_system.modules.release import deployment_manifest

    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    receipt_path = tmp_path / "evidence/target-deployment-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    runtime = receipt["runtime_package"]
    monkeypatch.setenv("OS_AGENT_ENVIRONMENT", "production")
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: {
            "schema_version": "os-agent-runtime-attestation-v1",
            "process_id": runtime["process_id"] + 1,
            "process_started_at": runtime["process_started_at"],
            "package_root": str(Path(runtime["import_origin"]).parent),
            "import_origin": runtime["import_origin"],
            "package_sha256": runtime["installed_sha256"],
            "package_file_count": runtime["installed_file_count"],
            "startup_package_sha256": runtime["startup_installed_sha256"],
            "startup_package_file_count": runtime[
                "startup_installed_file_count"
            ],
            "startup_import_origin": runtime["import_origin"],
            "startup_process_started_at": runtime["process_started_at"],
            "current_disk_package_sha256": runtime[
                "current_disk_installed_sha256"
            ],
            "current_disk_package_file_count": runtime[
                "current_disk_installed_file_count"
            ],
            "alembic_revision": EXPECTED_ALEMBIC_REVISION,
            "database_content_asset_sha256s": [],
            "runtime_content_asset_roots": receipt[
                "runtime_content_asset_roots"
            ],
        },
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_live_attestation(receipt),
    )

    evidence = validate_release_authorization(authorization, version, now=now)

    assert evidence.release_id == payload["release_id"]

    changed_identity = _identity_live_attestation(receipt)
    changed_identity["package_sha256"] = "0" * 64
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: changed_identity,
    )
    with pytest.raises(ReleaseAuthorizationBlocked) as identity_blocked:
        validate_release_authorization(authorization, version, now=now)
    assert "deployment_live_runtime_changed" in {
        item.code for item in identity_blocked.value.blockers
    }
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_live_attestation(receipt),
    )

    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: {
            "schema_version": "os-agent-runtime-attestation-v1",
            "process_id": runtime["process_id"] + 2,
            "process_started_at": runtime["process_started_at"],
            "package_root": str(Path(runtime["import_origin"]).parent),
            "import_origin": runtime["import_origin"],
            "package_sha256": runtime["installed_sha256"],
            "package_file_count": runtime["installed_file_count"],
            "startup_package_sha256": runtime["startup_installed_sha256"],
            "startup_package_file_count": runtime[
                "startup_installed_file_count"
            ],
            "startup_import_origin": runtime["import_origin"],
            "startup_process_started_at": runtime["process_started_at"],
            "current_disk_package_sha256": runtime[
                "current_disk_installed_sha256"
            ],
            "current_disk_package_file_count": runtime[
                "current_disk_installed_file_count"
            ],
            "alembic_revision": EXPECTED_ALEMBIC_REVISION,
            "database_content_asset_sha256s": ["c" * 64],
            "runtime_content_asset_roots": receipt[
                "runtime_content_asset_roots"
            ],
        },
    )
    with pytest.raises(ReleaseAuthorizationBlocked) as changed:
        validate_release_authorization(authorization, version, now=now)
    assert "deployment_live_runtime_changed" in {
        item.code for item in changed.value.blockers
    }


def test_prepared_disable_accepts_only_the_exact_published_asset_delta(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from os_agent_system.modules.release import deployment_manifest

    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
        authorization_fields = payload["authorization"]
        assert isinstance(authorization_fields, dict)
        authorization_fields["operation"] = "disable_course_path"
        authorization_fields["path_type"] = "exam_408"
        authorization_fields["reason"] = "disable failed first release smoke"
        _resign(payload)
    authorization = tmp_path / "disable-release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    receipt = json.loads(
        (tmp_path / "evidence/target-deployment-receipt.json").read_text(
            encoding="utf-8"
        )
    )
    runtime = receipt["runtime_package"]
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: {
            "schema_version": "os-agent-runtime-attestation-v1",
            "process_id": runtime["process_id"] + 1,
            "process_started_at": runtime["process_started_at"],
            "package_root": str(Path(runtime["import_origin"]).parent),
            "import_origin": runtime["import_origin"],
            "package_sha256": runtime["installed_sha256"],
            "package_file_count": runtime["installed_file_count"],
            "startup_package_sha256": runtime["startup_installed_sha256"],
            "startup_package_file_count": runtime[
                "startup_installed_file_count"
            ],
            "startup_import_origin": runtime["import_origin"],
            "startup_process_started_at": runtime["process_started_at"],
            "current_disk_package_sha256": runtime[
                "current_disk_installed_sha256"
            ],
            "current_disk_package_file_count": runtime[
                "current_disk_installed_file_count"
            ],
            "alembic_revision": EXPECTED_ALEMBIC_REVISION,
            "database_content_asset_sha256s": receipt[
                "required_content_asset_sha256s"
            ],
            "runtime_content_asset_roots": receipt[
                "runtime_content_asset_roots"
            ],
        },
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_live_attestation(receipt),
    )

    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        evidence = validate_release_authorization(
            authorization,
            version,
            now=now,
            expected_operation="disable_course_path",
            expected_path_type="exam_408",
            expected_reason="disable failed first release smoke",
            require_live_runtime=True,
        )

    assert evidence.operation == "disable_course_path"


def test_production_release_rejects_a_live_worker_running_different_code(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from os_agent_system.modules.release import deployment_manifest

    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    receipt_path = tmp_path / "evidence/target-deployment-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    runtime = receipt["runtime_package"]
    monkeypatch.setenv("OS_AGENT_ENVIRONMENT", "production")
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: {
            "schema_version": "os-agent-runtime-attestation-v1",
            "process_id": runtime["process_id"] + 1,
            "process_started_at": runtime["process_started_at"],
            "package_root": str(Path(runtime["import_origin"]).parent),
            "import_origin": runtime["import_origin"],
            "package_sha256": "0" * 64,
            "package_file_count": runtime["installed_file_count"],
            "startup_package_sha256": runtime["startup_installed_sha256"],
            "startup_package_file_count": runtime[
                "startup_installed_file_count"
            ],
            "startup_import_origin": runtime["import_origin"],
            "startup_process_started_at": runtime["process_started_at"],
            "current_disk_package_sha256": "0" * 64,
            "current_disk_package_file_count": runtime[
                "current_disk_installed_file_count"
            ],
            "alembic_revision": EXPECTED_ALEMBIC_REVISION,
            "database_content_asset_sha256s": [],
            "runtime_content_asset_roots": receipt[
                "runtime_content_asset_roots"
            ],
        },
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_live_attestation(receipt),
    )

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert "deployment_live_runtime_changed" in {
        item.code for item in blocked.value.blockers
    }


def test_release_authorization_rejects_group_or_world_writable_file(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, _ = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")
    authorization.chmod(0o666)

    with pytest.raises(ReleaseAuthorizationBlocked) as blocked:
        validate_release_authorization(authorization, version, now=now)

    assert {item.code for item in blocked.value.blockers} == {
        "release_authorization_permissions"
    }


def test_publish_does_not_require_previous_content_version_to_be_rolled_back(
    database: Database,
    tmp_path: Path,
) -> None:
    version_id, publisher_id = _ready_version(database)
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        previous = ContentVersion(
            label="v1.8",
            workbook_sha256="d" * 64,
            assets_sha256="e" * 64,
            source_workbook="/fixture/v1.8.xlsx",
            source_assets="/fixture/assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
            published_by=publisher_id,
            published_at=now - timedelta(days=1),
        )
        course = session.get(Course, TEST_RELEASE_COURSE_ID)
        assert course is not None
        session.add(previous)
        session.flush()
        course.current_content_version_id = previous.id
        version = session.get(ContentVersion, version_id)
        assert version is not None
        payload = _authorization_payload(
            version,
            now=now,
            evidence_dir=tmp_path / "evidence",
        )
    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with database.session_factory.begin() as session:
        publish_content_version(
            session,
            version_id,
            publisher_id,
            course_id=TEST_RELEASE_COURSE_ID,
            authorization_path=authorization,
            now=now,
        )

    with database.session_factory() as session:
        course = session.get(Course, TEST_RELEASE_COURSE_ID)
        persisted_previous = session.get(ContentVersion, previous.id)
        assert course is not None
        assert course.current_content_version_id == version_id
        assert persisted_previous is not None
        assert persisted_previous.status == "published"
