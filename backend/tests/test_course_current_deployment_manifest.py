from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_deployment_manifest import _deployment_fixture

from os_agent_system.modules.release.deployment_manifest import (
    _course_recovery_inputs,
    build_deployment_manifest,
    build_target_deployment_receipt,
    recovery_component,
)


def recovery_fixture(tmp_path: Path):
    project, consent, workbook, assets, _approval = _deployment_fixture(tmp_path)
    for name in (
        "infra/maintenance/index.html",
        "infra/nginx/os-agent-maintenance.conf.template",
        "infra/nginx/os-agent-production-server.conf.template",
        "infra/systemd/os-agent-api.service",
        "infra/systemd/os-agent-identity.service",
    ):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    inputs = {}
    for name in (
        "database_dump",
        "backend_wheel",
        "source_archive",
        "previous_workbook",
        "qa_ledger",
        "non_secret_env",
    ):
        path = tmp_path / name
        path.write_text("fixture-" + name)
        inputs[name] = path
    previous_assets = tmp_path / "previous_assets"
    previous_assets.mkdir()
    (previous_assets / "old.svg").write_text("old fixture")
    inputs["previous_assets"] = previous_assets
    kwargs = dict(
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_review_pending=True,
        course_current_recovery=inputs,
    )
    return project, kwargs, inputs


def test_course_current_manifest_binds_all_recovery_material_without_copying_values(tmp_path):
    project, kwargs, inputs = recovery_fixture(tmp_path)
    manifest = build_deployment_manifest(project, **kwargs)
    assert manifest["recovery_contract"] == "course-current-recovery-v1"
    assert {"recovery_" + name for name in inputs} <= manifest["components"].keys()
    assert manifest["components"]["maintenance_page"]["file_count"] == 1
    assert "teacher_approval" not in manifest["components"]
    assert "fixture-non_secret_env" not in json.dumps(manifest)
    before = manifest["components"]["recovery_database_dump"]
    inputs["database_dump"].write_text("different dump")
    assert (
        build_deployment_manifest(project, **kwargs)["components"]["recovery_database_dump"]
        != before
    )


@pytest.mark.parametrize(
    "failure",
    ["missing", "extra", "relative", "symlink", "world_write", "asset_symlink", "ancestor_symlink"],
)
def test_unsafe_or_incomplete_recovery_inputs_are_rejected(tmp_path, failure):
    project, kwargs, inputs = recovery_fixture(tmp_path)
    if failure == "missing":
        inputs.pop("database_dump")
    elif failure == "extra":
        inputs["credentials"] = inputs["database_dump"]
    elif failure == "relative":
        inputs["database_dump"] = Path("relative.dump")
    elif failure == "symlink":
        link = tmp_path / "dump-link"
        link.symlink_to(inputs["database_dump"])
        inputs["database_dump"] = link
    elif failure == "world_write":
        inputs["database_dump"].chmod(0o666)
    elif failure == "asset_symlink":
        (inputs["previous_assets"] / "alias.svg").symlink_to(inputs["database_dump"])
    else:
        link = tmp_path / "ancestor"
        link.symlink_to(tmp_path, target_is_directory=True)
        inputs["database_dump"] = link / "database_dump"
    with pytest.raises(ValueError):
        build_deployment_manifest(project, **kwargs)


def test_recovery_requires_both_units_and_includes_every_sql_and_migration(tmp_path):
    project, kwargs, _inputs = recovery_fixture(tmp_path)
    before = build_deployment_manifest(project, **kwargs)
    (project / "backend/migrations/new_revision.py").write_text("new migration")
    (project / "infra/postgres/new_boundary.sql").write_text("new boundary")
    after = build_deployment_manifest(project, **kwargs)
    for component in ("backend_runtime", "database_privileges"):
        assert before["components"][component] != after["components"][component]
    unit = project / "infra/systemd/os-agent-identity.service"
    unit.rename(project / "infra/systemd/retained-identity.service")
    with pytest.raises(ValueError):
        build_deployment_manifest(project, **kwargs)


@pytest.mark.parametrize("drift", ["missing_target_inputs", "wrong_contract"])
def test_target_verifier_refuses_recovery_contract_drift_before_runtime_calls(tmp_path, drift):
    project, kwargs, _inputs = recovery_fixture(tmp_path)
    manifest = build_deployment_manifest(project, **kwargs)
    if drift == "wrong_contract":
        manifest["recovery_contract"] = "wrong"
    else:
        kwargs.pop("course_current_recovery")
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    path.chmod(0o600)
    with pytest.raises(ValueError, match="recovery contract"):
        build_target_deployment_receipt(
            path,
            project_root=project,
            **kwargs,
            installed_systemd_directory=tmp_path / "not-read",
            effective_nginx_config=tmp_path / "not-read.conf",
            environment_file=tmp_path / "not-read.env",
        )


def test_same_inode_change_before_open_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "dump"
    path.write_text("BEFORE")
    original_open = os.open

    def changing_open(target, *args, **kwargs):
        if target == path:
            path.write_text("AFTER!")
        return original_open(target, *args, **kwargs)

    monkeypatch.setattr(os, "open", changing_open)
    with pytest.raises(ValueError, match="changed"):
        recovery_component(path)


def test_directory_member_added_during_hash_is_rejected(tmp_path, monkeypatch):
    import hashlib

    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "a").write_text("a")
    original_digest = hashlib.file_digest

    def changing_digest(*args, **kwargs):
        (assets / "b").write_text("b")
        return original_digest(*args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", changing_digest)
    with pytest.raises(ValueError, match="changed"):
        recovery_component(assets)


def test_recovery_input_descriptor_read_cannot_change_bytes_or_permissions(tmp_path, monkeypatch):
    _project, _kwargs, inputs = recovery_fixture(tmp_path)
    path = tmp_path / "inputs.json"
    path.write_text(json.dumps({key: str(value) for key, value in inputs.items()}))
    path.chmod(0o600)
    original_open = os.open

    def changing_open(target, *args, **kwargs):
        if target == path:
            path.chmod(0o644)
        return original_open(target, *args, **kwargs)

    monkeypatch.setattr(os, "open", changing_open)
    with pytest.raises(ValueError, match="changed"):
        _course_recovery_inputs(path)


def test_manifest_rejects_world_writable_standalone_package_file(tmp_path):
    project, kwargs, _inputs = recovery_fixture(tmp_path)
    (project / "backend/pyproject.toml").chmod(0o666)
    with pytest.raises(ValueError, match="world-writable"):
        build_deployment_manifest(project, **kwargs)


def test_actual_component_read_after_preflight_cannot_drift(tmp_path, monkeypatch):
    import hashlib

    project, kwargs, _inputs = recovery_fixture(tmp_path)
    target = project / "backend/pyproject.toml"
    inode = target.stat().st_ino
    original = hashlib.file_digest
    visits = 0

    def mutate_second_read(handle, *args, **options):
        nonlocal visits
        if os.fstat(handle.fileno()).st_ino == inode:
            visits += 1
            if visits == 2:
                target.write_text("X" * target.stat().st_size)
        return original(handle, *args, **options)

    monkeypatch.setattr(hashlib, "file_digest", mutate_second_read)
    with pytest.raises(ValueError, match="changed"):
        build_deployment_manifest(project, **kwargs)
    assert visits == 2
