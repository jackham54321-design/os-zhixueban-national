from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_deployment_manifest import _deployment_fixture
from test_release_authorization import (
    _authorization_payload,
    _formal_authorization_payload,
    _pinned_release_approval_trust,  # noqa: F401
    _ready_version,
    _resign,
)

from os_agent_system.core.config import Settings, privileged_database_url
from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.release import assessment, prepare_cli
from os_agent_system.modules.release.assessment import (
    GATE_REQUIRED_CHECKS,
    ReleaseAuthorizationBlocked,
    validate_release_authorization,
)
from os_agent_system.modules.release.cli import build_parser as execute_parser
from os_agent_system.modules.release.database_api import ReleaseDatabaseError, execute_transition
from os_agent_system.modules.release.deployment_manifest import build_deployment_manifest


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pending_authorization(tmp_path, version):
    payload = _authorization_payload(
        version, now=datetime.now(UTC), evidence_dir=tmp_path / "evidence"
    )
    payload["authorization"].update(
        operation="publish_course_current", path_type="course_current",
        release_mode="teacher_pending_public",
    )
    payload["transition"] = {
        "expected_pointer_version_id": None, "expected_active_binding_id": None,
        "expected_draft_binding_id": "draft-id", "source_content_version_id": None,
        "target_content_version_id": version.id,
        "materialization_sha256": version.materialization_sha256,
        "approval_sha256": None, "paired_prepared_id": "disable-id",
    }
    gate = payload["gates"].pop("teacher_preview_acceptance")
    old = Path(gate["evidence_ref"].removeprefix("file:"))
    owner = json.loads(old.read_text())
    owner["gate"] = "owner_content_acceptance"
    owner["checks"] = {name: True for name in GATE_REQUIRED_CHECKS["owner_content_acceptance"]}
    new = old.with_name("owner-content-acceptance.json")
    new.write_text(json.dumps(owner))
    new.chmod(0o600)
    gate.update(evidence_ref="file:" + str(new), evidence_sha256=digest(new))
    payload["gates"]["owner_content_acceptance"] = gate
    artifact = payload["deployment_artifact"]
    manifest_path = Path(artifact["manifest_ref"].removeprefix("file:"))
    manifest = json.loads(manifest_path.read_text())
    manifest["content_binding"].update(
        teacher_approval_sha256=None, teacher_review_status="pending"
    )
    manifest["components"].pop("teacher_approval")
    manifest["recovery_contract"] = "course-current-recovery-v1"
    for name in assessment.COURSE_CURRENT_RECOVERY_COMPONENTS:
        manifest["components"][name] = {
            "sha256": "a" * 64, "file_count": 1, "size_bytes": 1,
        }
    manifest_path.write_text(json.dumps(manifest))
    artifact["manifest_sha256"] = digest(manifest_path)
    target_path = Path(artifact["target_receipt_ref"].removeprefix("file:"))
    target = json.loads(target_path.read_text())
    target["source_manifest_sha256"] = artifact["manifest_sha256"]
    target["content_binding"] = manifest["content_binding"]
    target["component_matches"].pop("teacher_approval")
    target["component_matches"].update({
        name: True for name in assessment.COURSE_CURRENT_RECOVERY_COMPONENTS
    })
    target_path.write_text(json.dumps(target))
    artifact["target_receipt_sha256"] = digest(target_path)
    return payload


def save_authorization(path, payload):
    path.write_text(json.dumps(_resign(payload)))
    path.chmod(0o600)


@pytest.mark.parametrize("defect", [None, "wrong_path", "wrong_origin", "missing_recovery"])
def test_exam408_preparation_binds_its_own_path_and_recovery(
    database, tmp_path, monkeypatch, defect,
):
    version_id, _ = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        if defect != "wrong_origin":
            version.validation_report = {"content_origin": {
                "kind": "original", "course_path": "exam_408",
                "scope": "full_operating_system_course", "rights_status": "owned",
            }}
        payload = pending_authorization(tmp_path, version)
        payload["authorization"].update(operation="publish_exam_408", path_type="exam_408")
        if defect == "wrong_path":
            payload["authorization"]["path_type"] = "course_current"
        if defect == "missing_recovery":
            artifact = payload["deployment_artifact"]
            manifest_path = Path(artifact["manifest_ref"].removeprefix("file:"))
            manifest = json.loads(manifest_path.read_text())
            manifest.pop("recovery_contract")
            manifest_path.write_text(json.dumps(manifest))
            artifact["manifest_sha256"] = digest(manifest_path)
        path = tmp_path / "exam408-release.json"
        save_authorization(path, payload)
        monkeypatch.setattr(assessment, "_live_runtime_generation_blockers", lambda *_: [])
        calls = []

        def capture(db, request, **context):
            calls.append(request)
            return {"prepared_id": "exam408-prepared", "state": "prepared"}

        monkeypatch.setattr(prepare_cli, "prepare_transition", capture)
        if defect is not None:
            with pytest.raises((ValueError, ReleaseAuthorizationBlocked)):
                prepare_cli.prepare_from_authorization(db, path, request_id="exam408")
            assert calls == []
        else:
            result = prepare_cli.prepare_from_authorization(db, path, request_id="exam408")
            assert result["state"] == "prepared"
            assert calls[0].operation == "publish_exam_408"
            assert calls[0].target_content_version_id == version.id
            assert not version.teacher_approved


