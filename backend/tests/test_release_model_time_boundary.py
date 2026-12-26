"""Actual model evidence must remain fresh at release evaluation, not only review."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from os_agent_system.modules.release.assessment import (
    FORMAL_RELEASE_CONTRACT,
    GATE_REQUIRED_CHECKS,
    _gate_blockers,
)


@pytest.mark.parametrize(
    ("elapsed", "rejected"),
    [
        (timedelta(days=6), False),
        (timedelta(days=7), False),
        (timedelta(days=7, microseconds=1), True),
        (timedelta(days=9), True),
    ],
)
def test_model_call_age_is_measured_at_release_evaluation(
    tmp_path: Path,
    elapsed: timedelta,
    rejected: bool,
) -> None:
    call_at = datetime(2026, 10, 5, 15, 24, 5, 646759, tzinfo=UTC)
    reviewed_at = call_at + timedelta(days=3)
    now = call_at + elapsed
    source = {
        "verified_at_utc": reviewed_at.isoformat(),
        "current_configuration_observed_at": reviewed_at.isoformat(),
        "historical_actual_call_checked_at": call_at.isoformat(),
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
                "created_at": call_at.isoformat(),
                "updated_at": call_at.isoformat(),
            }
        ],
    }
    raw = tmp_path / "model-source.json"
    raw.write_text(json.dumps(source))
    raw.chmod(0o600)
    evidence = {
        "schema_version": 2,
        "source": "os-agent-release-gate-attestation",
        "gate": "production_qwen_models",
        "status": "passed",
        "checked_at": reviewed_at.isoformat(),
        "deployment_target": {
            "instance_id": "lhins-fkzfrlxk",
            "public_origin": "https://os.uplinkwolf.cn",
            "application_path": "/",
        },
        "checks": {name: True for name in GATE_REQUIRED_CHECKS["production_qwen_models"]},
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
                    "evidence_ref": "file:" + str(raw),
                    "evidence_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
                }
            ],
        },
    }
    gate_file = tmp_path / "model-gate.json"
    gate_file.write_text(json.dumps(evidence))
    gate_file.chmod(0o600)
    payload = {
        "authorization": {"release_contract": FORMAL_RELEASE_CONTRACT},
        "gates": {
            "production_qwen_models": {
                "status": "passed",
                "verified_at": reviewed_at.isoformat(),
                "evidence_ref": "file:" + str(gate_file),
                "evidence_sha256": hashlib.sha256(gate_file.read_bytes()).hexdigest(),
            }
        },
    }
    blockers = _gate_blockers(payload, now, tmp_path)
    # Other gates are intentionally absent; this is not a claim of full GO.
    model_blockers = [b for b in blockers if "production_qwen_models" in b.message]
    assert bool(model_blockers) is rejected
