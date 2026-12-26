"""Scoped review reproductions; all OS/root/container observations are doubles."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.prelaunch import systemd_linux_lab as lab
from scripts.prelaunch.environment_fixture_setup import ROOT


def bundle_at(root):
    root.mkdir(mode=0o700)
    names = [
        "infra/scripts/environment_program_release.py",
        "infra/scripts/environment_systemd_fixture.py",
        "infra/scripts/school_final_program_release.py",
        "scripts/prelaunch/dual_service.py",
        "scripts/prelaunch/dual_http_probe.py",
        "scripts/prelaunch/systemd_linux_lab.py",
        "requirements.production.lock.txt",
        "wheel-build-requirements.lock.txt",
        "candidate/synthetic.whl",
        "fallback/synthetic.whl",
        "wheelhouse/synthetic.tar.gz",
    ]
    for name in names:
        p = root / name
        p.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        p.write_bytes(b"synthetic input never executed")
    (root / "bundle-manifest.json").write_text(
        json.dumps(
            {
                "schema": "systemd-environment-lab-inputs-v1",
                "production_admitted": False,
                "files": {name: lab.sha((root / name).read_bytes()) for name in names},
            }
        )
    )
    return root


def test_isolated_adapter_cli_can_import_its_verified_siblings():
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(ROOT / "infra/scripts/environment_systemd_fixture.py"),
            "--help",
        ],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "--authorization" in result.stdout


@pytest.mark.parametrize("part", ["bundle", "ancestor", "directory", "script", "manifest"])
def test_writable_staging_is_rejected_before_any_execution(tmp_path, part):
    parent = tmp_path / "stage"
    parent.mkdir(mode=0o700)
    bundle = bundle_at(parent / "bundle")
    assert lab.verify_bundle(bundle)
    target = {
        "bundle": bundle,
        "ancestor": parent,
        "directory": bundle / "scripts",
        "script": bundle / "scripts/prelaunch/systemd_linux_lab.py",
        "manifest": bundle / "bundle-manifest.json",
    }[part]
    target.chmod(0o777 if target.is_dir() else 0o666)
    with pytest.raises(AssertionError):
        lab.verify_bundle(bundle)


def test_root_execution_refuses_current_user_owned_inputs(tmp_path):
    bundle = bundle_at(tmp_path / "bundle")
    assert os.getuid() != 0
    with pytest.raises(AssertionError):
        lab.verify_bundle(bundle, root_execution=True)


@pytest.mark.parametrize("case", ["protected", "no-private-boundary", "foreign-script"])
def test_root_staging_metadata_contract_without_sudo(tmp_path, monkeypatch, case):
    bundle = bundle_at(tmp_path / "bundle")
    original = Path.lstat

    def root_metadata(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        mode = info.st_mode
        if case == "no-private-boundary" and stat.S_ISDIR(mode):
            mode = stat.S_IFDIR | 0o755
        uid = (
            999
            if case == "foreign-script"
            and path == bundle / "scripts/prelaunch/systemd_linux_lab.py"
            else 0
        )
        return SimpleNamespace(st_uid=uid, st_mode=mode)

    monkeypatch.setattr(Path, "lstat", root_metadata)
    if case == "protected":
        assert lab.verify_bundle(bundle, root_execution=True)
    else:
        with pytest.raises(AssertionError):
            lab.verify_bundle(bundle, root_execution=True)


@pytest.mark.parametrize("case", ["protected", "no-private", "not-sticky", "foreign-shared"])
def test_root_private_stage_below_shared_tmp_requires_sticky_ancestor(monkeypatch, case):
    bundle = Path("/var/tmp/private-input/bundle")

    def metadata(path, *args, **kwargs):
        mode = stat.S_IFDIR | 0o755
        if path == Path("/var/tmp/private-input") and case != "no-private":
            mode = stat.S_IFDIR | 0o700
        if path == Path("/var/tmp"):
            mode = stat.S_IFDIR | (0o777 if case == "not-sticky" else 0o1777)
        return SimpleNamespace(
            st_mode=mode, st_uid=999 if case == "foreign-shared" and path == Path("/var/tmp") else 0
        )

    monkeypatch.setattr(Path, "lstat", metadata)
    if case == "protected":
        lab.protected_input(bundle, root_execution=True)
    else:
        with pytest.raises(AssertionError):
            lab.protected_input(bundle, root_execution=True)


def test_root_controller_checks_ownership_before_building_execution_hooks(tmp_path, monkeypatch):
    bundle = bundle_at(tmp_path / "bundle")
    monkeypatch.setattr(lab.sys, "platform", "linux")
    monkeypatch.setattr(lab.os, "getuid", lambda: 0)
    with pytest.raises(AssertionError, match="staging_foreign_owner"):
        lab.controller_command(Path("/opt/kg-environment-lab-abcdef123456"), bundle)


@pytest.mark.parametrize(
    "case",
    [
        "daemon-error",
        "inspect-empty",
        "absent",
        "still-listed",
        "stopped",
        "running",
        "foreign",
        "labels-missing",
        "stop-error",
    ],
)
def test_cleanup_only_confirms_stopped_or_verified_absent_container(tmp_path, monkeypatch, case):
    base = tmp_path / "kg-environment-lab-abcdef123456"
    (base / "private").mkdir(mode=0o700, parents=True)
    (base / "private/fixture-only").write_text("synthetic-systemd-environment-v1\n")
    original_stat = Path.stat

    def root_stat(path, *args, **kwargs):
        values = list(original_stat(path, *args, **kwargs))
        values[4] = 0
        return os.stat_result(values)

    monkeypatch.setattr(Path, "stat", root_stat)
    monkeypatch.setattr(lab, "base_path", lambda value: Path(value))
    monkeypatch.setattr(lab.sys, "platform", "linux")
    monkeypatch.setattr(lab.os, "getuid", lambda: 0)
    monkeypatch.setattr(lab, "unit_state", lambda name: {"LoadState": "not-found", "MainPID": "0"})
    calls = []
    running = case in {"running", "stop-error", "foreign"}

    def fake_command(args, **kwargs):
        nonlocal running
        calls.append(args)
        assert args[0] == "/usr/bin/docker"
        if args[1] == "inspect":
            if case in {"daemon-error", "absent", "still-listed"}:
                if kwargs.get("check", True):
                    raise subprocess.CalledProcessError(1, args, output="")
                return ""
            if case == "inspect-empty":
                return ""
            return json.dumps(
                [
                    {
                        "Config": {
                            "Labels": None
                            if case == "labels-missing"
                            else {"kg.fixture": "foreign" if case == "foreign" else lab.tag(base)}
                        },
                        "HostConfig": {"NetworkMode": "none"},
                        "Image": lab.IMAGE,
                        "Mounts": [
                            {"Type": "bind", "Source": str(base / name)}
                            for name in ("private/pgdata", "public/socket")
                        ],
                        "State": {"Running": running},
                    }
                ]
            )
        if args[1:3] == ["container", "ls"]:
            if case == "daemon-error":
                raise subprocess.CalledProcessError(1, args, output="")
            return lab.tag(base) + "-pg\n" if case == "still-listed" else ""
        assert args[1] == "stop"
        if case == "stop-error":
            raise subprocess.CalledProcessError(1, args)
        running = False
        return "stopped"

    monkeypatch.setattr(lab, "command", fake_command)
    result = lab.stop(base)
    assert result["all_owned_services_stopped"] is (case in {"absent", "stopped", "running"})
    assert result["postgres_state"] == (
        {
            "absent": "verified_absent",
            "stopped": "verified_stopped",
            "running": "verified_stopped",
        }.get(case, "failed_or_unknown")
    )
    if case in {"foreign", "labels-missing", "daemon-error", "inspect-empty", "still-listed"}:
        assert not any(args[1] == "stop" for args in calls)