def test_formal_exam408_prepare_keeps_owner_acceptance_and_exact_signed_receipt(
    database, tmp_path, monkeypatch,
):
    version_id, _ = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        version.validation_report = {"content_origin": {
            "kind": "original", "course_path": "exam_408",
            "scope": "full_operating_system_course", "rights_status": "owned",
        }}
        payload = pending_authorization(tmp_path, version)
        payload["authorization"].update(operation="publish_exam_408", path_type="exam_408")
        now = datetime.fromisoformat(payload["gates"]["owner_content_acceptance"]["verified_at"])
        payload = _formal_authorization_payload(version, now, tmp_path / "evidence", payload)
        path = tmp_path / "formal-exam408.json"
        save_authorization(path, payload)
        monkeypatch.setattr(assessment, "_live_runtime_generation_blockers", lambda *_: [])
        requests = []

        def capture(db, request, **context):
            requests.append(request)
            return {"prepared_id": "formal-408", "state": "prepared"}

        monkeypatch.setattr(prepare_cli, "prepare_transition", capture)
        assert prepare_cli.prepare_from_authorization(
            db, path, request_id="formal-408",
        )["state"] == "prepared"
        assert requests[0].authorization_sha256 == digest(path)
        assert requests[0].paired_prepared_id == "disable-id"
        assert "student_pilot_authorization" not in payload["gates"]
        assert "owner_content_acceptance" in payload["gates"]
        assert version.teacher_approved is False


def test_pending_release_is_signed_and_keeps_non_teacher_gates(database, tmp_path):
    version_id, _ = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        payload = pending_authorization(tmp_path, version)
        path = tmp_path / "release.json"
        save_authorization(path, payload)
        result = validate_release_authorization(
            path, version, expected_operation="publish_course_current"
        )
        assert result.operation == "publish_course_current"
        assert not version.teacher_approved
        for gate in ("owner_content_acceptance", "backup_restore", "authentication_rbac"):
            gate_data = payload["gates"].pop(gate)
            save_authorization(path, payload)
            with pytest.raises(ReleaseAuthorizationBlocked) as error:
                validate_release_authorization(path, version)
            assert "release_gate_missing" in {b.code for b in error.value.blockers}
            payload["gates"][gate] = gate_data
        save_authorization(path, payload)
        tampered = json.loads(path.read_text())
        tampered["transition"]["target_content_version_id"] = "another-version"
        path.write_text(json.dumps(tampered))
        with pytest.raises(ReleaseAuthorizationBlocked) as error:
            validate_release_authorization(path, version)
        assert "release_approval_signature_invalid" in {b.code for b in error.value.blockers}


@pytest.mark.parametrize(
    "drift", ["contract", "manifest_component", "target_component", "extra_target"],
)
def test_course_current_positive_requires_complete_recovery_material(database, tmp_path, drift):
    version_id, _ = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        payload = pending_authorization(tmp_path, version)
        artifact = payload["deployment_artifact"]
        manifest_path = Path(artifact["manifest_ref"].removeprefix("file:"))
        target_path = Path(artifact["target_receipt_ref"].removeprefix("file:"))
        manifest = json.loads(manifest_path.read_text())
        target = json.loads(target_path.read_text())
        if drift == "contract":
            manifest.pop("recovery_contract")
        elif drift == "manifest_component":
            manifest["components"].pop("recovery_database_dump")
        elif drift == "target_component":
            target["component_matches"].pop("recovery_database_dump")
        else:
            target["component_matches"]["unbound_extra"] = True
        manifest_path.write_text(json.dumps(manifest))
        artifact["manifest_sha256"] = digest(manifest_path)
        target["source_manifest_sha256"] = artifact["manifest_sha256"]
        target_path.write_text(json.dumps(target))
        artifact["target_receipt_sha256"] = digest(target_path)
        path = tmp_path / "release.json"
        save_authorization(path, payload)
        with pytest.raises(ReleaseAuthorizationBlocked) as error:
            validate_release_authorization(
                path, version, expected_operation="publish_course_current",
            )
        assert {b.code for b in error.value.blockers} & {
            "course_current_recovery_required", "deployment_manifest_component_missing",
            "deployment_target_receipt_invalid", "deployment_target_not_verified",
        }


