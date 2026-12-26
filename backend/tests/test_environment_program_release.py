"""Local candidate contract only; each crash uses a fresh controller process."""

from __future__ import annotations

import copy
import fcntl
import os
import signal
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from scripts.prelaunch.environment_fixture_setup import Fixture, controller, old, put

ADOPT_POINTS = [
    "adopt.intent",
    "adopt.stop.effect",
    "adopt.stop.done",
    "adopt.activate.parked",
    "adopt.activate.effect",
    "adopt.activate.done",
    "adopt.start.effect",
    "adopt.start.done",
    "adopt.ready.effect",
    "adopt.ready.done",
]
ROLLBACK_POINTS = [
    "rollback.intent",
    "rollback.stop.effect",
    "rollback.stop.done",
    "rollback.cut",
    "rollback.activate.parked",
    "rollback.activate.effect",
    "rollback.activate.done",
    "rollback.start.effect",
    "rollback.start.done",
    "rollback.ready.effect",
    "rollback.ready.done",
]


@pytest.mark.parametrize("point", ADOPT_POINTS)
@pytest.mark.parametrize("kill", [False, True], ids=["exit86", "sigkill"])
def test_fresh_process_recovers_each_adoption_interruption(point, kill):
    f = Fixture()
    before = f.runtime.snapshot()
    stopped = f.run("adopt", point=point, kill=kill)
    assert stopped.returncode == (-signal.SIGKILL if kill else 86), stopped.stderr
    assert f.run("adopt").returncode == 2  # Never replay a consumed adopt intent.
    recovered = f.run("recover")
    assert recovered.returncode == 0, recovered.stderr
    assert old.load(f.runtime.active) == f.slots["fallback"]
    assert f.runtime.snapshot() == before
    assert not f.runtime.stopped() and f.runtime.closed()
    assert f.run("recover").returncode == 2


@pytest.mark.parametrize("point", ROLLBACK_POINTS)
@pytest.mark.parametrize("kill", [False, True], ids=["exit86", "sigkill"])
def test_fresh_process_rollback_recovery_keeps_new_answers(point, kill):
    f = Fixture()
    assert f.run("adopt").returncode == 0
    after_new_answer = f.append_answer()
    stopped = f.run("rollback", point=point, kill=kill)
    assert stopped.returncode == (-signal.SIGKILL if kill else 86), stopped.stderr
    recovered = f.run("recover")
    assert recovered.returncode == 0, recovered.stderr
    assert f.runtime.snapshot() == after_new_answer
    assert old.load(f.runtime.active) == f.slots["fallback"]
    assert f.run("rollback").returncode == 2


def test_terminal_receipt_is_not_replayed_and_old_assets_remain():
    f = Fixture()
    assert f.run("adopt", point="adopt.finished", kill=True).returncode == -signal.SIGKILL
    assert f.run("recover").returncode == 2  # Adoption completed: explicit rollback required.
    after = f.append_answer()
    assert f.run("rollback", point="rollback.finished", kill=True).returncode == -signal.SIGKILL
    assert f.run("recover").returncode == 2
    assert f.runtime.snapshot() == after
    assert (f.root / "assets/old-hash.js").is_file()
    assert (f.root / "assets/new-hash.js").is_file()


@pytest.mark.parametrize(
    "case",
    [
        "signature",
        "environment",
        "mode",
        "lock",
        "asset",
        "gate",
        "active",
        "open",
        "target",
        "window",
        "action",
        "slot-path",
        "implementation",
    ],
)
def test_tampering_is_rejected_before_intent(case):
    f = Fixture()
    if case == "signature":
        f.payload["gate"]["snapshot_sha256"] = "0" * 64
        put(f.approval, f.payload)
    elif case == "environment":
        put(f.root / "environments/candidate/synthetic-package", b"tampered")
    elif case == "mode":
        slot = copy.deepcopy(f.slots["candidate"])
        slot["flags"]["OS_AGENT_SCHOOL_FINAL_BANK_ENABLED"] = "false"
        put(f.control / "slots/candidate.json", slot)
        f.payload["slots"]["candidate"]["sha256"] = old.digest(
            (f.control / "slots/candidate.json").read_bytes()
        )
        f.sign()
    elif case == "lock":
        put(f.root / "inputs/production.lock", b"drift")
    elif case == "asset":
        put(f.root / "assets/old-hash.js", b"different old asset")
    elif case == "gate":
        put(f.control / "asgi.json", {"synthetic": True, "release_gate_eligible": True})
    elif case == "active":
        put(f.runtime.active, {"unexpected": "environment"})
    elif case == "open":
        put(f.root / "public-open", b"open")
    else:
        if case == "target":
            f.payload["target"]["fixture"] = False
        elif case == "window":
            f.payload["maintenance_window"]["end"] = (
                datetime.now(UTC) - timedelta(seconds=1)
            ).isoformat()
        elif case == "action":
            f.payload["authorization"]["actions"] = ["recover"]
        elif case == "slot-path":
            f.payload["slots"]["candidate"]["file"] = "../outside.json"
        else:
            f.payload["implementation"]["controller"] = "0" * 64
        f.sign()
    assert f.run("adopt").returncode == 2
    assert not (f.control / "adopt.intent.json").exists()


