from __future__ import annotations

import hashlib
import json
import shutil
from types import SimpleNamespace

import pytest
from scripts.original_408 import prepare_feedback_evaluation as preparation
from scripts.original_408 import run_feedback_evaluation as execution
from scripts.original_408.run_feedback_evaluation import (
    CANARY,
    EvaluationBudget,
    require_no_prior_canary_failure,
)

from os_agent_system.modules.ai.gateway import ModelResponse


def prior_budget(tmp_path):
    path = tmp_path / "calls.jsonl"
    budget = EvaluationBudget(path, "a" * 64)
    for i in range(4):
        number = budget.reserve(f"case{i}", "prior prompt", "canary")
        budget.append(
            {
                "event": "call_finished",
                "call_number": number,
                "case_id": f"case{i}",
                "status": "valid",
            }
        )
    prior = {
        "line_count": 8,
        "packet_sha256": "a" * 64,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    return path, prior


def test_revision_keeps_prior_cost_numbers_and_global_unknown_hold(tmp_path) -> None:
    path, prior = prior_budget(tmp_path)
    budget = EvaluationBudget(path, "b" * 64, prior)
    old_cost = budget.reserved_cny
    assert len(budget.starts) == 4 and old_cost > 0
    number = budget.reserve("case0", "revised prompt", "canary")
    assert number == 5 and budget.reserved_cny > old_cost
    with pytest.raises(ValueError, match="Unknown provider outcome"):
        budget.reserve("different-case", "prompt", "canary")
    budget.append(
        {"event": "call_finished", "call_number": number, "case_id": "case0", "status": "valid"}
    )
    restored = EvaluationBudget(path, "b" * 64, prior)
    assert len(restored.starts) == 5
    with pytest.raises(ValueError, match="cannot be automatically repeated"):
        restored.reserve("case0", "again", "canary")


def test_revision_cannot_reset_prefix_or_cumulative_canary_limit(tmp_path) -> None:
    path, prior = prior_budget(tmp_path)
    with pytest.raises(ValueError, match="immutable ledger prefix"):
        EvaluationBudget(path, "b" * 64, {**prior, "sha256": "0" * 64})
    with pytest.raises(ValueError, match="immutable ledger prefix"):
        EvaluationBudget(path, "b" * 64, {**prior, "line_count": 0})
    budget = EvaluationBudget(path, "b" * 64, prior)
    for i in range(20):
        number = budget.reserve(f"new{i}", "prompt", "canary")
        budget.append({"event": "call_finished", "call_number": number})
    assert len(budget.starts) == 24
    with pytest.raises(ValueError, match="Canary 24"):
        budget.reserve("later", "prompt", "canary")


def test_probe_keeps_all_eighteen_prior_charges_and_only_six_canary_slots(tmp_path) -> None:
    path, prior = prior_budget(tmp_path)
    revised = EvaluationBudget(path, "b" * 64, prior)
    for i in range(14):
        number = revised.reserve(f"revised{i}", "prompt", "canary")
        revised.append({"event": "call_finished", "call_number": number, "status": "valid"})
    prefix = path.read_bytes()
    prior_probe = {
        "line_count": 36,
        "packet_sha256": "a" * 64,
        "r2_packet_sha256": "b" * 64,
        "revision": "semantic_probe_r3",
        "sha256": hashlib.sha256(prefix).hexdigest(),
    }
    for changed in (
        {"line_count": 0}, {"sha256": "0" * 64}, {"revision": "other"},
        {"packet_sha256": "0" * 64}, {"r2_packet_sha256": "0" * 64},
    ):
        with pytest.raises(ValueError, match="immutable ledger prefix"):
            EvaluationBudget(path, "c" * 64, {**prior_probe, **changed})
    probe = EvaluationBudget(path, "c" * 64, prior_probe)
    old_cost = probe.reserved_cny
    for i in range(6):
        number = probe.reserve(f"probe{i}", "prompt", "canary")
        assert number == 19 + i
        probe.append({"event": "call_finished", "call_number": number, "status": "valid"})
    assert len(probe.starts) == 24 and probe.reserved_cny > old_cost
    assert path.read_bytes().startswith(prefix)
    with pytest.raises(ValueError, match="Canary 24"):
        probe.reserve("extra", "prompt", "canary")


def test_rejection_diagnostics_store_categories_not_failed_body() -> None:
    text = '{"private_looking_marker":"NEVER_PERSIST_THIS"}'
    result = execution.feedback_rejection(text, "source", {"source"})
    assert result["code"] == "schema_validation"
    assert "NEVER_PERSIST_THIS" not in json.dumps(result)
    output = {
        "schema_version": "exam-answer-feedback-v1",
        "points": [
            {
                "source_id": "source",
                "completed_points": [],
                "missing_problems": [],
                "reasons": ["grounded"],
                "next_step": "check",
                "evidence_refs": ["foreign"],
            }
        ],
    }
    assert execution.feedback_rejection(json.dumps(output), "source", {"source"}) == {
        "code": "invalid_evidence_reference",
        "types": [],
    }


def test_revised_driver_real_material_fake_calls_and_resume(tmp_path, monkeypatch) -> None:
    original_output = preparation.OUTPUT
    output = tmp_path / "evaluation"
    revision = output / "feedback-canary-r2"
    (output / "course").mkdir(parents=True)
    shutil.copyfile(
        original_output / "course" / preparation.WORKBOOK_NAME,
        output / "course" / preparation.WORKBOOK_NAME,
    )
    shutil.copyfile(
        original_output / "feedback-eval-packet.json", output / "feedback-eval-packet.json"
    )
    old_sha = preparation.digest(output / "feedback-eval-packet.json")
    budget = EvaluationBudget(output / "feedback-provider-ledger.jsonl", old_sha)
    for i in range(4):
        number = budget.reserve(f"old{i}", "old", "canary")
        budget.append(
            {
                "event": "call_finished",
                "call_number": number,
                "case_id": f"old{i}",
                "status": "valid",
            }
        )
    prefix = (output / "feedback-provider-ledger.jsonl").read_bytes()
    prior = {
        "line_count": 8,
        "packet_sha256": old_sha,
        "sha256": hashlib.sha256(prefix).hexdigest(),
    }
    monkeypatch.setattr(preparation, "OUTPUT", output)
    monkeypatch.setattr(preparation, "REVISION_OUTPUT", revision)
    monkeypatch.setattr(execution, "OUTPUT", output)
    monkeypatch.setattr(execution, "REVISION_OUTPUT", revision)
    prepared = preparation.prepare_canary_revision(current_user_authorized=True)
    approval = {
        "approved": True,
        "packet_sha256": prepared["packet_sha256"],
        "max_calls": 360,
        "max_cny": 10,
        "phase": "canary_only",
        "canary_max_total_calls": 24,
        "prior_ledger": prior,
    }
    (revision / "feedback-model-approval.json").write_text(json.dumps(approval))
    monkeypatch.setattr(
        execution,
        "Settings",
        lambda: SimpleNamespace(
            model_provider="qwen",
            model_base_model="qwen3.8-flash",
            model_max_completion_tokens=4096,
            model_thinking_budget_tokens=2048,
        ),
    )
    calls = []

    class Gateway:
        def __init__(self, _settings):
            pass

        def generate(self, request):
            payload = json.loads(request.input_text.split("\nReturn only valid JSON")[0])
            source = payload["questions"][0]["source_id"]
            calls.append(source)
            schema = payload["output_schema"]
            assert schema["properties"]["points"]["maxItems"] == 1
            assert schema["$defs"]["FeedbackPoint"]["properties"]["source_id"]["enum"] == [source]
            response = {
                "schema_version": "exam-answer-feedback-v1",
                "points": [
                    {
                        "source_id": source,
                        "completed_points": [],
                        "missing_problems": [],
                        "reasons": ["Offline protocol only"],
                        "next_step": "Still needs real quality review",
                        "evidence_refs": [source],
                    }
                ],
            }
            return ModelResponse(
                text="invalid JSON" if len(calls) in (1, 3) else json.dumps(response),
                citations=(),
                no_hit=False,
                request_id=f"fake-{len(calls)}",
                usage={},
            )

        def close(self):
            pass

    monkeypatch.setattr(execution, "QwenModelGateway", Gateway)
    with pytest.raises(ValueError, match="no expansion"):
        execution.run(revision, "expanded", current_user_authorized=True)
    result = execution.run(revision, "canary", current_user_authorized=True)
    assert len(calls) == 14 and result["cases_completed"] == 12
    assert result["provider_calls"] == 18
    assert (output / "feedback-provider-ledger.jsonl").read_bytes().startswith(prefix)
    assert preparation.digest(output / "feedback-eval-packet.json") == old_sha
    execution.run(revision, "canary", current_user_authorized=True)
    assert len(calls) == 14
    with pytest.raises(ValueError, match="do not replace"):
        preparation.prepare_canary_revision(current_user_authorized=True)
    r2_bytes = (revision / "feedback-eval-packet.json").read_bytes()
    prefix18 = (output / "feedback-provider-ledger.jsonl").read_bytes()
    probe = output / "feedback-semantic-probe-r3"
    monkeypatch.setattr(preparation, "PROBE_OUTPUT", probe)
    monkeypatch.setattr(execution, "PROBE_OUTPUT", probe)
    probe_packet = preparation.prepare_canary_revision(
        current_user_authorized=True, semantic_probe=True
    )
    assert probe_packet["cases"] == 3
    approved_probe = {
        **approval,
        "packet_sha256": probe_packet["packet_sha256"],
        "phase": "semantic_probe_only",
        "max_new_calls": 6,
        "prior_ledger": {
            **prior,
            "line_count": 36,
            "sha256": hashlib.sha256(prefix18).hexdigest(),
            "r2_packet_sha256": prepared["packet_sha256"],
            "revision": "semantic_probe_r3",
        },
    }
    (probe / "feedback-model-approval.json").write_text(json.dumps(approved_probe))
    with pytest.raises(ValueError, match="no expansion"):
        execution.run(probe, "expanded", current_user_authorized=True)
    with pytest.raises(ValueError, match="Unknown evaluation phase"):
        execution.run(probe, "bypass", current_user_authorized=True)
    with pytest.raises(ValueError, match="action-level"):
        execution.run(probe, "canary")
    assert len(calls) == 14
    result = execution.run(probe, "canary", current_user_authorized=True)
    assert result["cases_completed"] == 3 and result["provider_calls"] == 21
    assert len(calls) == 17
    execution.run(probe, "canary", current_user_authorized=True)
    assert len(calls) == 17
    assert (output / "feedback-provider-ledger.jsonl").read_bytes().startswith(prefix18)
    assert (revision / "feedback-eval-packet.json").read_bytes() == r2_bytes
    assert preparation.digest(output / "feedback-eval-packet.json") == old_sha
    with pytest.raises(ValueError, match="do not replace"):
        preparation.prepare_canary_revision(current_user_authorized=True, semantic_probe=True)


def test_failed_canary_blocks_later_cases_on_resume() -> None:
    with pytest.raises(ValueError, match="durable HOLD"):
        require_no_prior_canary_failure(
            {"cases": [{"case_id": CANARY[0], "status": "invalid_after_one_repair"}]}
        )
    require_no_prior_canary_failure({"cases": [{"case_id": CANARY[0], "status": "completed"}]})


def test_unknown_outcome_repair_and_resume_caps(tmp_path) -> None:
    ledger = EvaluationBudget(tmp_path / "calls.jsonl", "a" * 64)
    n = ledger.reserve("case", "prompt", "canary")
    with pytest.raises(ValueError, match="Unknown provider outcome"):
        ledger.reserve("case", "prompt", "canary")
    ledger.append(
        {
            "event": "call_finished",
            "call_number": n,
            "case_id": "case",
            "status": "invalid_format_or_citation",
        }
    )
    m = ledger.reserve("case", "repair", "canary")
    ledger.append(
        {
            "event": "call_finished",
            "call_number": m,
            "case_id": "case",
            "status": "invalid_format_or_citation",
        }
    )
    restored = EvaluationBudget(tmp_path / "calls.jsonl", "a" * 64)
    assert len(restored.starts) == 2 and restored.reserved_cny > 0
    with pytest.raises(ValueError, match="already consumed"):
        restored.reserve("case", "more", "canary")
    with pytest.raises(ValueError, match="packet changed"):
        EvaluationBudget(tmp_path / "calls.jsonl", "b" * 64)


def test_total_canary_and_money_caps(tmp_path) -> None:
    ledger = EvaluationBudget(tmp_path / "calls.jsonl", "a" * 64)
    for i in range(24):
        n = ledger.reserve(f"case{i}", "short", "canary")
        ledger.append({"event": "call_finished", "call_number": n})
    with pytest.raises(ValueError, match="Canary 24"):
        ledger.reserve("later", "short", "canary")
    with pytest.raises(ValueError, match="10-CNY"):
        ledger.reserve("huge", "x" * 20_000_000, "expanded")
    ledger.rows.extend(
        {
            "event": "call_started",
            "packet_sha256": "a" * 64,
            "case_id": str(i),
            "call_number": i + 25,
            "phase": "expanded",
            "reserved_cny": 0.01,
        }
        for i in range(336)
    )
    ledger.rows.extend(
        {
            "event": "call_finished",
            "call_number": i + 25,
            "packet_sha256": "a" * 64,
            "case_id": str(i),
            "status": "valid",
        }
        for i in range(336)
    )
    with pytest.raises(ValueError, match="360-request"):
        ledger.reserve("later", "short", "expanded")
