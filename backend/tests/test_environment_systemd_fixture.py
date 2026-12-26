"""Adapter contracts on a persistent fake manager; no Linux PASS is implied."""

from __future__ import annotations

import copy
import json
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.prelaunch import systemd_linux_lab as lab
from scripts.prelaunch.environment_fixture_setup import ROOT, Fixture, old
from scripts.prelaunch.systemd_fake_host import initialize, native


def command(fixture, action, point=None, kill=True):
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    if point:
        env["OS_AGENT_SYSTEMD_FIXTURE_CRASH_AT"] = point
        env["OS_AGENT_SYSTEMD_FIXTURE_SIGNAL"] = "SIGKILL" if kill else "EXIT86"
    return subprocess.run(
        [
            sys.executable,
            "-B",
            str(ROOT / "scripts/prelaunch/systemd_fake_host.py"),
            str(fixture.root),
            str(fixture.control),
            action,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    "point",
    [
        "services.stop.runtime.effect",
        "services.stop.identity.effect",
        "nginx.reload.effect",
        "services.start.runtime.effect",
        "services.start.identity.effect",
    ],
)
@pytest.mark.parametrize("action", ["adopt", "rollback"])
@pytest.mark.parametrize("kill", [True, False], ids=["sigkill", "exit86"])
def test_partial_dual_service_effect_recovers_in_fresh_process(point, action, kill):
    f = initialize(Fixture())
    if action == "rollback":
        result = command(f, "adopt")
        assert result.returncode == 0, result.stderr
        expected = f.append_answer()
    else:
        expected = f.runtime.snapshot()
    crashed = command(f, action, point, kill)
    assert crashed.returncode == (-signal.SIGKILL if kill else 86), crashed.stderr
    result = command(f, "recover")
    assert result.returncode == 0, result.stderr
    assert f.runtime.snapshot() == expected
    assert old.load(f.runtime.active) == f.slots["fallback"]
    assert f.runtime.closed()
    assert command(f, "recover").returncode == 2


@pytest.mark.parametrize(
    "case",
    [
        "same-uid",
        "root-uid",
        "host-net",
        "wrong-net",
        "wrong-argv",
        "wrong-exe",
        "sandbox",
        "foreign-unit",
        "anchor-pid",
        "stored-slot",
    ],
)
def test_identity_namespace_and_slot_drift_fail_closed(case):
    f = initialize(Fixture())
    assert command(f, "adopt").returncode == 0
    before = f.append_answer()
    state = old.load(f.runtime.state_path)
    runtime = state["processes"][state["units"]["runtime"]["MainPID"]]
    identity = state["processes"][state["units"]["identity"]["MainPID"]]
    if case == "same-uid":
        identity["uids"] = runtime["uids"]
        # start() also checks this when already running; ready() must refuse.
        f.runtime.state_path.write_bytes(old.canonical(state))
        with pytest.raises(old.Blocked, match="service_uids_not_distinct"):
            f.runtime.ready(f.slots["candidate"])
        return
    if case == "root-uid":
        runtime["uids"] = [0] * 4
    elif case == "host-net":
        runtime["net"] = "net:[host]"
    elif case == "wrong-net":
        runtime["net"] = "net:[other-private]"
    elif case == "wrong-argv":
        runtime["argv"][-1] = "/etc/os-agent/foreign.json"
    elif case == "wrong-exe":
        runtime["exe"] = "/usr/bin/foreign-python"
    elif case == "sandbox":
        state["units"]["runtime"]["ProtectSystem"] = "no"
    elif case == "foreign-unit":
        state["units"]["runtime"]["Transient"] = "no"
    elif case == "anchor-pid":
        state["processes"][state["units"]["nginx"]["MainPID"]]["start"] = "reused-pid"
    else:
        path = f.root / "slots/before.json"
        path.write_bytes(old.canonical({"tampered": True}))
    f.runtime.state_path.write_bytes(old.canonical(state))
    result = command(f, "rollback")
    assert result.returncode == 2
    assert f.runtime.snapshot() == before


@pytest.mark.parametrize(
    "case",
    [
        "private-readable",
        "private-missing",
        "env-writable",
        "wrong-pid",
        "wrong-prefix",
        "wrong-flags",
        "wrong-asset",
    ],
)
def test_readiness_attestation_is_bound_to_process_and_slot(case):
    f = initialize(Fixture())
    assert command(f, "adopt").returncode == 0
    original = f.runtime.http

    def bad_report(path):
        result = original(path)
        if path != "/__fixture__/report":
            return result
        proof = result["identity"]["proof"]["body"]
        if case == "private-readable":
            proof["private_control_readable"] = True
        elif case == "private-missing":
            proof["private_control_denial"] = "FileNotFoundError"
        elif case == "env-writable":
            proof["environment_writable"] = True
        elif case == "wrong-pid":
            proof["pid"] += 1
        elif case == "wrong-prefix":
            proof["prefix"] += "-other"
        elif case == "wrong-flags":
            proof["flags"] = copy.deepcopy(proof["flags"])
            proof["flags"]["OS_AGENT_SCHOOL_FINAL_BANK_ENABLED"] = "false"
        else:
            result["assets"]["old-hash.js"]["sha256"] = "0" * 64
        return result

    f.runtime.http = bad_report
    with pytest.raises(old.Blocked, match=r"service_attestation_drift|nginx_asset_bytes_drift"):
        f.runtime.ready(f.slots["candidate"])


def test_commands_use_exact_transient_scope_and_never_production_units():
    f = initialize(Fixture())
    assert command(f, "adopt").returncode == 0
    f.append_answer()
    assert command(f, "rollback").returncode == 0
    commands = old.load(f.runtime.state_path)["commands"]
    starts = [args for args in commands if args[0] == native.TOOLS["systemd-run"]]
    assert len(starts) == 4
    for args in starts:
        assert "--collect" in args and "--property=DynamicUser=yes" in args
        assert "--property=PrivateNetwork=yes" in args
        assert "--property=JoinsNamespaceOf=" + f.runtime.units["nginx"] in args
        assert "--property=ProtectSystem=strict" in args
        assert "--property=KillMode=control-group" in args
    for args in commands:
        if args[0] == native.TOOLS["systemctl"]:
            assert args[2] in f.runtime.units.values()
            assert args[1] in ("show", "stop", "kill")
    assert not any(
        "daemon-reload" in args
        or "enable" in args
        or "os-agent-api.service" in args
        or "nginx.service" in args
        for args in commands
    )
    config = native.nginx_config(f.runtime.base).decode()
    assert "listen 127.0.0.1:18080" in config
    assert "location / { return 503; }" in config and "include " not in config
    assert "127.0.0.1:8010" in config and "127.0.0.1:8011" in config


@pytest.mark.parametrize(
    "value",
    [
        "/www/os-agent-system",
        "/opt/kg-environment-lab-ABCDEF123456",
        "/opt/kg-environment-lab-abcdef123456/../production",
        "/opt/kg-environment-lab-abcdef123456;id",
    ],
)
def test_lab_scope_rejects_nonfixture_paths(value):
    with pytest.raises(old.Blocked, match="not_dedicated_linux_lab"):
        native.lab_base(value)


def test_real_adapter_cli_refuses_mac_or_local_file_fixture():
    f = Fixture()
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(ROOT / "infra/scripts/environment_systemd_fixture.py"),
            "adopt",
            "--root",
            str(f.root),
            "--control",
            str(f.control),
            "--authorization",
            str(f.approval),
            "--trust",
            str(f.trust),
        ],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 2 and '"production_admitted": false' in result.stdout
    assert not (f.control / "adopt.intent.json").exists()