def test_target_lock_blocks_second_controller():
    f = Fixture()
    fd = os.open(f.root / "environment-target.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert f.run("adopt").returncode == 2
        assert not (f.control / "adopt.intent.json").exists()
    finally:
        os.close(fd)


def test_cut_and_late_write_do_not_get_overwritten():
    f = Fixture()
    before_stop = f.runtime.stop

    def stop_with_late_answer():
        before_stop()
        f.append_answer()

    f.runtime.stop = stop_with_late_answer
    with pytest.raises(old.Blocked, match="accepted_write_after_cut"):
        f.executor().execute("adopt")
    f.runtime.stop = before_stop
    assert f.executor().execute("recover")["database_restored"] is False
    assert "new-answer" in f.runtime.snapshot()["rows"]["learning_events"]


def test_fresh_recovery_authorization_is_bound_to_original_scope():
    f = Fixture()
    assert f.run("adopt", point="adopt.activate.parked").returncode == 86
    anchor = old.load(f.control / "adopt.intent.json")["authorization_sha256"]
    f.payload["parent_authorization_sha256"] = anchor
    f.payload["authorization"]["actions"] = ["recover"]
    f.sign()
    assert f.run("recover").returncode == 0


def test_lost_or_changed_old_answer_blocks_rollback():
    f = Fixture()
    assert f.run("adopt").returncode == 0
    data = f.runtime.snapshot()
    data["rows"]["learning_events"]["old"] = old.digest(b"changed old answer")
    put(f.root / "database.json", data)
    assert f.run("rollback").returncode == 2
    assert not (f.control / "rollback.intent.json").exists()


def test_second_cut_check_catches_write_between_gate_and_intent():
    f = Fixture()
    executor = f.executor()
    check_gate = executor.gate

    def gate_then_write():
        check_gate()
        f.append_answer()

    executor.gate = gate_then_write
    with pytest.raises(old.Blocked, match="database_changed_before_intent"):
        executor.execute("adopt")
    assert not (f.control / "adopt.intent.json").exists()


def test_adopt_snapshot_tampering_cannot_authorize_lost_history():
    f = Fixture()
    assert f.run("adopt", point="adopt.activate.parked").returncode == 86
    path = f.control / "adopt.intent.json"
    data = old.load(path)
    data["snapshot"]["rows"]["learning_events"] = {}
    put(path, data)
    assert f.run("recover").returncode == 2


def test_pending_rollback_cut_cannot_redefine_an_old_answer():
    f = Fixture()
    assert f.run("adopt").returncode == 0
    f.append_answer()
    assert f.run("rollback", point="rollback.cut").returncode == 86
    current = f.runtime.snapshot()
    current["rows"]["learning_events"]["old"] = old.digest(b"changed history")
    put(f.root / "database.json", current)
    path = f.control / "rollback-cut.json"
    cut = old.load(path)
    cut["snapshot"] = current
    put(path, cut)
    assert f.run("recover").returncode == 2


def test_expiry_after_readiness_cannot_publish_terminal_success():
    f = Fixture()
    original_fault = f.runtime.fault

    def expire(point):
        original_fault(point)
        if point == "adopt.ready.done":
            f.runtime.now = lambda: datetime.now(UTC) + timedelta(hours=2)

    f.runtime.fault = expire
    with pytest.raises(old.Blocked, match="window_expired"):
        f.executor().execute("adopt")
    assert not (f.control / "adopt.done.json").exists()
    assert f.run("recover").returncode == 0


def test_bytecode_drift_is_checked_before_environment_python_runs(monkeypatch):
    f = Fixture()
    env = f.root / "environments" / "guard"
    subprocess.run(
        ["uv", "venv", "--python", sys.executable, str(env)], check=True, capture_output=True
    )
    if (env / ".lock").exists():
        (env / ".lock").chmod(0o600)
    sealed = controller.environment_identity(env)
    put(env / "extra.pyc", b"synthetic unsealed bytecode")
    monkeypatch.setattr(
        controller.subprocess,
        "run",
        lambda *a, **k: pytest.fail("must reject drift before running environment Python"),
    )
    with pytest.raises(old.Blocked, match="environment_bytes_drift"):
        controller.environment_identity(env, expected=sealed)


def test_write_after_readiness_is_preserved_but_not_published_as_success():
    f = Fixture()
    check = f.runtime.ready

    def ready_then_accept_write(slot):
        check(slot)
        current = f.runtime.snapshot()
        current["rows"]["learning_events"]["after-ready"] = old.digest(b"late saved answer")
        put(f.root / "database.json", current)

    f.runtime.ready = ready_then_accept_write
    with pytest.raises(old.Blocked, match="accepted_write_after_activation_cut"):
        f.executor().execute("adopt")
    assert not (f.control / "adopt.done.json").exists()
    assert f.run("recover").returncode == 0
    assert "after-ready" in f.runtime.snapshot()["rows"]["learning_events"]
