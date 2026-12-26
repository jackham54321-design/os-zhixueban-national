"""Local transport doubles only; never admit a production host or real review."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
from scripts.prelaunch.environment_fixture_setup import Fixture, old, put
from scripts.prelaunch.production_unit_materials import render_unit

production = importlib.import_module("environment_production_release")
ROOT = Path(__file__).resolve().parents[2]


def signed_fixture(monkeypatch):
    fixture = Fixture()
    runtime = fixture.runtime
    runtime.base = Path("/synthetic") / fixture.control.name
    runtime.target = {**old.SITE, "fixture": False, "root": str(runtime.base)}
    runtime.validate_target = lambda _slots, _action: None
    runtime.verify_controller = lambda: None
    for mode, slot in fixture.slots.items():
        slot.update(schema="production-environment-slot-v1", mode=mode)
        put(fixture.control / "slots" / (mode + ".json"), slot)
    put(runtime.active, fixture.slots["before"])
    put(runtime.running, {"active_sha256": old.digest(runtime.active.read_bytes())})
    runtime.config["allowed_active_sha256"] = [
        old.digest(old.canonical(slot) + b"\n") for slot in fixture.slots.values()
    ]
    fixture.payload.update(
        schema=production.SCHEMA,
        implementation=production.implementation(),
        target=runtime.target,
        independent_review={
            "status": "PASS",
            "implementation": production.implementation(),
            "report_sha256": "a" * 64,
            "provenance": "ephemeral unit-test double; not an actual review",
        },
    )
    fixture.payload["authorization"]["release_contract"] = production.CONTRACT
    for mode in fixture.slots:
        fixture.payload["slots"][mode]["sha256"] = old.digest(
            (fixture.control / "slots" / (mode + ".json")).read_bytes()
        )
    prepared = {
        "schema": "production-environment-prepared-v1",
        "status": "PREPARED_ONLY_NOT_ADOPTED",
        "target": runtime.target,
        "implementation": production.implementation(),
        "slots": fixture.payload["slots"],
    }
    put(fixture.control / "prepare.done.json", prepared)
    fixture.payload["prepared_sha256"] = old.digest(old.canonical(prepared))
    fixture.sign()
    monkeypatch.setattr(production, "TRUST", fixture.trust)
    return fixture, production.Executor(fixture.control, fixture.approval, runtime)


@pytest.mark.parametrize("role", production.SERVICES)
def test_exact_unit_delta_keeps_existing_permissions_and_credentials(role):
    unit = production.SERVICES[role][0]
    raw = (ROOT / "infra/systemd" / unit).read_bytes()
    env = production.RELEASES / "school-final-env-synthetic-20261024/public/environments/candidate"
    candidate = render_unit(
        raw,
        expected_sha256=old.digest(raw),
        environment=env,
        role="runtime" if role == "api" else role,
    )
    production.unit_delta(raw, candidate, env, role)
    with pytest.raises(old.Blocked, match="non_scoped_unit_change"):
        production.unit_delta(
            raw, candidate.replace(b"ProtectSystem=strict", b"ProtectSystem=no"), env, role
        )


@pytest.mark.parametrize(
    "path",
    [
        "/tmp/school-final-env-synthetic",
        "/www/os-agent-system/.environment-releases/../escape",
        "/www/os-agent-system/.environment-releases/school-final-env-$HOST",
    ],
)
def test_fixed_base_rejects_foreign_or_interpolated_paths(path):
    with pytest.raises(old.Blocked):
        production.fixed_base(path)


@pytest.mark.parametrize("action", ["adopt", "rollback"])
@pytest.mark.parametrize("tamper", [False, True])
def test_full_executor_recover_validates_parked_nginx_before_repair(monkeypatch, action, tamper):
    """Real controller/validation/parser/renames; service/DB/COS transports are doubles."""
    fixture, _ = signed_fixture(monkeypatch)
    runtime = fixture.runtime
    live = fixture.root / "configuration"
    live.mkdir(mode=0o700)
    runtime.paths = {name: live / name for name in production.PATHS}
    runtime.payload = fixture.payload
    runtime.payload["production_baseline"] = {"pids": {role: "123" for role in production.SERVICES}}
    for name, path in runtime.paths.items():
        put(path, (name + "-before").encode())
    pending = fixture.control / "pending"
    pending.mkdir(mode=0o700)
    for mode, slot in fixture.slots.items():
        slot["components"] = {}
        for name in runtime.paths:
            data = (name + "-" + mode).encode()
            slot["components"][name] = {"sha256": old.digest(data)}
            if mode != "before":
                put(pending / (mode + "-" + name), data)
        put(fixture.control / "slots" / (mode + ".json"), slot)
        fixture.payload["slots"][mode]["sha256"] = old.digest(
            (fixture.control / "slots" / (mode + ".json")).read_bytes()
        )
    put(runtime.active, fixture.slots["before"])
    put(runtime.running, {"active_sha256": old.digest(runtime.active.read_bytes())})
    runtime.config["allowed_active_sha256"] = [
        old.digest(old.canonical(slot) + b"\n") for slot in fixture.slots.values()
    ]
    prepared = old.load(fixture.control / "prepare.done.json")
    prepared["slots"] = fixture.payload["slots"]
    put(fixture.control / "prepare.done.json", prepared)
    fixture.payload["prepared_sha256"] = old.digest(old.canonical(prepared))
    fixture.sign()
    stable = "# configuration file /synthetic/nginx.conf:\ninclude /synthetic/conf.d/*.conf;\n"
    runtime.expected_nginx_context = old.digest(stable.encode())
    runtime.command = lambda _args: (
        stable
        + (
            "# configuration file "
            + str(runtime.paths["nginx"])
            + ":\n"
            + runtime.paths["nginx"].read_text()
            + "\n"
            if runtime.paths["nginx"].exists()
            else ""
        )
    )
    runtime.nginx_context = MethodType(production.Runtime.nginx_context, runtime)
    runtime.valid_parked_component = MethodType(production.Runtime.valid_parked_component, runtime)
    runtime.validate_target = MethodType(production.Runtime.validate_target, runtime)
    runtime.state = lambda _role: {"ActiveState": "active", "MainPID": "123"}
    original_start = runtime.start
    crash_at = [action + ".nginx.parked"]

    def fault(point):
        if point == crash_at[0]:
            raise RuntimeError("synthetic crash after parked rename")

    def start(slot):
        mode = slot["mode"]
        operation = "adopt" if mode == "candidate" else "rollback"
        for name, path in runtime.paths.items():
            production.retained_exchange(
                fixture.control,
                path,
                pending / (mode + "-" + name),
                action=operation,
                name=name,
                allowed={s["components"][name]["sha256"] for s in fixture.slots.values()},
                wanted=slot["components"][name]["sha256"],
                fault=fault,
                guard=lambda: None,
                candidate_source=pending / ("candidate-" + name),
                candidate_sha256=fixture.slots["candidate"]["components"][name]["sha256"],
                baseline_sha256=fixture.slots["before"]["components"][name]["sha256"],
            )
        original_start(slot)

    runtime.start = start
    monkeypatch.setattr(production.Executor, "gate", production.core.Executor.gate)
    executor = production.Executor(fixture.control, fixture.approval, runtime)
    if action == "rollback":
        executor.execute("adopt")
    with pytest.raises(RuntimeError, match="synthetic crash"):
        executor.execute(action)
    assert not runtime.paths["nginx"].exists()
    preserved_answers = runtime.snapshot()
    if tamper:
        put(fixture.control / (action + "-before-nginx"), b"unsigned preimage")
    crash_at[0] = None
    fresh = production.Executor(fixture.control, fixture.approval, runtime)
    if tamper:
        with pytest.raises(old.Blocked, match="missing_unrecorded_component:nginx"):
            fresh.execute("recover")
        assert not runtime.paths["nginx"].exists()
    else:
        assert fresh.execute("recover")["status"] == "PRODUCTION_COMPATIBLE_FALLBACK_CLOSED"
        assert runtime.paths["nginx"].read_bytes() == b"nginx-fallback"
    assert runtime.snapshot() == preserved_answers


@pytest.mark.parametrize("foreign_config", [False, True])
def test_readonly_snapshot_pins_local_docker_and_drops_inherited_context(
    monkeypatch, tmp_path, foreign_config
):
    runtime = object.__new__(production.Runtime)
    runtime.root = tmp_path
    config = tmp_path / "docker-cli"
    config.mkdir(mode=0o700)
    tool = tmp_path / "docker"
    put(tool, b"synthetic Docker transport")
    monkeypatch.setitem(production.TOOLS, "docker", str(tool))
    runtime.config = {"tools": {"docker": old.digest(tool.read_bytes())}}
    calls = []
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "PGPASSWORD"):
        monkeypatch.setenv(key, "synthetic-hostile-value")
    rows = [
        {
            "revision": "d2e4f6a8b0c2",
            "database": "os_agent",
            "cluster": "os-agent-production-lhins-fkzfrlxk",
            "read_only": "on",
        },
        {"bindings": [], "pointer": "synthetic-pointer"},
        *[
            {"table": table, "rows": {}}
            for table in (
                "learning_events",
                "learning_sessions",
                "stage_attempts",
                "question_attempts",
            )
        ],
    ]

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, rows)))

    monkeypatch.setattr(production.subprocess, "run", run)
    if foreign_config:
        put(config / "config.json", b"{}")
        with pytest.raises(old.Blocked, match="nonempty_private_docker_configuration"):
            runtime.snapshot()
        assert calls == []
    else:
        assert runtime.snapshot()["revision"] == "d2e4f6a8b0c2"
        args, options = calls[0]
        assert args[:4] == [
            str(tool),
            "--host=unix:///var/run/docker.sock",
            "--config",
            str(config),
        ]
        assert options["env"] == {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        assert options["timeout"] == 35
        assert options["input"].startswith("BEGIN READ ONLY;") and options["input"].endswith(
            "ROLLBACK;"
        )


@pytest.mark.parametrize("case", ["valid", "foreign-root", "tree", "helper"])
def test_prepared_controller_and_backup_helper_are_rechecked(monkeypatch, tmp_path, case):
    runtime = object.__new__(production.Runtime)
    runtime.root = tmp_path
    helper = tmp_path / "inputs/retained_container_pg_dump.py"
    helper.parent.mkdir(mode=0o700)
    put(helper, b"synthetic protected helper")
    identity = {
        "root": str(tmp_path / "controller-env"),
        "tree_sha256": "a" * 64,
        "kind": "installed-venv",
    }
    runtime.config = {
        "controller_environment": identity,
        "backup_helper_sha256": old.digest(helper.read_bytes()),
    }
    if case == "foreign-root":
        identity["root"] = "/foreign"
    if case == "helper":
        put(helper, b"changed")
    calls = []

    def inspect(root, expected):
        calls.append(root)
        old.need(case != "tree", "environment_bytes_drift")
        return {key: value for key, value in expected.items() if key != "kind"}

    monkeypatch.setattr(production.core, "environment_identity", inspect)
    if case == "valid":
        runtime.verify_controller()
    else:
        with pytest.raises(old.Blocked):
            runtime.verify_controller()
    assert len(calls) == (0 if case == "foreign-root" else 1)


def test_production_validation_uses_distinct_signed_contract(monkeypatch):
    fixture, executor = signed_fixture(monkeypatch)
    executor.validate("adopt")
    assert set(executor.slots) == {"before", "candidate", "fallback"}
    assert not (fixture.control / "adopt.intent.json").exists()


@pytest.mark.parametrize(
    "case",
    ["fixture", "contract", "review", "review-source", "controller", "slot", "action", "signature"],
)
def test_production_scope_tampering_is_rejected_before_intent(monkeypatch, case):
    fixture, _ = signed_fixture(monkeypatch)
    if case == "fixture":
        fixture.payload["target"]["fixture"] = True
    elif case == "contract":
        fixture.payload["authorization"]["release_contract"] = "local_isolated_environment_v1"
    elif case == "review":
        fixture.payload["independent_review"]["status"] = "FAIL"
    elif case == "review-source":
        fixture.payload["independent_review"]["implementation"]["production_adapter"] = "0" * 64
    elif case == "controller":
        fixture.payload["implementation"]["controller"] = "0" * 64
    elif case == "slot":
        fixture.payload["slots"]["candidate"]["file"] = "../outside.json"
    elif case == "action":
        fixture.payload["authorization"]["actions"] = ["recover"]
    else:
        fixture.payload["gate"]["snapshot_sha256"] = "0" * 64
    if case != "signature":
        fixture.sign()
    else:
        put(fixture.approval, fixture.payload)
    executor = production.Executor(fixture.control, fixture.approval, fixture.runtime)
    with pytest.raises((old.Blocked, ValueError)):
        executor.execute("adopt")
    assert not (fixture.control / "adopt.intent.json").exists()


@pytest.mark.parametrize(
    "evidence",
    [
        {"synthetic": True, "release_gate_eligible": False},
        {"synthetic": False, "release_gate_eligible": False},
        {},
    ],
)
def test_synthetic_gate_cannot_be_promoted_to_production(monkeypatch, evidence):
    fixture, executor = signed_fixture(monkeypatch)
    put(fixture.control / "maintenance-evidence.json", evidence)
    with pytest.raises(old.Blocked, match="synthetic_or_ineligible_production_gates"):
        executor.execute("adopt")
    assert not (fixture.control / "adopt.intent.json").exists()


def test_gate_requires_original_real_backup_contract_after_eligibility_label(monkeypatch):
    fixture, executor = signed_fixture(monkeypatch)
    # A label alone cannot bypass the original signed production evidence chain.
    put(
        fixture.control / "maintenance-evidence.json",
        {"synthetic": False, "release_gate_eligible": True},
    )
    with pytest.raises((KeyError, old.Blocked)):
        executor.execute("adopt")
    assert not (fixture.control / "adopt.intent.json").exists()


def test_full_signed_lifecycle_with_transport_doubles_keeps_post_adoption_answer(monkeypatch):
    fixture, _ = signed_fixture(monkeypatch)
    now = datetime.now(UTC)
    created = now - timedelta(seconds=30)
    backup_id = created.strftime("%Y%m%dT%H%M%SZ-") + "a1b2c3d4"
    prefix = "os-agent/postgresql/" + created.strftime("%Y/%m/%d/") + backup_id + "/"
    backup = {
        "status": "verified",
        "database": "os_agent",
        "cluster": "os-agent-production-lhins-fkzfrlxk",
        "backup_id": backup_id,
        "created_at": created.isoformat(),
    }
    for kind, filename in (("dump", "database.pgcustom"), ("manifest", "manifest.json")):
        backup[kind] = {
            "verified": True,
            "server_side_encryption": "AES256",
            "bucket": "os-agent-backup-1407321759",
            "size_bytes": 42,
            "key": prefix + filename,
            "sha256": "b" * 64,
        }
    restore = {
        "backup_id": backup_id,
        "database": "os_agent_restore_synthetic_transport_double",
        "exit_code": 0,
        "revision": "d2e4f6a8b0c2",
        "application_ready": True,
        "sha256_verified": True,
        "dump_sha256": "b" * 64,
        "verified_at": (now - timedelta(seconds=10)).isoformat(),
    }
    drained = (now - timedelta(seconds=45)).isoformat()
    files = {
        "backup-receipt.json": backup,
        "restore-receipt.json": restore,
        "drain-receipt.json": {"drained_at": drained},
    }
    for name, value in files.items():
        put(fixture.control / name, value)
    gates = {
        "release_id": fixture.control.name,
        "target": fixture.runtime.target,
        "drained_at": drained,
        "backup": backup,
        "restore": restore,
        "synthetic": False,
        "release_gate_eligible": True,
        "test_provenance": "transport doubles in unit test; never a real production receipt",
        "evidence_files": {name: old.inventory(fixture.control / name)["sha256"] for name in files},
    }
    put(fixture.control / "maintenance-evidence.json", gates)
    fixture.payload["maintenance_evidence_sha256"] = old.digest(old.canonical(gates))
    fixture.sign()
    executor = production.Executor(fixture.control, fixture.approval, fixture.runtime)
    assert executor.execute("adopt")["status"] == "PRODUCTION_ENVIRONMENT_ADOPTED_CLOSED"
    after = fixture.append_answer()
    assert executor.execute("rollback")["status"] == "PRODUCTION_COMPATIBLE_FALLBACK_CLOSED"
    assert fixture.runtime.snapshot() == after
    assert old.load(fixture.runtime.active) == fixture.slots["fallback"]
    with pytest.raises(old.Blocked):
        executor.execute("recover")


EXCHANGE_CHILD = r"""
import importlib,json,os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
p=importlib.import_module('environment_production_release');old=p.old
root=Path(sys.argv[2]);action=sys.argv[3];crash=sys.argv[4]
def fault(point):
    if point == crash: os._exit(86)