def test_late_nginx_config_drift_is_rejected_before_reload():
    f = initialize(Fixture())
    assert command(f, "adopt").returncode == 0
    saved = f.append_answer()
    (f.runtime.public / "nginx.conf").write_text("include /etc/nginx/nginx.conf;\n")
    assert command(f, "rollback").returncode == 2
    assert f.runtime.snapshot() == saved
    assert f.runtime.stopped()


def minimal_bundle(tmp_path):
    files = [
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
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic never installed: " + name)
    manifest = {
        "schema": "systemd-environment-lab-inputs-v1",
        "production_admitted": False,
        "files": {name: old.digest((tmp_path / name).read_bytes()) for name in files},
    }
    (tmp_path / "bundle-manifest.json").write_text(json.dumps(manifest))
    return tmp_path


@pytest.mark.parametrize(
    "case", ["extra-file", "hash", "symlink", "missing", "wrong-schema", "production"]
)
def test_linux_kit_rejects_incomplete_or_changed_inputs(tmp_path, case):
    bundle = minimal_bundle(tmp_path)
    assert lab.verify_bundle(bundle)
    if case == "extra-file":
        (bundle / "wheelhouse/unlisted.whl").write_text("unexpected")
    elif case == "hash":
        (bundle / "candidate/synthetic.whl").write_text("drift")
    elif case == "symlink":
        (bundle / "wheelhouse/unlisted-link").symlink_to("synthetic.tar.gz")
    else:
        path = bundle / "bundle-manifest.json"
        manifest = json.loads(path.read_text())
        if case == "missing":
            manifest["files"].pop("scripts/prelaunch/dual_service.py")
        elif case == "production":
            manifest["production_admitted"] = True
        else:
            manifest["schema"] = "production"
        path.write_text(json.dumps(manifest))
    with pytest.raises(AssertionError):
        lab.verify_bundle(bundle)


def test_linux_kit_preflight_on_mac_has_no_host_mutation(tmp_path, monkeypatch):
    bundle = minimal_bundle(tmp_path)
    monkeypatch.setattr(lab.sys, "platform", "darwin")

    def no_command(*args, **kwargs):
        raise AssertionError("Mac preflight must not invoke Linux management tools")

    monkeypatch.setattr(lab, "command", no_command)
    report = lab.preflight(bundle)
    assert not report["ready_for_approved_isolated_run"] and report["mutated"] is False
    with pytest.raises(AssertionError):
        lab.bootstrap(Path("/opt/kg-environment-lab-abcdef123456"), bundle)


def test_linux_controller_and_exercise_arguments_are_bounded_and_parseable(monkeypatch):
    monkeypatch.setattr(lab.sys, "executable", "/usr/bin/python3.12")
    base = Path("/opt/kg-environment-lab-abcdef123456")
    bundle = Path("/var/tmp/kg-environment-inputs/bundle")
    args = lab.controller_command(base, bundle)
    assert "--property=RuntimeMaxSec=1450" in args
    assert "--property=CPUQuota=100%" in args
    assert "--property=KillMode=control-group" in args
    assert "--property=MemoryMax=768M" in args
    assert "--property=PrivateNetwork=yes" in args
    assert args[-6:] == ["--mode", "bootstrap", "--base", str(base), "--bundle", str(bundle)]
    exercise = list(map(str, lab.exercise_command(base, bundle)))
    assert exercise[-6:] == ["--mode", "exercise", "--base", str(base), "--bundle", str(bundle)]
    assert not any(arg.startswith("--mode ") for arg in exercise)
    for bad in ("/root/bundle", "/var/tmp/with space", "/var/tmp/$HOME", "/var/tmp/%n"):
        with pytest.raises(AssertionError):
            lab.controller_command(base, Path(bad))


def test_optimized_python_cannot_skip_linux_lab_guards():
    result = subprocess.run(
        [
            sys.executable,
            "-O",
            "-B",
            str(ROOT / "scripts/prelaunch/systemd_linux_lab.py"),
            "--mode",
            "preflight",
        ],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert "optimized_python_is_not_supported_for_this_fixture" in result.stderr
