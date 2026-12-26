"""Reproduce the observed compiled-default temp-path failure; no Linux claim."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.prelaunch import dual_service
from scripts.prelaunch import systemd_linux_lab as lab

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra/scripts"))
adapter = importlib.import_module("environment_systemd_fixture")


def test_all_nginx_temp_paths_use_owned_runtime_directory():
    base = Path("/opt/kg-environment-lab-abcdef123456")
    config = adapter.nginx_config(base).decode()
    properties = adapter.unit_properties(base, "nginx")
    runtime = properties["RuntimeDirectory"]
    assert f"user {properties['User']};\n" in config
    for directive, directory in [
        ("client_body_temp_path", "client"),
        ("proxy_temp_path", "proxy"),
        ("fastcgi_temp_path", "fastcgi"),
        ("uwsgi_temp_path", "uwsgi"),
        ("scgi_temp_path", "scgi"),
    ]:
        assert f"{directive} /run/{runtime}/{directory};\n" in config
    assert properties["RuntimeDirectoryMode"] == "0700"
    assert properties["DynamicUser"] == "yes" and properties["ProtectSystem"] == "strict"
    assert "/var/lib/nginx" not in config and "/var/log/nginx" not in config
    assert f"pid /run/{runtime}/nginx.pid;" in config and "/dev/null" not in config


def test_config_test_uses_validated_numeric_identity_and_running_namespace():
    runtime = object.__new__(adapter.Runtime)
    runtime.public = Path("/opt/kg-environment-lab-abcdef123456/public")
    calls = []

    def anchor():
        calls.append("validated anchor")
        return {"pid": 12345, "uids": [64001] * 4, "gids": [64002] * 4}

    runtime.anchor = anchor
    args = runtime.nginx_test_command()
    assert calls == ["validated anchor"]
    assert args[:10] == [
        adapter.TOOLS["nsenter"],
        "--target",
        "12345",
        "--mount",
        "--net",
        "--setgid",
        "64002",
        "--setuid",
        "64001",
        "--",
    ]
    assert args[10:15] == [adapter.TOOLS["nginx"], "-e", "stderr", "-t", "-p"]
    assert args[-2:] == ["-c", str(runtime.public / "nginx.conf")]


def test_exercise_failure_keeps_child_diagnostic_before_stop(tmp_path, monkeypatch):
    base = tmp_path / "owned-lab"
    (base / "private").mkdir(mode=0o700, parents=True)
    expected = subprocess.CalledProcessError(
        1, ["synthetic-worker"], output="synthetic stdout", stderr="synthetic child traceback"
    )
    calls = []

    def fail(arguments, **kwargs):
        calls.append(arguments)
        raise expected

    monkeypatch.setattr(lab, "exercise_command", lambda *_: ["synthetic-worker"])
    monkeypatch.setattr(lab, "command", fail)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        lab.exercise_with_diagnostics(base, Path("/unused-verified-bundle"))
    assert caught.value is expected and len(calls) == 1
    diagnostic = base / "private/exercise-failure.json"
    evidence = json.loads(diagnostic.read_text())
    assert evidence["returncode"] == 1
    assert evidence["stderr_tail"] == "synthetic child traceback"
    assert evidence["status"] == "FAILED" and evidence["release_gate_eligible"] is False
    assert diagnostic.stat().st_mode & 0o777 == 0o600


def test_selected_case_is_exactly_the_missing_case_and_never_counts_as_full_matrix():
    matrix = lab.exercise_cases()
    selected = lab.exercise_cases("rollback.cut")
    assert len(matrix) == len(set(matrix)) == 18
    assert selected == [("rollback", "rollback.cut")] == [matrix[-1]]
    assert len(selected) == 1
    with pytest.raises(AssertionError, match="unknown_case_selection"):
        lab.exercise_cases("foreign")


def test_selected_case_survives_both_controller_process_boundaries(monkeypatch):
    monkeypatch.setattr(lab.sys, "executable", "/usr/bin/python3.12")
    base = Path("/opt/kg-environment-lab-abcdef123456")
    bundle = Path("/var/tmp/synthetic-owned-bundle")
    for command in (lab.controller_command, lab.exercise_command):
        assert "--case-selection" not in command(base, bundle)
        args = command(base, bundle, "rollback.cut")
        assert args[-2:] == ["--case-selection", "rollback.cut"]
        assert args.count("--case-selection") == 1


def test_timeout_diagnostic_records_exact_limit(tmp_path, monkeypatch):
    base = tmp_path / "owned-lab"
    (base / "private").mkdir(mode=0o700, parents=True)
    monkeypatch.setattr(lab, "exercise_command", lambda *_: ["synthetic-worker"])

    def fail(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(["synthetic-worker"], 1250)

    monkeypatch.setattr(lab, "command", fail)
    with pytest.raises(subprocess.TimeoutExpired):
        lab.exercise_with_diagnostics(base, Path("/unused-bundle"))
    evidence = json.loads((base / "private/exercise-failure.json").read_text())
    assert evidence["error_type"] == "TimeoutExpired" and evidence["timeout_seconds"] == 1250


@pytest.mark.parametrize("case", ["valid", "root", "wrong-user", "uid-mismatch", "gid-mismatch"])
def test_linux_launcher_checks_numeric_dynamic_identity_without_nss(monkeypatch, case):
    base = Path("/opt/kg-environment-lab-abcdef123456")
    entry = {
        "schema": "dual-service-fixture-v1",
        "role": "runtime",
        "base": str(base),
        "user": "foreign" if case == "wrong-user" else "kgelabcdef123456r",
        "environment": "/synthetic-venv",
        "factory": "os_agent_system.main:create_runtime_app",
        "port": 8010,
        "database_url": f"postgresql+psycopg://fixture_runtime@/os_agent_restore_environment?host={base}/public/socket",
    }
    raw = json.dumps(entry).encode()
    path = SimpleNamespace(
        read_bytes=lambda: raw,
        parent=base / "public/entries",
        name=dual_service.hashlib.sha256(raw).hexdigest() + ".json",
    )
    monkeypatch.setattr(dual_service.sys, "platform", "linux")
    monkeypatch.setattr(dual_service.sys, "prefix", "/synthetic-venv")
    monkeypatch.setattr(dual_service.os, "getuid", lambda: 0 if case == "root" else 64001)
    monkeypatch.setattr(
        dual_service.os, "geteuid", lambda: 64002 if case == "uid-mismatch" else 64001
    )
    monkeypatch.setattr(dual_service.os, "getgid", lambda: 64003)
    monkeypatch.setattr(
        dual_service.os, "getegid", lambda: 64004 if case == "gid-mismatch" else 64003
    )
    monkeypatch.setattr(dual_service.os, "environ", {})
    if case == "valid":
        assert dual_service.load_entry(path) == entry
    else:
        with pytest.raises(AssertionError):
            dual_service.load_entry(path)


@pytest.mark.parametrize("case", ["handoff", "foreign", "stuck", "changed-pid"])
def test_service_waits_only_for_exact_env_handoff(monkeypatch, tmp_path, case):
    runtime = object.__new__(adapter.Runtime)
    runtime.root = tmp_path
    (tmp_path / "observations").mkdir(mode=0o700)
    slot = {"environment": {"interpreter": "/synthetic/python"}}
    argv = ["/synthetic/python", "-I", "-B", "/synthetic/service.py", "/synthetic/entry.json"]
    runtime.argv = lambda *_: argv
    runtime.anchor = lambda: {"net": "isolated"}
    wrapper = {
        "pid": 123,
        "net": "isolated",
        "exe": str(Path(adapter.TOOLS["env"]).resolve()),
        "argv": [
            adapter.TOOLS["env"],
            "-i",
            "PATH=/usr/bin:/bin",
            "LANG=C.UTF-8",
            "PYTHONDONTWRITEBYTECODE=1",
            *argv,
        ],
    }
    final = {
        "pid": 124 if case == "changed-pid" else 123,
        "net": "isolated",
        "exe": "/synthetic/python",
        "argv": argv,
    }
    calls = []

    def inspect(_role):
        calls.append("verified unit, UID/GID and namespace")
        if case == "foreign":
            return dict(wrapper, argv=["/foreign"])
        return wrapper if len(calls) == 1 or case == "stuck" else final

    runtime.inspect = inspect
    ticks = iter([0.0, 0.1, 4.0])
    monkeypatch.setattr(adapter.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(adapter.time, "sleep", lambda *_: None)
    if case == "handoff":
        assert runtime.assert_service("runtime", [slot]) == final
        assert len(calls) == 2
    else:
        with pytest.raises(adapter.old.Blocked):
            runtime.assert_service("runtime", [slot])
        assert len(calls) == (1 if case == "foreign" else 2)


@pytest.mark.parametrize("timeout", [False, True])
def test_case_subprocess_result_is_preserved_before_outer_assert(tmp_path, monkeypatch, timeout):
    calls = []
    error = subprocess.TimeoutExpired(
        ["synthetic"], 90, output=b"partial", stderr=b"timeout diagnostic"
    )
    result = subprocess.CompletedProcess(
        ["synthetic"], 2, "refused=precise_reason", "child diagnostic"
    )

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        if timeout:
            raise error
        return result

    monkeypatch.setattr(lab.subprocess, "run", run)
    if timeout:
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            lab.execute_case(["synthetic"], {"PATH": "/usr/bin:/bin"}, tmp_path, "adopt")
        assert caught.value is error
    else:
        assert (
            lab.execute_case(["synthetic"], {"PATH": "/usr/bin:/bin"}, tmp_path, "adopt") is result
        )
    proof = next(tmp_path.glob("execute-adopt-*.json"))
    data = json.loads(proof.read_bytes())
    assert len(calls) == 1 and proof.stat().st_mode & 0o777 == 0o600
    assert data["synthetic"] is True and data["release_gate_eligible"] is False
    assert data["returncode"] == (None if timeout else 2)
    assert data["stderr_tail"] == ("timeout diagnostic" if timeout else "child diagnostic")
