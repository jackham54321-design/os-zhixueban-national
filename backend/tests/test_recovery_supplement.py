from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_course_current_deployment_manifest import recovery_fixture

from os_agent_system.modules.operations import recovery_supplement as recovery
from os_agent_system.modules.release.deployment_manifest import build_deployment_manifest
from os_agent_system.modules.release.prepare_cli import write_receipt


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_file(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    path.chmod(0o600)
    return {"path": str(path)}


@pytest.fixture
def initial_case(tmp_path):
    project, kwargs, materials = recovery_fixture(tmp_path)
    manifest = build_deployment_manifest(project, **kwargs)
    manifest_ref = json_file(tmp_path / "manifest.json", manifest)
    backup_ref = json_file(
        tmp_path / "backup.json",
        {
            "schema_version": 1,
            "backup_id": "backup-id",
            "format": "postgresql-custom",
            "alembic_revision": "old-revision",
            "dump": {
                "sha256": sha(materials["database_dump"]),
                "size_bytes": materials["database_dump"].stat().st_size,
            },
        },
    )
    # Actual operations.restore.run_restore_check shape, not a new top-level revision field.
    restore_ref = json_file(
        tmp_path / "restore.json",
        {
            "status": "isolated_database_restored",
            "backup_id": "backup-id",
            "database": {"alembic_revision": "old-revision"},
            "database_restore_within_component_ceiling": True,
            "release_gate_eligible": False,
        },
    )
    evidence = {
        "build_inputs": {
            "project_root": str(project),
            "consent_document": str(kwargs["consent_document"]),
            "content_workbook": str(kwargs["content_workbook"]),
            "content_assets": str(kwargs["content_assets"]),
            "content_asset_roots": [],
            "teacher_approval": None,
            "course_current_recovery": {name: str(path) for name, path in materials.items()},
        },
        "deployment_manifest": manifest_ref,
        "backup_manifest": backup_ref,
        "restore_receipt": restore_ref,
        "synthetic": True,
    }
    return evidence, manifest, materials


@pytest.fixture
def transition_case(tmp_path, initial_case):
    evidence, manifest, materials = initial_case
    initial_path = tmp_path / "initial.json"
    initial = recovery.build_initial_recovery_receipt(initial_path, evidence=evidence)
    target_ref = json_file(
        tmp_path / "target.json",
        {
            "schema_version": 2,
            "source": "os-agent-target-deployment-verification",
            "status": "passed",
            "release_gate_eligible": True,
            "deployment_target": manifest["deployment_target"],
            "source_manifest_sha256": sha(tmp_path / "manifest.json"),
            "content_binding": manifest["content_binding"],
            "component_matches": {name: True for name in manifest["components"]},
        },
    )
    shared = {
        "course_id": "course-id",
        "source_content_version_id": "old-version",
        "target_content_version_id": "new-version",
        "expected_pointer_version_id": "old-version",
        "expected_active_binding_id": "old-binding",
        "expected_draft_binding_id": "new-binding",
        "workbook_sha256": manifest["content_binding"]["workbook_sha256"],
        "assets_sha256": manifest["content_binding"]["assets_sha256"],
        "materialization_sha256": "a" * 64,
        "approval_sha256": None,
        "target_receipt_sha256": sha(tmp_path / "target.json"),
        "expires_at": datetime.now(UTC).isoformat(),
        "publisher_user_id": "publisher-id",
        "approved_by": "authorized-operator",
    }
    disable = {
        **shared,
        "prepared_id": "disable-id",
        "operation": "disable_course_current",
        "paired_prepared_id": None,
        "release_id": "disable-release",
        "request_id": "prepare-disable",
        "authorization_sha256": "b" * 64,
    }
    positive = {
        **shared,
        "prepared_id": "positive-id",
        "operation": "publish_course_current",
        "paired_prepared_id": "disable-id",
        "release_id": "positive-release",
        "request_id": "prepare-positive",
        "authorization_sha256": "c" * 64,
    }
    for name, payload in (("disable", disable), ("positive", positive)):
        # Exercise Task5's real disk writer: raw JSON, no outer wrapper and no mutable state.
        raw = json.dumps(payload)
        write_receipt(tmp_path / f"{name}.json", raw, hashlib.sha256(raw.encode()).hexdigest())
    execution_ref = json_file(
        tmp_path / "execution.json",
        {
            "operation": "publish_course_current",
            "course_id": "course-id",
            "binding_id": "new-binding",
            "content_version_id": "new-version",
            "state": "consumed",
            "consumed_at": datetime.now(UTC).isoformat(),
            "replayed": False,
            "prepared_id": "positive-id",
            "paired_prepared_id": "disable-id",
            "prepared_receipt_sha256": sha(tmp_path / "positive.json"),
            "paired_disable_receipt_sha256": sha(tmp_path / "disable.json"),
            "paired_disable_state": "armed",
            "paired_disable_binding_id": "new-binding",
        },
    )
    supplement_evidence = {
        "prepared_disable_receipt": {"path": str(tmp_path / "disable.json")},
        "positive_prepared_receipt": {"path": str(tmp_path / "positive.json")},
        "target_deployment_receipt": target_ref,
        "transition_execution_receipt": execution_ref,
        "synthetic": True,
    }
    return initial_path, initial, supplement_evidence, materials


@pytest.mark.parametrize("mixed_pair", [False, True])
def test_exam408_recovery_chain_requires_matching_disable_path(
    tmp_path, transition_case, mixed_pair
):
    initial_path, _initial, evidence, _materials = transition_case
    for key, operation in (
        ("positive_prepared_receipt", "publish_exam_408"),
        (
            "prepared_disable_receipt",
            "disable_course_current" if mixed_pair else "disable_exam_408",
        ),
    ):
        path = Path(evidence[key]["path"])
        payload = json.loads(path.read_text())
        payload["operation"] = operation
        path.write_text(json.dumps(payload))
    execution_path = Path(evidence["transition_execution_receipt"]["path"])
    execution = json.loads(execution_path.read_text())
    execution.update(
        operation="publish_exam_408",
        prepared_receipt_sha256=sha(Path(evidence["positive_prepared_receipt"]["path"])),
        paired_disable_receipt_sha256=sha(Path(evidence["prepared_disable_receipt"]["path"])),
    )
    execution_path.write_text(json.dumps(execution))
    output = tmp_path / "exam408-supplement.json"
    if mixed_pair:
        with pytest.raises(ValueError, match="prepared disable pair"):
            recovery.build_recovery_supplement(initial_path, output, evidence=evidence)
    else:
        recovery.build_recovery_supplement(initial_path, output, evidence=evidence)
        assert recovery.verify_recovery_chain(initial_path, [output])["chain_length"] == 2


def test_real_manifest_and_bare_prepared_dtos_form_multistep_chain(tmp_path, transition_case):
    initial_path, initial, evidence, _materials = transition_case
    assert initial["receipt_sha256"] == sha(initial_path)
    previous = []
    for index in range(3):
        path = tmp_path / f"supplement-{index}.json"
        built = recovery.build_recovery_supplement(
            initial_path,
            path,
            evidence=evidence,
            previous_receipt_paths=previous,
        )
        assert built["receipt_sha256"] == sha(path)
        assert built["initial_receipt_sha256"] == sha(initial_path)
        assert path.stat().st_mode & 0o777 == 0o600
        previous.append(path)
    result = recovery.verify_recovery_chain(initial_path, previous)
    assert result["chain_length"] == 4
    assert result["synthetic"] is True
    assert result["release_gate_eligible"] is False
    assert "fixture-non_secret_env" not in initial_path.read_text()
    assert "materialization_sha256" not in previous[0].read_text()  # referenced, not copied
    with pytest.raises(ValueError):
        recovery.verify_recovery_chain(initial_path, list(reversed(previous)))


@pytest.mark.parametrize(
    "drift",
    [
        "dump",
        "frontend",
        "units",
        "backup",
        "restore",
        "teacher",
        "extra_evidence",
    ],
)
def test_initial_rejects_missing_changed_or_wrong_evidence(tmp_path, initial_case, drift):
    evidence, _manifest, materials = initial_case
    if drift == "dump":
        materials["database_dump"].write_text("changed")
    elif drift in {"frontend", "units"}:
        project = tmp_path / "project"
        path = (
            project / "web/dist/index.html"
            if drift == "frontend"
            else project / "infra/systemd/os-agent-identity.service"
        )
        path.write_text("changed")
    elif drift == "backup":
        json_file(tmp_path / "backup.json", {"schema_version": 1})
    elif drift == "restore":
        restore = json.loads((tmp_path / "restore.json").read_text())
        restore["backup_id"] = "another-backup"
        json_file(tmp_path / "restore.json", restore)
    elif drift == "teacher":
        evidence["build_inputs"]["teacher_approval"] = str(tmp_path / "fake-approval.json")
        json_file(tmp_path / "fake-approval.json", {"approved": True})
    else:
        evidence["private_body"] = "do not serialize"
    with pytest.raises(ValueError):
        recovery.build_initial_recovery_receipt(tmp_path / "refused.json", evidence=evidence)
    assert not (tmp_path / "refused.json").exists()


@pytest.mark.parametrize(
    "drift",
    [
        "pair",
        "disable_course",
        "disable_target",
        "content_hash",
        "draft",
        "operation",
        "target",
        "target_manifest",
        "target_components",
        "wrapper",
        "synthetic",
        "mutable_state",
        "cross_pair",
        "disable_bytes",
        "unarmed",
        "armed_binding",
    ],
)
def test_supplement_rejects_mismatched_real_dtos(tmp_path, transition_case, drift):
    initial_path, _initial, evidence, _materials = transition_case
    file = tmp_path / "disable.json"
    value = json.loads(file.read_text())
    if drift == "pair":
        file = tmp_path / "positive.json"
        value = json.loads(file.read_text())
        value["paired_prepared_id"] = "another-disable"
    elif drift == "disable_course":
        value["course_id"] = "another-course"
    elif drift == "disable_target":
        value["target_content_version_id"] = "another-version"
    elif drift == "content_hash":
        value["workbook_sha256"] = "f" * 64
    elif drift in {"draft", "operation", "unarmed", "armed_binding"}:
        file = tmp_path / "execution.json"
        value = json.loads(file.read_text())
        key = {
            "draft": "binding_id",
            "operation": "operation",
            "unarmed": "paired_disable_state",
            "armed_binding": "paired_disable_binding_id",
        }[drift]
        value[key] = "wrong"
    elif drift.startswith("target"):
        file = tmp_path / "target.json"
        value = json.loads(file.read_text())
        if drift == "target":
            value["deployment_target"]["instance_id"] = "other-instance"
        elif drift == "target_manifest":
            value["source_manifest_sha256"] = "f" * 64
        else:
            value["component_matches"].pop("maintenance_page")
    elif drift == "wrapper":
        value = {"receipt_json": json.dumps(value), "state": "prepared"}
    elif drift == "mutable_state":
        value["state"] = "cancelled"
    elif drift == "disable_bytes":
        value.update(request_id="different-request", authorization_sha256="f" * 64)
    elif drift == "cross_pair":
        value["prepared_id"] = "different-disable"
        positive_path = tmp_path / "positive.json"
        positive = json.loads(positive_path.read_text())
        positive.update(prepared_id="different-positive", paired_prepared_id="different-disable")
        json_file(positive_path, positive)
    else:
        evidence["synthetic"] = False
    json_file(file, value)
    if drift.startswith("target") or drift == "content_hash":
        for name in ("disable", "positive"):
            path = tmp_path / f"{name}.json"
            paired = json.loads(path.read_text())
            if drift.startswith("target"):
                paired["target_receipt_sha256"] = sha(tmp_path / "target.json")
            else:
                paired["workbook_sha256"] = "f" * 64
            json_file(path, paired)
    with pytest.raises(ValueError):
        recovery.build_recovery_supplement(
            initial_path,
            tmp_path / "refused.json",
            evidence=evidence,
        )
    assert not (tmp_path / "refused.json").exists()


def test_changed_material_after_initial_is_detected(tmp_path, transition_case):
    initial_path, _initial, evidence, materials = transition_case
    supplement = tmp_path / "supplement.json"
    recovery.build_recovery_supplement(initial_path, supplement, evidence=evidence)
    materials["non_secret_env"].write_text("changed later")
    with pytest.raises(ValueError):
        recovery.verify_recovery_chain(initial_path, [supplement])


def test_initial_swap_after_chain_check_does_not_publish_supplement(
    tmp_path,
    initial_case,
    transition_case,
    monkeypatch,
):
    initial_path, _initial, evidence, _materials = transition_case
    replacement = tmp_path / "replacement.json"
    recovery.build_initial_recovery_receipt(replacement, evidence=initial_case[0])
    original = recovery.verify_recovery_chain
    swapped = False

    def swap_after_check(*args, **kwargs):
        nonlocal swapped
        result = original(*args, **kwargs)
        if not swapped:
            swapped = True
            initial_path.write_bytes(replacement.read_bytes())
        return result

    monkeypatch.setattr(recovery, "verify_recovery_chain", swap_after_check)
    output = tmp_path / "refused.json"
    with pytest.raises(ValueError, match="changed"):
        recovery.build_recovery_supplement(initial_path, output, evidence=evidence)
    assert not output.exists()


def test_receipts_are_exclusive_and_reject_symlinks_or_unsafe_modes(tmp_path, initial_case):
    evidence, _manifest, _materials = initial_case
    path = tmp_path / "initial.json"
    recovery.build_initial_recovery_receipt(path, evidence=evidence)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        recovery.build_initial_recovery_receipt(path, evidence=evidence)
    assert path.read_bytes() == before
    assert list(tmp_path.glob(".initial.json-*.pending"))
    path.chmod(0o644)
    with pytest.raises(ValueError):
        recovery.verify_recovery_chain(path)
    path.chmod(0o600)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        recovery.verify_recovery_chain(alias / "initial.json")


def test_cli_verification_and_rejection_do_not_claim_release(
    tmp_path, initial_case, monkeypatch, capsys
):
    evidence, _manifest, _materials = initial_case
    evidence_path = tmp_path / "evidence.json"
    json_file(evidence_path, evidence)
    initial = tmp_path / "initial.json"
    monkeypatch.setattr(
        "sys.argv",
        ["recovery", "initial", "--evidence", str(evidence_path), "--output", str(initial)],
    )
    recovery.main()
    assert json.loads(capsys.readouterr().out)["synthetic"] is True
    monkeypatch.setattr("sys.argv", ["recovery", "verify", "--initial", str(initial)])
    recovery.main()
    assert json.loads(capsys.readouterr().out)["release_gate_eligible"] is False
    initial.write_text("{}")
    with pytest.raises(SystemExit) as error:
        recovery.main()
    assert error.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
