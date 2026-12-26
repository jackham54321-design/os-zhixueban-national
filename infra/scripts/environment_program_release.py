"""Signed environment-slot controller; currently admitted only to local isolation.

Environments stay at their final paths. Only the active descriptor is exchanged.
No dependency installation, DB writes/restores, public opening or production
adapter is exposed by this controller.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import school_final_program_release as old

SCHEMA = "school-final-environment-release-v1"
MODES = ("before", "candidate", "fallback")


def private_sha(path):
    return old.digest(old.safe(path, directory=False, private=True).read_bytes())


def environment_identity(root, expected=None):
    """Bind bytes, modes, final prefix, interpreter and installed distributions."""
    root = old.safe(Path(root), directory=True)
    python = root / "bin/python"
    interpreter = python.resolve(strict=True)
    old.need(interpreter.is_file(), "missing_interpreter")
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            old.need(
                (
                    path.parent == root / "bin"
                    and path.name.startswith("python")
                    and path.resolve() == interpreter
                )
                or (relative == "lib64" and path.resolve() == root / "lib"),
                "unexpected_environment_symlink",
            )
            files[relative] = {"link": os.readlink(path)}
        elif path.is_dir():
            files[relative] = {"mode": path.stat().st_mode & 0o777}
        else:
            old.safe(path, directory=False)
            files[relative] = {
                "mode": path.stat().st_mode & 0o777,
                "sha256": old.digest(path.read_bytes()),
            }
    static = {
        "root": str(root),
        "tree_sha256": old.digest(old.canonical(files)),
        "interpreter": str(interpreter),
        "interpreter_sha256": old.digest(interpreter.read_bytes()),
    }
    if expected is not None:
        # Check bytes, including bytecode/.pth and the interpreter, before
        # executing that environment to collect its runtime metadata.
        old.need(
            all(expected[k] == v for k, v in static.items()), "environment_bytes_drift"
        )
    script = (
        "import json,sys,sysconfig,platform,importlib.metadata as m;"
        "print(json.dumps({'prefix':sys.prefix,'abi':sysconfig.get_config_var('SOABI'),"
        "'version':platform.python_version(),'system':platform.system(),"
        "'machine':platform.machine(),'distributions':sorted((d.metadata['Name'],d.version) "
        "for d in m.distributions())}))"
    )
    output = subprocess.run(
        [str(python), "-I", "-B", "-c", script],
        env={"PATH": "/usr/bin:/bin"},
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    metadata = json.loads(output.stdout)
    old.need(Path(metadata["prefix"]).resolve() == root, "venv_prefix_drift")
    return {**static, "runtime": metadata}


def implementation():
    return {
        "controller": old.digest(Path(__file__).read_bytes()),
        "legacy_primitives": old.digest(Path(old.__file__).read_bytes()),
    }


class Executor:
    def __init__(self, control, authorization, trust, runtime):
        self.control = old.safe(Path(control), directory=True, private=True)
        self.authorization = Path(authorization)
        self.trust = Path(trust)
        self.runtime = runtime
        runtime.guard(self.control)
        old.need(
            self.authorization.parent == self.control
            and self.trust.parent == runtime.root,
            "authority_path_outside_fixture",
        )
        self.payload = old.load(self.authorization)
        self.auth_sha = old.digest(old.canonical(self.payload))

    def scope(self, payload=None):
        p = self.payload if payload is None else payload
        return old.digest(
            old.canonical(
                {
                    k: v
                    for k, v in p.items()
                    if k
                    not in {
                        "authorization",
                        "maintenance_window",
                        "parent_authorization_sha256",
                    }
                }
            )
        )

    @contextmanager
    def locked(self):
        path = self.runtime.root / "environment-target.lock"
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            old.need(
                info.st_uid == os.getuid() and not info.st_mode & 0o077, "unsafe_lock"
            )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise old.Blocked("executor_busy") from error
            yield
        finally:
            os.close(fd)

    def validate(self, action):
        p, r = self.payload, self.runtime
        old.verify_release_authorization_signature(p, trust_path=self.trust)
        a = p["authorization"]
        old.need(
            p["schema"] == SCHEMA and p["implementation"] == implementation(),
            "controller_drift",
        )
        old.need(
            p["target"] == r.target and r.target.get("fixture") is True,
            "production_adapter_not_admitted",
        )
        old.need(
            a["release_contract"] == "local_isolated_environment_v1"
            and a["decision"] == "approved",
            "not_approved",
        )
        old.need(
            a["course_id"] == old.COURSE
            and action in a["actions"]
            and set(a["actions"]) <= {"adopt", "rollback", "recover"},
            "action_not_approved",
        )
        approved, expiry = old.date(a["approved_at"]), old.date(a["expires_at"])
        start, end = (
            old.date(p["maintenance_window"][key]) for key in ("start", "end")
        )
        now = r.now()
        old.need(
            approved <= start <= now <= end <= expiry <= approved + timedelta(hours=24)
            and end - start <= timedelta(minutes=60),
            "outside_approved_window",
        )
        if action == "adopt":
            old.need(now < start + timedelta(minutes=35), "adoption_cutoff")
        old.need(
            re.fullmatch(r"school-final-env-[a-z0-9-]{6,64}", p["release_id"])
            and self.control.name == p["release_id"],
            "wrong_release_id",
        )
        old.need(set(p["slots"]) == set(MODES), "bad_slot_shape")
        old.need(p["preserve_bindings"] == r.expected_bindings, "binding_scope_drift")
        r.guard(self.control)
        old.need(r.closed(), "public_entry_not_closed")
        self.slots = {}
        for mode in MODES:
            item = p["slots"][mode]
            old.need(item["file"] == "slots/" + mode + ".json", "bad_slot_path")
            path = self.control / item["file"]
            old.need(
                old.digest(old.safe(path, directory=False, private=True).read_bytes())
                == item["sha256"],
                "slot_descriptor_drift",
            )
            slot = old.load(path)
            r.verify_slot(slot)
            old.need(slot["schema"] == "environment-slot-v1", "bad_environment_slot")
            old.need(
                slot["flags"]
                == dict(
                    old.ENV_VALUES,
                    OS_AGENT_SCHOOL_FINAL_BANK_ENABLED="true"
                    if mode == "candidate"
                    else "false",
                ),
                "entry_flag_drift",
            )
            self.slots[mode] = slot
        r.verify_asset_union(self.slots)

    def guard_live(self):
        now = self.runtime.now()
        old.need(
            now <= old.date(self.payload["maintenance_window"]["end"])
            and now <= old.date(self.payload["authorization"]["expires_at"]),
            "window_expired",
        )
        old.need(self.runtime.closed(), "public_entry_not_closed")

    def archive(self):
        path = self.control / ("authorization-" + self.auth_sha + ".json")
        if path.exists():
            old.need(old.load(path) == self.payload, "authorization_archive_drift")
        else:
            old.write_new(path, self.payload)

    def admit_origin(self, intent):
        original_sha = intent["authorization_sha256"]
        old.need(
            isinstance(original_sha, str)
            and re.fullmatch(r"[0-9a-f]{64}", original_sha),
            "invalid_receipt_authority",
        )
        old.need(intent["scope_sha256"] == self.scope(), "intent_scope_drift")
        if original_sha != self.auth_sha:
            original = old.load(
                self.control / ("authorization-" + original_sha + ".json")
            )
            old.verify_release_authorization_signature(original, trust_path=self.trust)
            anchor = old.load(self.control / "adopt.intent.json")[
                "authorization_sha256"
            ]
            old.need(
                old.digest(old.canonical(original)) == original_sha
                and self.scope(original) == self.scope()
                and self.payload.get("parent_authorization_sha256") == anchor
                and set(self.payload["authorization"]["actions"])
                <= {"rollback", "recover"},
                "recovery_reauthorization_drift",
            )

    def intent(self, action, snapshot):
        self.archive()
        old.write_new(
            self.control / (action + ".intent.json"),
            {
                "authorization_sha256": self.auth_sha,
                "scope_sha256": self.scope(),
                "snapshot": snapshot,
                "at": old.stamp(),
            },
        )
        self.runtime.fault(action + ".intent")

    def step(self, action, name, effect):
        self.guard_live()
        intent = self.control / f"{action}.{name}.intent.json"
        data = {"scope_sha256": self.scope(), "action": action, "step": name}
        if intent.exists():
            old.need(old.load(intent) == data, "step_intent_drift")
        else:
            old.write_new(intent, data)
        # Effects are reconciled against observed state even when a done file
        # exists. A receipt is never a substitute for the active descriptor/DB.
        effect()
        self.runtime.fault(action + "." + name + ".effect")
        done = self.control / f"{action}.{name}.done.json"
        if done.exists():
            old.need(old.load(done) == data, "step_receipt_drift")
        else:
            old.write_new(done, data)
        self.runtime.fault(action + "." + name + ".done")

    def active_sha(self):
        active = self.runtime.active
        return (
            old.digest(old.safe(active, directory=False, private=True).read_bytes())
            if active.exists()
            else None
        )

    def activate(self, action, mode, allowed):
        self.guard_live()
        wanted = self.payload["slots"][mode]["sha256"]
        preimage = self.control / (action + "-before-active.json")
        current = self.active_sha()
        if current == wanted:
            old.need(preimage.exists() or wanted in allowed, "unproven_active_state")
            if preimage.exists():
                old.need(
                    private_sha(preimage) in allowed,
                    "active_preimage_drift",
                )
            return
        if current is not None:
            old.need(
                current in allowed and not preimage.exists(),
                "unexpected_active_descriptor",
            )
            os.rename(self.runtime.active, preimage)
            old.sync_dir(self.runtime.active.parent)
            old.sync_dir(self.control)
            self.runtime.fault(action + ".activate.parked")
        else:
            old.need(
                preimage.exists() and private_sha(preimage) in allowed,
                "missing_valid_active_preimage",
            )
        old.write_new(self.runtime.active, self.slots[mode])
        old.need(self.active_sha() == wanted, "active_publication_drift")

    def gate(self):
        gate = self.payload["gate"]
        for name, digest in gate["evidence_files"].items():
            old.need(re.fullmatch(r"[a-z-]+\.json", name), "bad_evidence_path")
            old.need(
                old.digest(old.safe(self.control / name, directory=False).read_bytes())
                == digest,
                "gate_evidence_drift",
            )
        old.need(
            set(gate["evidence_files"])
            == {"backup.json", "restore.json", "drain.json", "asgi.json"},
            "missing_gate_evidence",
        )
        for name in gate["evidence_files"]:
            evidence = old.load(self.control / name)
            old.need(
                evidence["synthetic"] is True
                and evidence["release_gate_eligible"] is False,
                "not_synthetic_evidence",
            )
        old.need(
            old.digest(old.canonical(self.runtime.snapshot()))
            == gate["snapshot_sha256"],
            "database_changed_since_cut",
        )

    def snapshot(self):
        result = self.runtime.snapshot()
        old.need(
            result["bindings"] == self.payload["preserve_bindings"]
            and result["revision"] == "d2e4f6a8b0c2",
            "database_identity_drift",
        )
        return result

    def finish(self, action, snapshot, mode):
        self.guard_live()
        old.need(
            self.active_sha() == self.payload["slots"][mode]["sha256"], "active_drift"
        )
        self.runtime.verify_slot(self.slots[mode])
        old.preserve(snapshot, self.snapshot())
        old.need(self.snapshot() == snapshot, "accepted_write_after_activation_cut")
        old.need(self.runtime.closed(), "public_entry_opened")
        old.write_new(
            self.control / (action + ".done.json"),
            {
                "authorization_sha256": self.auth_sha,
                "scope_sha256": self.scope(),
                "active_sha256": self.active_sha(),
                "snapshot_sha256": old.digest(old.canonical(self.snapshot())),
                "at": old.stamp(),
                "public_open": False,
                "database_restored": False,
            },
        )
        self.runtime.fault(action + ".finished")

    def adopt(self):
        old.need(
            not (self.control / "adopt.intent.json").exists(),
            "adoption_already_consumed",
        )
        old.need(
            not (self.control / "rollback.intent.json").exists(),
            "rollback_already_started",
        )
        old.need(
            self.active_sha() == self.payload["slots"]["before"]["sha256"],
            "baseline_drift",
        )
        self.gate()
        snapshot = self.snapshot()
        old.need(
            old.digest(old.canonical(snapshot))
            == self.payload["gate"]["snapshot_sha256"],
            "database_changed_before_intent",
        )
        self.intent("adopt", snapshot)
        self.step("adopt", "stop", self.runtime.stop)
        old.need(self.runtime.stopped(), "services_not_stopped")
        old.need(self.snapshot() == snapshot, "accepted_write_after_cut")
        self.step(
            "adopt",
            "activate",
            lambda: self.activate(
                "adopt",
                "candidate",
                {
                    self.payload["slots"]["before"]["sha256"],
                },
            ),
        )
        self.step("adopt", "start", lambda: self.runtime.start(self.slots["candidate"]))
        self.step("adopt", "ready", lambda: self.runtime.ready(self.slots["candidate"]))
        self.finish("adopt", snapshot, "candidate")
        return {
            "status": "LOCAL_ENVIRONMENT_ADOPTED_CLOSED",
            "production_admitted": False,
        }

    def rollback(self, recovering):
        origin = old.load(self.control / "adopt.intent.json")
        self.admit_origin(origin)
        old.need(
            old.digest(old.canonical(origin["snapshot"]))
            == self.payload["gate"]["snapshot_sha256"],
            "adopt_snapshot_tampered",
        )
        old.need(
            not (self.control / "rollback.done.json").exists(),
            "rollback_already_consumed",
        )
        pending = self.control / "rollback.intent.json"
        old.need(
            recovering
            or ((self.control / "adopt.done.json").exists() and not pending.exists()),
            "incomplete_adoption_use_recover",
        )
        old.need(
            not recovering
            or pending.exists()
            or not (self.control / "adopt.done.json").exists(),
            "completed_adoption_use_explicit_rollback",
        )
        if pending.exists():
            intent = old.load(pending)
            self.admit_origin(intent)
            requested_snapshot = intent["snapshot"]
        else:
            requested_snapshot = self.snapshot()
            old.preserve(
                origin["snapshot"], requested_snapshot, allow_mutable_updates=True
            )
            self.intent("rollback", requested_snapshot)
        old.preserve(origin["snapshot"], requested_snapshot, allow_mutable_updates=True)
        self.step("rollback", "stop", self.runtime.stop)
        old.need(self.runtime.stopped(), "services_not_stopped")
        cut = self.control / "rollback-cut.json"
        if cut.exists():
            cut_data = old.load(cut)
            self.admit_origin(cut_data)
            snapshot = cut_data["snapshot"]
        else:
            snapshot = self.snapshot()
            old.preserve(requested_snapshot, snapshot, allow_mutable_updates=True)
            old.write_new(
                cut,
                {
                    "snapshot": snapshot,
                    "scope_sha256": self.scope(),
                    "authorization_sha256": self.auth_sha,
                },
            )
            self.runtime.fault("rollback.cut")
        old.preserve(requested_snapshot, snapshot, allow_mutable_updates=True)
        old.need(self.snapshot() == snapshot, "accepted_write_during_recovery")
        # An adoption may have parked active.json before publishing the new
        # descriptor. Establish the signed candidate descriptor first, while
        # stopped; neither environment tree is moved or overwritten.
        if (
            self.active_sha() is None
            and not (self.control / "rollback-before-active.json").exists()
        ):
            self.activate(
                "adopt", "candidate", {self.payload["slots"]["before"]["sha256"]}
            )
        self.step(
            "rollback",
            "activate",
            lambda: self.activate(
                "rollback",
                "fallback",
                {
                    self.payload["slots"]["before"]["sha256"],
                    self.payload["slots"]["candidate"]["sha256"],
                },
            ),
        )
        self.step(
            "rollback", "start", lambda: self.runtime.start(self.slots["fallback"])
        )
        self.step(
            "rollback", "ready", lambda: self.runtime.ready(self.slots["fallback"])
        )
        self.finish("rollback", snapshot, "fallback")
        return {
            "status": "LOCAL_COMPATIBLE_FALLBACK_CLOSED",
            "database_restored": False,
            "production_admitted": False,
        }

    def execute(self, action):
        with self.locked():
            self.validate(action)
            return (
                self.adopt()
                if action == "adopt"
                else self.rollback(action == "recover")
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("adopt", "rollback", "recover", "status"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--trust", type=Path, required=True)
    args = parser.parse_args()
    # The isolated adapter has no privileged production paths or systemd calls.
    from environment_release_fixture import Runtime

    try:
        runtime = Runtime(args.root)
        executor = Executor(args.control, args.authorization, args.trust, runtime)
        if args.action == "status":
            result = {
                "active_sha256": executor.active_sha(),
                "stopped": runtime.stopped(),
                "adopt_done": (args.control / "adopt.done.json").exists(),
                "rollback_done": (args.control / "rollback.done.json").exists(),
                "production_admitted": False,
            }
        else:
            result = executor.execute(args.action)
    except (
        old.Blocked,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ):
        print(json.dumps({"status": "BLOCKED", "production_admitted": False}))
        raise SystemExit(2) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