@pytest.mark.parametrize("extra", ["gate", "manifest", "target"])
def test_pending_release_rejects_contradictory_teacher_evidence(database, tmp_path, extra):
    version_id, _ = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        payload = pending_authorization(tmp_path, version)
        if extra == "gate":
            payload["gates"]["teacher_preview_acceptance"] = (
                payload["gates"]["owner_content_acceptance"]
            )
        else:
            artifact = payload["deployment_artifact"]
            field = "manifest" if extra == "manifest" else "target_receipt"
            file = Path(artifact[field + "_ref"].removeprefix("file:"))
            data = json.loads(file.read_text())
            key = "components" if extra == "manifest" else "component_matches"
            data[key]["teacher_approval"] = True
            file.write_text(json.dumps(data))
            artifact[field + "_sha256"] = digest(file)
        path = tmp_path / "release.json"
        save_authorization(path, payload)
        with pytest.raises(ReleaseAuthorizationBlocked) as error:
            validate_release_authorization(path, version)
        assert "teacher_review_status_mismatch" in {b.code for b in error.value.blockers}


def test_preparation_passes_only_signed_transition_and_exact_single_read(
    database, tmp_path, monkeypatch,
):
    version_id, publisher_id = _ready_version(database)
    with database.session_factory() as db:
        version = db.get(ContentVersion, version_id)
        version.teacher_approved = False
        payload = pending_authorization(tmp_path, version)
        path = tmp_path / "release.json"
        save_authorization(path, payload)
        original_hash = digest(path)
        # Offline CLI wiring test only: separately tested live checker is never
        # replaced in production. This test must make no network requests.
        monkeypatch.setattr(assessment, "_live_runtime_generation_blockers", lambda *_: [])
        calls = []

        def capture(db, request, **context):
            calls.append((request, context))
            return {"prepared_id": "new", "state": "prepared", "replayed": False}

        monkeypatch.setattr(prepare_cli, "prepare_transition", capture)
        secure_read = prepare_cli._load_authorization
        read_count = 0

        def changed_after_read(file_path):
            nonlocal read_count
            read_count += 1
            loaded = secure_read(file_path)
            file_path.write_text('{"tampered_after_read":true}')
            return loaded

        monkeypatch.setattr(prepare_cli, "_load_authorization", changed_after_read)
        result = prepare_cli.prepare_from_authorization(db, path, request_id="stable")
        assert result["state"] == "prepared"
        assert read_count == 1
        request, context = calls[0]
        assert request.authorization_sha256 == original_hash
        assert request.paired_prepared_id == "disable-id" and request.approval_sha256 is None
        assert request.target_content_version_id == version_id
        assert context["publisher_user_id"] == publisher_id
        payload["transition"]["unexpected"] = "not-allowed"
        save_authorization(path, payload)
        with pytest.raises(ValueError, match="exact supported fields"):
            prepare_cli.prepare_from_authorization(db, path, request_id="stable")
        assert len(calls) == 1


def test_receipt_is_private_exact_and_never_overwritten(tmp_path):
    path = tmp_path / "prepared.json"
    raw = '{"prepared_id":"fixture-id"}'
    expected = hashlib.sha256(raw.encode()).hexdigest()
    prepare_cli.write_receipt(path, raw, expected)
    prepare_cli.write_receipt(path, raw, expected)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text() == raw
    other = '{"prepared_id":"other"}'
    with pytest.raises(ValueError, match="different"):
        prepare_cli.write_receipt(path, other, hashlib.sha256(other.encode()).hexdigest())
    assert path.read_text() == raw
    link = tmp_path / "symlink.json"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        prepare_cli.read_receipt(link)
    path.chmod(0o644)
    with pytest.raises(ValueError, match="private"):
        prepare_cli.read_receipt(path)


def test_receipt_interrupted_write_never_publishes_partial_final(tmp_path, monkeypatch):
    path = tmp_path / "receipt.json"
    raw = '{"prepared_id":"fixture"}'
    expected = hashlib.sha256(raw.encode()).hexdigest()
    fsync = prepare_cli.os.fsync

    def failure(_):
        raise OSError("simulated write/sync failure")

    monkeypatch.setattr(prepare_cli.os, "fsync", failure)
    with pytest.raises(OSError):
        prepare_cli.write_receipt(path, raw, expected)
    assert not path.exists()
    monkeypatch.setattr(prepare_cli.os, "fsync", fsync)
    prepare_cli.write_receipt(path, raw, expected)
    assert path.read_text() == raw


def test_receipt_concurrent_same_request_has_one_complete_final(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "receipt.json"
    raw = '{"prepared_id":"fixture"}'
    expected = hashlib.sha256(raw.encode()).hexdigest()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(prepare_cli.write_receipt, path, raw, expected) for _ in range(2)]
        for future in futures:
            future.result()
    assert digest(path) == expected