for name in p.PATHS:
    allowed={old.digest((name+'-before').encode())}
    if action=='rollback':allowed.add(old.digest((name+'-candidate').encode()))
    wanted=old.digest((name+('-candidate' if action=='adopt' else '-fallback')).encode())
    p.retained_exchange(root/'control',root/'live'/name,root/'pending'/(action+'-'+name),
        action=action,name=name,allowed=allowed,wanted=wanted,fault=fault,guard=lambda:None,
        candidate_source=root/'pending'/('adopt-'+name),
        candidate_sha256=old.digest((name+'-candidate').encode()),
        baseline_sha256=old.digest((name+'-before').encode()))
"""


@pytest.mark.parametrize("name", production.PATHS)
@pytest.mark.parametrize("action", ["adopt", "rollback"])
def test_fresh_process_repairs_each_partial_config_exchange_without_touching_answers(
    tmp_path, name, action
):
    for folder in ("control", "live", "pending"):
        (tmp_path / folder).mkdir(mode=0o700)
    before = b"old answer\nnew answer after adoption\n"
    put(tmp_path / "answers", before)
    for key in production.PATHS:
        put(tmp_path / "live" / key, (key + "-before").encode())
        for operation, mode in (("adopt", "candidate"), ("rollback", "fallback")):
            put(tmp_path / "pending" / (operation + "-" + key), (key + "-" + mode).encode())

    def run(operation, crash="none"):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                EXCHANGE_CHILD,
                str(ROOT / "infra/scripts"),
                str(tmp_path),
                operation,
                crash,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

    if action == "rollback":
        assert run("adopt").returncode == 0
    stopped = run(action, action + "." + name + ".parked")
    assert stopped.returncode == 86, stopped.stderr
    # Always recover to the compatible fallback; never resume old code/dump.
    recovered = run("rollback")
    assert recovered.returncode == 0, recovered.stderr
    for key in production.PATHS:
        assert (tmp_path / "live" / key).read_bytes() == (key + "-fallback").encode()
    assert (tmp_path / "answers").read_bytes() == before


def test_exchange_guard_is_checked_before_rename(tmp_path):
    control = tmp_path / "control"
    control.mkdir(mode=0o700)
    live, source = tmp_path / "live", tmp_path / "source"
    put(live, b"old")
    put(source, b"new")

    def expired():
        raise old.Blocked("window_expired")

    with pytest.raises(old.Blocked, match="window_expired"):
        production.retained_exchange(
            control,
            live,
            source,
            action="adopt",
            name="api",
            allowed={old.digest(b"old")},
            wanted=old.digest(b"new"),
            fault=lambda _: None,
            guard=expired,
        )
    assert live.read_bytes() == b"old" and source.read_bytes() == b"new"


def test_unknown_unit_dropin_is_rejected_before_stop():
    runtime = object.__new__(production.Runtime)
    runtime.paths = dict(production.PATHS)
    runtime.command = lambda _args: (
        "FragmentPath=/etc/systemd/system/os-agent-api.service\nDropInPaths=/tmp/foreign.conf\n"
        "User=os-agent\nGroup=os-agent\nMainPID=1234\nActiveState=active\nTransient=no\n"
    )
    with pytest.raises(old.Blocked, match="production_unit_identity_drift"):
        runtime.state("api")


def test_daemon_failure_is_not_reported_as_stopped():
    runtime = object.__new__(production.Runtime)
    calls = []

    def state(role):
        calls.append(role)
        return (
            {"MainPID": "0", "ActiveState": "inactive"}
            if role == "api"
            else {"MainPID": "42", "ActiveState": "active"}
        )

    runtime.state = state
    assert runtime.stopped() is False
    assert calls == ["api", "identity"]
