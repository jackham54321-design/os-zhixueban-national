import json
import sys
from types import SimpleNamespace

import pytest

from scripts.global_course_agent import model_smoke as smoke


def test_preparation_is_offline_and_does_not_read_model_configuration(
    monkeypatch, tmp_path
):
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "configuration/provider touched during offline preparation"
        )

    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(smoke, "QwenModelGateway", forbidden)
    output = tmp_path / "manifest.json"
    monkeypatch.setattr(sys, "argv", ["smoke", "prepare", "--output", str(output)])
    smoke.main()
    manifest = json.loads(output.read_text())
    assert manifest["calls"] == 26 and manifest["automatic_retries"] == 0
    assert manifest["reserved_yuan_at_documented_peak"] < 5
    assert max(c["input_bytes"] for c in manifest["cases"]) <= 60000
    assert "input_text" not in output.read_text()


def test_run_without_action_parameters_stops_before_credentials_or_network(
    monkeypatch, tmp_path
):
    def forbidden(*args, **kwargs):
        raise AssertionError("configuration/provider touched without action parameters")

    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(smoke, "QwenModelGateway", forbidden)
    monkeypatch.setattr(
        sys, "argv", ["smoke", "run", "--output", str(tmp_path / "out.json")]
    )
    with pytest.raises(SystemExit, match="explicitly approved"):
        smoke.main()


def test_changed_manifest_stops_before_configuration_and_network(monkeypatch, tmp_path):
    manifest = tmp_path / "changed.json"
    manifest.write_text("{}")

    def forbidden(*args, **kwargs):
        raise AssertionError("configuration read despite changed manifest")

    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke",
            "run",
            "--output",
            str(tmp_path / "out.json"),
            "--env-file",
            str(tmp_path / "not-read.env"),
            "--approved-cap-yuan",
            "5",
            "--approved-manifest",
            str(manifest),
        ],
    )
    with pytest.raises(SystemExit, match="differ from the approved manifest"):
        smoke.main()


def record_previous_attempts(tmp_path):
    (tmp_path / "smoke-results-previous.json").write_text(
        json.dumps(
            {
                "models": smoke.MODELS,
                "attempted_calls": 2,
                "max_output_tokens": smoke.MAX_OUTPUT,
                "cases": [
                    {"input_bytes": 1000, "purpose": "global_course_qa"},
                    {"input_bytes": 1000, "purpose": "global_course_qa_complex"},
                ],
            }
        )
    )


def test_failed_attempts_reduce_remaining_request_allowance_before_reading_credentials(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(smoke, "EVIDENCE_ROOT", tmp_path)
    manifest = tmp_path / "manifest.json"
    monkeypatch.setattr(sys, "argv", ["smoke", "prepare", "--output", str(manifest)])
    smoke.main()
    record_previous_attempts(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("configuration read despite exhausted request allowance")

    monkeypatch.setattr(smoke, "Settings", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke",
            "run",
            "--output",
            str(tmp_path / "smoke-results-next.json"),
            "--env-file",
            str(tmp_path / "not-read.env"),
            "--approved-cap-yuan",
            "5",
            "--approved-manifest",
            str(manifest),
        ],
    )
    with pytest.raises(SystemExit, match="exceeds the approved cap"):
        smoke.main()


def test_remaining24_stops_on_first_error_and_records_usage_without_retry(
    monkeypatch, tmp_path
):
    from os_agent_system.modules.ai.qwen import ModelGatewayError

    monkeypatch.setattr(smoke, "EVIDENCE_ROOT", tmp_path)
    manifest = tmp_path / "remaining24.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke",
            "prepare",
            "--exclude-case",
            "process-states",
            "--output",
            str(manifest),
        ],
    )
    smoke.main()
    record_previous_attempts(tmp_path)
    env = tmp_path / "synthetic.env"
    env.write_text("# fixture; no real credential")
    monkeypatch.setattr(smoke, "Settings", lambda **kwargs: SimpleNamespace())
    observed = []

    class OfflineFailingGateway:
        def __init__(self, settings):
            pass

        def generate(self, request):
            observed.append(request.purpose)
            raise ModelGatewayError("provider_http_error", 403)

        def close(self):
            pass

    monkeypatch.setattr(smoke, "QwenModelGateway", OfflineFailingGateway)
    output = tmp_path / "smoke-results-next.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke",
            "run",
            "--exclude-case",
            "process-states",
            "--output",
            str(output),
            "--env-file",
            str(env),
            "--approved-cap-yuan",
            "5",
            "--approved-manifest",
            str(manifest),
        ],
    )
    with pytest.raises(SystemExit):
        smoke.main()
    report = json.loads(output.read_text())
    assert observed == ["global_course_qa"]
    assert report["attempted_calls"] == 1 and report["previous_attempts"] == 2
    assert report["failure"]["http_status"] == 403


def test_qwen_only_plan_excludes_blocked_strong_model_without_adding_new_cases(
    monkeypatch, tmp_path
):
    output = tmp_path / "qwen.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke",
            "prepare",
            "--exclude-case",
            "process-states",
            "--purpose",
            "global_course_qa",
            "--purpose",
            "global_course_memory",
            "--output",
            str(output),
        ],
    )
    smoke.main()
    data = json.loads(output.read_text())
    assert data["calls"] == 13
    assert all(c["model"] == "qwen3.8-flash" for c in data["cases"])
    assert "process-states" not in {c["id"] for c in data["cases"]}