@pytest.mark.parametrize("mode", [0o400, 0o700])
def test_receipt_rejects_non_0600_even_if_not_public(tmp_path, mode):
    path = tmp_path / "receipt.json"
    path.write_text('{}')
    path.chmod(mode)
    with pytest.raises(ValueError, match="private"):
        prepare_cli.read_receipt(path)


def test_execute_adapter_cannot_fall_back_to_sqlite(database):
    with database.session_factory() as db, pytest.raises(ReleaseDatabaseError, match="postgresql"):
        execute_transition(db, prepared_id="id", receipt_sha256="a" * 64, request_id="request")


def test_execute_cli_uses_exact_receipt_once_and_does_not_revalidate_expired_gates(
    tmp_path, monkeypatch, capsys,
):
    from types import SimpleNamespace

    from os_agent_system.modules.release import cli

    path = tmp_path / "receipt.json"
    raw = '{"prepared_id":"prepared-id","paired_prepared_id":"disable-id"}'
    expected = hashlib.sha256(raw.encode()).hexdigest()
    prepare_cli.write_receipt(path, raw, expected)
    calls = []

    class SessionContext:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_db = SimpleNamespace(
        session_factory=SimpleNamespace(begin=SessionContext),
        engine=SimpleNamespace(dispose=lambda: None),
    )
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(environment="production"))
    monkeypatch.setattr(cli, "privileged_database_url", lambda *_: "fixture")
    monkeypatch.setattr(cli, "Database", lambda _: fake_db)

    def execute(db, **kwargs):
        calls.append(kwargs)
        return {"state": "consumed", "consumed_at": datetime.now(UTC),
                "prepared_id": kwargs["prepared_id"],
                "prepared_receipt_sha256": kwargs["receipt_sha256"],
                "paired_prepared_id": "disable-id", "paired_disable_receipt_sha256": "d" * 64}

    monkeypatch.setattr(cli, "execute_transition", execute)
    monkeypatch.setattr(cli.sys, "argv", [
        "os-agent-release", "execute-prepared", "--prepared-id", "prepared-id",
        "--receipt", str(path), "--request-id", "stable",
    ])
    cli.main()
    assert len(calls) == 1 and calls[0]["receipt_sha256"] == expected
    output = json.loads(capsys.readouterr().out)
    assert output["state"] == "consumed"
    assert output["prepared_id"] == "prepared-id"
    assert output["paired_prepared_id"] == "disable-id"
    assert output["prepared_receipt_sha256"] == expected
    assert output["paired_disable_receipt_sha256"] == "d" * 64


def test_prepare_and_execute_cli_require_separate_exact_inputs():
    parsed = execute_parser().parse_args([
        "execute-prepared", "--prepared-id", "id", "--receipt", "/receipt.json",
        "--request-id", "request",
    ])
    assert parsed.receipt == Path("/receipt.json")
    with pytest.raises(SystemExit):
        execute_parser().parse_args(["execute-prepared", "--prepared-id", "id"])
    with pytest.raises(SystemExit):
        prepare_cli.build_parser().parse_args(["prepare", "--authorization", "/signed.json"])


def test_prepare_identity_cannot_reuse_runtime_or_executor():
    settings = Settings(_env_file=None, environment="production",
                        database_url="postgresql+psycopg://os_agent_runtime@localhost/os_agent")
    with pytest.raises(ValueError, match="required"):
        privileged_database_url(settings, "release_prepare")
    settings.release_prepare_database_url = "postgresql+psycopg://os_agent_release@localhost/os_agent"
    with pytest.raises(ValueError, match="os_agent_release_prepare"):
        privileged_database_url(settings, "release_prepare")
    settings.release_prepare_database_url = (
        "postgresql+psycopg://os_agent_release_prepare@localhost/os_agent"
    )
    assert "os_agent_release_prepare@" in privileged_database_url(settings, "release_prepare")


def test_pending_manifest_has_no_fabricated_teacher_file(tmp_path):
    project, consent, workbook, assets, approval = _deployment_fixture(tmp_path)
    result = build_deployment_manifest(
        project, consent_document=consent, content_workbook=workbook,
        content_assets=assets, teacher_review_pending=True,
    )
    assert result["content_binding"]["teacher_review_status"] == "pending"
    assert result["content_binding"]["teacher_approval_sha256"] is None
    assert "teacher_approval" not in result["components"]
    with pytest.raises(ValueError, match="cannot include"):
        build_deployment_manifest(
            project, consent_document=consent, content_workbook=workbook,
            content_assets=assets, teacher_review_pending=True, teacher_approval=approval,
        )
