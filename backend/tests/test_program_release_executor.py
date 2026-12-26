"""Persistent, non-production fixtures. No private production keys or real DBs."""

from __future__ import annotations

import configparser
import copy
import io
import os
import sqlite3
import subprocess
import sys
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

import pytest
from Crypto.PublicKey import ECC

from os_agent_system.modules.release.signing import sign_release_authorization_payload

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "infra/scripts"
sys.path.insert(0, str(SCRIPTS))
import school_final_program_prepare as prep  # noqa: E402
import school_final_program_release as m  # noqa: E402

# This repo has group-writable ancestors. Keep production path checks strict;
# test under an existing non-writable home tree instead of relaxing the guard.
FIXTURES = Path.home() / ".codex/tmp/kg-program-executor-20261023"


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else m.canonical(value))
    path.chmod(0o600)


class SimulatedCrash(BaseException):
    pass


class Runtime:
    """Only lifecycle/DB/network are simulated; file changes and crypto are real."""

    target: ClassVar[dict] = dict(m.SITE, fixture=True)

    def __init__(self, base):
        self.base = base
        self.paths = {k: base / "live" / k for k in m.KEYS}
        self.bin_root = base / "bin"
        self.expected_bindings = {
            "bindings": [
                {"id": "main", "path_type": "course_current"},
                {"id": "408", "path_type": "exam_408"},
            ],
            "pointer": "main-version",
        }
        self.data = {
            "revision": "d2e4f6a8b0c2",
            "bindings": copy.deepcopy(self.expected_bindings),
            "rows": {
                n: {"old": m.digest(n.encode())}
                for n in (
                    "learning_events",
                    "learning_sessions",
                    "stage_attempts",
                    "question_attempts",
                )
            },
        }
        self.clock = datetime.now(UTC)
        self.is_closed = True
        self.is_stopped = False
        self.calls = []
        self.crash_at = None
        self.fail_start = False
        self.append_on_stop = False
        self.expected_nginx_context = "fixture-context"

    def nginx_context(self):
        return "fixture-context"

    def guard(self, control):
        assert self.base.is_relative_to(FIXTURES)
        assert control.parent == self.base

    def now(self):
        return self.clock

    def closed(self):
        return self.is_closed

    def fault(self, point):
        if self.crash_at == point:
            raise SimulatedCrash(point)

    def stop(self):
        self.calls.append("stop")
        self.is_stopped = True
        if self.append_on_stop:
            self.data["rows"]["learning_events"]["late-accepted"] = m.digest(b"late")
            self.append_on_stop = False

    def stopped(self):
        return self.is_stopped

    def start(self):
        self.calls.append("start")
        if self.fail_start:
            raise m.Blocked("fixture_start_failure")
        self.is_stopped = False

    def nginx_test(self):
        self.calls.append("nginx-test")

    def nginx_reload(self):
        self.calls.append("reload")

    def ready(self, expected):
        assert not self.is_stopped
        assert m.inventory(self.paths["package"])["sha256"] == expected
        self.calls.append("ready")

    def snapshot(self):
        return copy.deepcopy(self.data)

    def check_prepared(self, stage, payload):
        for mode, enabled in (("candidate", True), ("fallback", False)):
            assert (stage / (mode + "-env")).read_bytes() == m.patch_env(
                self.paths["env"].read_bytes(), enabled
            )


class Fixture:
    def __init__(self):
        self.base = FIXTURES / uuid.uuid4().hex
        self.control = self.base / ("school-final-fixture-" + uuid.uuid4().hex)
        self.control.mkdir(parents=True, mode=0o700)
        self.runtime = Runtime(self.base)
        self.prepared = self.control / "prepared"
        self.prepared.mkdir(mode=0o700)
        for name in ("package", "metadata", "web"):
            put(self.runtime.paths[name] / "body", b"old-" + name.encode())
            put(self.prepared / ("candidate-" + name) / "body", b"compatible-" + name.encode())
            if name == "web":
                put(self.prepared / "fallback-web/body", b"disabled-compatible-web")
        put(self.runtime.paths["env"], b"OS_AGENT_ENVIRONMENT=production\nKEEP_SETTING=yes\n")
        put(self.runtime.paths["nginx"], b"old-nginx")
        for mode in ("candidate", "fallback"):
            put(
                self.prepared / (mode + "-env"),
                m.patch_env(self.runtime.paths["env"].read_bytes(), mode == "candidate"),
            )
            put(self.prepared / (mode + "-nginx"), b"compatible-nginx")
        self.private_key = ECC.generate(curve="Ed25519")  # in memory only
        self.trust = self.base / "fixture-public-trust.json"
        put(
            self.trust,
            {
                "schema_version": 1,
                "source": "os-agent-release-approval-trust",
                "algorithm": "ed25519",
                "key_id": "fixture-only",
                "approver_id": "fixture-owner",
                "public_key_pem": self.private_key.public_key().export_key(format="PEM"),
            },
        )
        self.approval = self.control / "fixture-authorization.json"
        now = self.runtime.clock
        self.payload = {
            "schema": m.SCHEMA,
            "release_id": self.control.name,
            "target": self.runtime.target,
            "authorization": {
                "release_contract": "formal_production_v1",
                "decision": "approved",
                "course_id": m.COURSE,
                "approved_by": "fixture-owner",
                "approved_at": (now - timedelta(minutes=10)).isoformat(),
                "expires_at": (now + timedelta(minutes=45)).isoformat(),
                "actions": ["adopt", "rollback", "recover"],
            },
            "maintenance_window": {
                "start": (now - timedelta(minutes=5)).isoformat(),
                "end": (now + timedelta(minutes=45)).isoformat(),
            },
            "executor_sha256": m.digest(Path(m.__file__).read_bytes()),
            "preparer_sha256": m.digest(Path(prep.__file__).read_bytes()),
            "nginx_context_sha256": "fixture-context",
            "systemd_units_sha256": {unit: "fixture-units" for unit in m.SERVICES},
            "packet_sha256": m.PACKET,
            "bank_sha256": m.BANK,
            "preserve_bindings": self.runtime.expected_bindings,
            "before": {n: m.inventory(p)["sha256"] for n, p in self.runtime.paths.items()},
            "candidate": {
                n: m.inventory(self.prepared / ("candidate-" + n))["sha256"] for n in m.KEYS
            },
            "fallback": {
                n: m.inventory(
                    self.prepared
                    / (("candidate-" if n in ("package", "metadata") else "fallback-") + n)
                )["sha256"]
                for n in m.KEYS
            },
            "prepared_sha256": m.inventory(self.prepared)["sha256"],
        }
        drained, backed = (
            (now - timedelta(minutes=4)).isoformat(),
            (now - timedelta(minutes=3)).isoformat(),
        )
        backup = {
            "status": "verified",
            "backup_id": (now - timedelta(minutes=3)).strftime("%Y%m%dT%H%M%SZ-deadbeef"),
            "created_at": backed,
            "database": "os_agent",
            "cluster": "os-agent-production-lhins-fkzfrlxk",
            **{
                k: {
                    "verified": True,
                    "server_side_encryption": "AES256",
                    "bucket": "os-agent-backup-1407321759",
                    "key": "os-agent/postgresql/"
                    + (now - timedelta(minutes=3)).strftime("%Y/%m/%d/%Y%m%dT%H%M%SZ-deadbeef/")
                    + ("database.pgcustom" if k == "dump" else "manifest.json"),
                    "size_bytes": 12,
                    "sha256": m.digest(k.encode()),
                }
                for k in ("dump", "manifest")
            },
        }
        restore = {
            "backup_id": backup["backup_id"],
            "database": "os_agent_restore_fixture",
            "exit_code": 0,
            "revision": "d2e4f6a8b0c2",
            "application_ready": True,
            "sha256_verified": True,
            "dump_sha256": backup["dump"]["sha256"],
            "verified_at": (now - timedelta(minutes=2)).isoformat(),
        }
        gates = {
            "release_id": self.control.name,
            "target": self.runtime.target,
            "drained_at": drained,
            "backup": backup,
            "restore": restore,
            "database_cut_sha256": m.digest(m.canonical(self.runtime.data)),
        }
        for name, value in (
            ("backup-receipt.json", backup),
            ("restore-receipt.json", restore),
            ("drain-receipt.json", {"drained_at": drained}),
        ):
            put(self.control / name, value)
        gates["evidence_files"] = {
            name: m.inventory(self.control / name)["sha256"]
            for name in ("backup-receipt.json", "restore-receipt.json", "drain-receipt.json")
        }
        put(self.control / "maintenance-evidence.json", gates)
        self.payload["maintenance_evidence_sha256"] = m.digest(m.canonical(gates))
        self.refresh_preparation()
        self.sign()

    def refresh_preparation(self):
        original = copy.deepcopy(self.payload)
        original["schema"] = "school-final-program-preparation-v1"
        original["authorization"]["actions"] = ["prepare"]
        original["authorization"].pop("signature", None)
        sign_release_authorization_payload(
            original, private_key=self.private_key, key_id="fixture-only"
        )
        authority = m.digest(m.canonical(original))
        put(self.control / ("authorization-" + authority + ".json"), original)
        receipt = {
            "at": self.runtime.clock.isoformat(),
            "authorization_sha256": authority,
            **{k: self.payload[k] for k in ("before", "candidate", "fallback", "prepared_sha256")},
        }
        put(self.control / "prepare.done.json", receipt)
        self.payload["prepare_receipt_sha256"] = m.inventory(self.control / "prepare.done.json")[
            "sha256"
        ]

    def sign(self):
        self.payload["authorization"].pop("signature", None)
        sign_release_authorization_payload(
            self.payload, private_key=self.private_key, key_id="fixture-only"
        )
        put(self.approval, self.payload)

    def executor(self):
        return m.Executor(self.control, self.approval, self.trust, self.runtime)


@pytest.fixture
def f():
    return Fixture()


def test_real_crypto_adopt_rollback_and_new_answers(f):
    before = f.runtime.snapshot()
    assert f.executor().execute("adopt")["public_open"] is False
    f.runtime.data["rows"]["learning_events"]["new-answer"] = m.digest(
        b"synthetic answer accepted after adoption"
    )
    f.runtime.data["rows"]["question_attempts"]["new-attempt"] = m.digest(b"new attempt")
    accepted = f.runtime.snapshot()
    assert f.executor().execute("rollback")["database_restored"] is False
    assert f.runtime.snapshot() == accepted
    m.preserve(before, accepted)
    f.executor().assert_live("fallback")
    assert f.runtime.is_closed and not f.runtime.is_stopped
    assert b"BANK_ENABLED=false" in f.runtime.paths["env"].read_bytes()
    assert (
        m.COURSE.encode() in f.runtime.paths["env"].read_bytes()
        and m.BANK.encode() in f.runtime.paths["env"].read_bytes()
    )
    with pytest.raises(m.Blocked, match="already_consumed"):
        f.executor().execute("rollback")


@pytest.mark.parametrize(
    "change",
    [
        "packet",
        "signature",
        "key",
        "approver",
        "expired",
        "future",
        "window",
        "cutoff",
        "action",
        "target",
        "executor",
        "unsigned",
        "bank",
        "bindings",
    ],
)
def test_bad_approval_has_no_side_effect(f, change):
    if change == "packet":
        f.payload["packet_sha256"] = "0" * 64
    elif change == "expired":
        f.payload["authorization"]["expires_at"] = (
            f.runtime.clock - timedelta(seconds=1)
        ).isoformat()
    elif change == "future":
        f.payload["authorization"]["approved_at"] = (
            f.runtime.clock + timedelta(seconds=1)
        ).isoformat()
    elif change == "window":
        f.payload["maintenance_window"]["end"] = (f.runtime.clock + timedelta(hours=2)).isoformat()
    elif change == "cutoff":
        f.payload["maintenance_window"]["start"] = (
            f.runtime.clock - timedelta(minutes=36)
        ).isoformat()
        f.payload["authorization"]["approved_at"] = (
            f.runtime.clock - timedelta(minutes=40)
        ).isoformat()
    elif change == "action":
        f.payload["authorization"]["actions"] = ["publish_course_current"]
    elif change == "target":
        f.payload["target"] = dict(f.runtime.target, course_id="wrong")
    elif change == "executor":
        f.payload["executor_sha256"] = "0" * 64
    elif change == "bank":
        f.payload["bank_sha256"] = "0" * 64
    elif change == "bindings":
        f.payload["preserve_bindings"] = {}
    f.sign()
    if change == "signature":
        f.payload["packet_sha256"] = "0" * 64
    elif change == "key":
        f.payload["authorization"]["signature"]["key_id"] = "wrong"
    elif change == "approver":
        f.payload["authorization"]["approved_by"] = "wrong"
    elif change == "unsigned":
        f.payload["authorization"]["signature"] = None
    put(f.approval, f.payload)
    with pytest.raises((m.Blocked, ValueError)):
        f.executor().execute("adopt")
    assert not f.runtime.calls
    assert not (f.control / "adopt.intent.json").exists()


@pytest.mark.parametrize("key", m.KEYS)
def test_source_and_prepared_drift_block_before_intent(f, key):
    path = f.runtime.paths[key]
    put(path / "changed" if path.is_dir() else path, b"drift")
    with pytest.raises(m.Blocked, match="live_baseline_drift"):
        f.executor().execute("adopt")
    assert not f.runtime.calls


def test_replay_concurrent_lock_and_success_not_recovered(f):
    with f.executor().locked(), pytest.raises(m.Blocked, match="executor_busy"):
        f.executor().execute("adopt")
    f.executor().execute("adopt")
    with pytest.raises(m.Blocked, match="already_consumed"):
        f.executor().execute("adopt")
    with pytest.raises(m.Blocked, match="explicit_rollback"):
        f.executor().execute("recover")


@pytest.mark.parametrize(
    "point",
    ["adopt.stop.after"]
    + [f"adopt.{name}.{when}" for name in m.KEYS for when in ("parked", "after")]
    + ["adopt.nginx-test.after", "adopt.reload.after", "adopt.start.after"],
)
def test_each_adoption_cut_recovers_with_compatible_program(f, point):
    snapshot = f.runtime.snapshot()
    f.runtime.crash_at = point
    with pytest.raises(SimulatedCrash):
        f.executor().execute("adopt")
    with pytest.raises(m.Blocked, match="already_consumed"):
        f.executor().execute("adopt")
    f.runtime.crash_at = None
    assert f.executor().execute("recover")["database_restored"] is False
    assert f.runtime.snapshot() == snapshot
    f.executor().assert_live("fallback")


@pytest.mark.parametrize(
    "point",
    [f"rollback.{name}.{when}" for name in ("env", "web") for when in ("parked", "after")]
    + ["rollback.nginx-test.after", "rollback.reload.after", "rollback.start.after"],
)
def test_each_rollback_cut_resumes_without_losing_new_answers(f, point):
    f.executor().execute("adopt")
    f.runtime.data["rows"]["learning_events"]["accepted-new"] = "new-hash"
    snapshot = f.runtime.snapshot()
    f.runtime.crash_at = point
    with pytest.raises(SimulatedCrash):
        f.executor().execute("rollback")
    f.runtime.crash_at = None
    f.executor().execute("recover")
    assert f.runtime.snapshot() == snapshot
    f.executor().assert_live("fallback")


def test_service_failure_expiry_and_maintenance_hold(f):
    f.runtime.fail_start = True
    with pytest.raises(m.Blocked, match="fixture_start_failure"):
        f.executor().execute("adopt")
    f.runtime.fail_start = False
    f.runtime.clock += timedelta(hours=1)
    with pytest.raises(m.Blocked, match="expired"):
        f.executor().execute("recover")
    assert f.runtime.is_closed
    f.runtime.clock -= timedelta(hours=1)
    f.executor().execute("recover")


def test_late_accepted_write_stops_adoption_but_is_retained_on_recovery(f):
    f.runtime.append_on_stop = True
    with pytest.raises(m.Blocked, match="accepted_write_after_backup_cut"):
        f.executor().execute("adopt")
    assert "late-accepted" in f.runtime.data["rows"]["learning_events"]
    f.executor().execute("recover")
    assert "late-accepted" in f.runtime.data["rows"]["learning_events"]


def test_lost_history_blocks_recovery_and_never_opens(f):
    f.executor().execute("adopt")
    f.runtime.data["rows"]["learning_events"] = {}
    with pytest.raises(m.Blocked, match="history_record_lost"):
        f.executor().execute("rollback")
    assert f.runtime.is_closed


@pytest.mark.parametrize("fault", ["public", "gate", "symlink", "unsafe_mode", "prepared"])
def test_other_fail_closed_guards(f, fault):
    if fault == "public":
        f.runtime.is_closed = False
    elif fault == "gate":
        put(f.control / "restore-receipt.json", {"forged": True})
    elif fault == "symlink":
        original = f.prepared / "candidate-package/body"
        original.rename(f.prepared / "candidate-package/real")
        original.symlink_to(f.prepared / "candidate-package/real")
    elif fault == "unsafe_mode":
        f.control.chmod(0o777)
    elif fault == "prepared":
        put(f.prepared / "candidate-env", b"tampered")
    with pytest.raises((m.Blocked, ValueError)):
        f.executor().execute("adopt")
    assert not f.runtime.calls


def test_preparer_preserves_explicit_artifact_modes_under_private_umask():
    f = Fixture()
    stage = f.base / "permission-stage"
    stage.mkdir(mode=0o700)
    source = stage / "candidate-package/deep/code.py"
    private_env = stage / "candidate-env"
    old_umask = os.umask(0o077)
    try:
        prep.new_file(source, b"# synthetic source\n")
        prep.new_file(private_env, b"FIXTURE_ONLY=yes\n", 0o600)
    finally:
        os.umask(old_umask)
    assert stage.stat().st_mode & 0o777 == 0o700
    assert source.parent.parent.stat().st_mode & 0o777 == 0o755
    assert source.parent.stat().st_mode & 0o777 == 0o755
    assert source.stat().st_mode & 0o777 == 0o644
    assert private_env.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("existing_patch", [False, True])
def test_real_r3_slot_builder_and_metadata_record(existing_patch):
    f = Fixture()
    # A separate control; leave all earlier artifacts intact for inspection.
    control = f.base / ("school-final-builder-" + uuid.uuid4().hex)
    control.mkdir(mode=0o700)
    runtime = f.runtime
    packet = (
        ROOT
        / "outputs/20261023-school-final-type-audit/release-r3/school-final-offline-release.zip"
    )
    with (
        zipfile.ZipFile(packet) as archive,
        zipfile.ZipFile(
            io.BytesIO(archive.read("backend/os_agent_system-0.1.0-py3-none-any.whl"))
        ) as wheel,
    ):
        for name in ("METADATA", "entry_points.txt"):
            put(
                runtime.paths["metadata"] / name,
                wheel.read("os_agent_system-0.1.0.dist-info/" + name),
            )
        config = configparser.ConfigParser()
        config.read_string((runtime.paths["metadata"] / "entry_points.txt").read_text())
        for name in config["console_scripts"]:
            put(runtime.bin_root / name, b"#!/fixture/python\n# existing entry script\n")
    put(runtime.paths["web"] / "assets/old-cache.js", b"retained old cache")
    site = (
        b"# fixture only\nserver {\nlisten 443 ssl;\nserver_name os.uplinkwolf.cn;\n"
        b"location / { try_files $uri /index.html; }\n}\n"
    )
    if existing_patch:
        with zipfile.ZipFile(packet) as archive:
            patch = archive.read("nginx/course-diagrams.location.conf")
        offset = site.rfind(b"}")
        site = site[:offset] + patch + site[offset:]
    put(runtime.paths["nginx"], site)
    runtime.check_prepared = lambda stage, payload: m.LinuxRuntime.check_prepared(
        runtime, stage, payload
    )
    result = prep.prepare_slots(control, packet, runtime, {"nginx_insert_offset": site.rfind(b"}")})
    if existing_patch:
        assert (control / "prepared/candidate-nginx").read_bytes() == site
    assert result["candidate"]["package"] == m.PACKAGE
    assert result["candidate"]["metadata"] == result["fallback"]["metadata"]
    for mode in ("candidate", "fallback"):
        assert (
            control / "prepared" / (mode + "-web") / "assets/old-cache.js"
        ).read_bytes() == b"retained old cache"
    assert (
        "../../../bin/os-agent-release-prepare"
        in (control / "prepared/candidate-metadata/RECORD").read_text()
    )


@pytest.mark.parametrize("case", ["http", "other_domain", "nested", "offset"])
def test_nginx_wrong_insertion_rejected(case):
    site = b"server {\nlisten 443 ssl;\nserver_name os.uplinkwolf.cn;\nlocation / {\n}\n}\n"
    offset = site.rfind(b"}")
    if case == "http":
        site = site.replace(b"443", b"80")
    elif case == "other_domain":
        site = site.replace(b"os.uplinkwolf.cn", b"other.example")
    elif case == "nested":
        offset = site.find(b"}")
    else:
        offset = -1
    with pytest.raises(m.Blocked):
        prep.nginx_insertion(site, b"location /diagram { }\n", offset)


def test_production_runtime_cannot_run_on_fixture_host(f):
    with pytest.raises(m.Blocked, match="not_production_host"):
        m.LinuxRuntime(f.runtime.expected_bindings).guard(f.control)


@pytest.mark.parametrize(
    "point,action",
    [
        ("adopt.package.parked", "adopt"),
        ("adopt.web.after", "adopt"),
        ("rollback.web.parked", "rollback"),
    ],
)
def test_actual_process_exit_and_file_database_preservation(f, point, action):
    """os._exit skips all Python finally blocks; the next process uses disk state."""
    database = f.base / "synthetic-answers.sqlite3"
    with sqlite3.connect(database) as db:
        for table, rows in f.runtime.data["rows"].items():
            db.execute(f"CREATE TABLE {table} (id TEXT PRIMARY KEY, row_hash TEXT NOT NULL)")
            db.executemany(f"INSERT INTO {table} VALUES (?,?)", rows.items())

    def snapshot():
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            return {
                "revision": "d2e4f6a8b0c2",
                "bindings": copy.deepcopy(f.runtime.expected_bindings),
                "rows": {
                    n: dict(db.execute(f"SELECT id,row_hash FROM {n}"))
                    for n in f.runtime.data["rows"]
                },
            }

    f.runtime.snapshot = snapshot
    if action == "rollback":
        f.executor().execute("adopt")
        with sqlite3.connect(database) as db:
            db.execute(
                "INSERT INTO learning_events VALUES (?,?)", ("post-adoption-answer", "new-hash")
            )
    before = snapshot()
    child = os.fork()
    if child == 0:

        def crash_here(at):
            if at == point:
                os._exit(71)

        f.runtime.fault = crash_here
        try:
            f.executor().execute(action)
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, status = os.waitpid(child, 0)
    assert os.waitstatus_to_exitcode(status) == 71
    f.executor().execute("recover")
    assert snapshot() == before
    f.executor().assert_live("fallback")
    assert f.runtime.is_closed


def test_target_lock_is_shared_by_different_release_directories(f):
    other = f.base / ("school-final-fixture-" + uuid.uuid4().hex)
    other.mkdir(mode=0o700)
    other_executor = m.Executor(other, f.approval, f.trust, f.runtime)
    with f.executor().locked(), pytest.raises(m.Blocked, match="executor_busy"):
        other_executor.execute("adopt")


def test_bytecode_is_excluded_from_package_identity_but_not_assets(f):
    before = m.inventory(f.runtime.paths["package"])
    put(f.runtime.paths["package"] / "__pycache__/example.pyc", b"normal generated bytecode")
    assert m.inventory(f.runtime.paths["package"]) == before
    web_before = m.inventory(f.runtime.paths["web"])
    put(f.runtime.paths["web"] / "__pycache__/unexpected", b"unexpected web file")
    assert m.inventory(f.runtime.paths["web"]) != web_before


def test_recovery_restarts_after_durable_start_receipt(f):
    f.executor().execute("adopt")
    f.runtime.data["rows"]["learning_events"]["new-answer"] = "new-hash"
    f.runtime.crash_at = "rollback.start.durable"
    with pytest.raises(SimulatedCrash):
        f.executor().execute("rollback")
    assert (f.control / "rollback.start.done.json").exists()
    f.runtime.crash_at = None
    f.executor().execute("recover")
    assert not f.runtime.is_stopped
    assert f.runtime.data["rows"]["learning_events"]["new-answer"] == "new-hash"


def test_recovery_after_readiness_failure_with_start_already_recorded(f):
    f.executor().execute("adopt")
    ready = f.runtime.ready

    def fail_ready(_expected):
        raise m.Blocked("first-readiness-failed")

    f.runtime.ready = fail_ready
    with pytest.raises(m.Blocked, match="first-readiness-failed"):
        f.executor().execute("rollback")
    assert (f.control / "rollback.start.done.json").exists()
    f.runtime.ready = ready
    f.executor().execute("recover")
    assert not f.runtime.is_stopped


@pytest.mark.parametrize(
    "marker,after_link",
    [
        ("adopt.intent.json", False),
        ("adopt.intent.json", True),
        ("rollback.start.done.json", False),
    ],
)
def test_process_exit_during_atomic_receipt_publication(f, marker, after_link):
    if marker.startswith("rollback"):
        f.executor().execute("adopt")
        action = "rollback"
    else:
        action = "adopt"
    child = os.fork()
    if child == 0:
        link = m.os.link

        def interrupted_link(source, destination, **kwargs):
            if Path(destination).name == marker:
                if after_link:
                    link(source, destination, **kwargs)
                os._exit(74)
            return link(source, destination, **kwargs)

        m.os.link = interrupted_link
        try:
            f.executor().execute(action)
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, status = os.waitpid(child, 0)
    assert os.waitstatus_to_exitcode(status) == 74
    if after_link:
        assert isinstance(m.load(f.control / marker), dict)
    elif marker == "adopt.intent.json":
        assert not (f.control / marker).exists()
    if marker == "adopt.intent.json" and not after_link:
        f.executor().execute("adopt")  # No action began before intent publication.
    else:
        f.executor().execute("recover")
    assert f.runtime.is_closed


def test_fresh_exec_recovers_when_application_package_unavailable(f):
    f.runtime.crash_at = "adopt.package.parked"
    with pytest.raises(SimulatedCrash):
        f.executor().execute("adopt")
    assert not f.runtime.paths["package"].exists()
    context = f.control / "fresh-worker-context.json"
    put(
        context,
        {
            "target": f.runtime.target,
            "snapshot": f.runtime.snapshot(),
            "clock": f.runtime.clock.isoformat(),
            "paths": {n: str(p) for n, p in f.runtime.paths.items()},
        },
    )
    worker = ROOT / "outputs/20261023-school-final-program-executor/fresh_recovery_worker.py"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(worker),
            str(SCRIPTS),
            str(f.control),
            str(f.approval),
            str(f.trust),
            str(context),
        ],
        capture_output=True,
        text=True,
        timeout=20,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        check=True,
    )
    assert '"application_package_imported": false' in result.stdout
    f.executor().assert_live("fallback")


def test_actual_bindings_checked_even_if_runtime_expected_came_from_payload(f):
    f.payload["preserve_bindings"] = {"bindings": [], "pointer": "wrong"}
    f.runtime.expected_bindings = f.payload["preserve_bindings"]
    f.refresh_preparation()
    f.sign()
    with pytest.raises(m.Blocked, match="signed_bindings_do_not_match_database"):
        f.executor().execute("adopt")
    assert not f.runtime.calls and not (f.control / "adopt.intent.json").exists()


def test_rollback_keeps_advanced_sessions_attempts_and_new_event(f):
    f.executor().execute("adopt")
    f.runtime.data["rows"]["learning_events"]["new-accepted-event"] = "accepted-event-hash"
    for table in ("learning_sessions", "stage_attempts", "question_attempts"):
        f.runtime.data["rows"][table]["old"] = "advanced-accepted-state"
    current = f.runtime.snapshot()
    f.executor().execute("rollback")
    assert f.runtime.snapshot() == current


@pytest.mark.parametrize(
    "raw",
    [
        b"KEEP=yes\n",
        b"OS_AGENT_ENVIRONMENT=development\n",
        b"OS_AGENT_ENVIRONMENT=production\nOS_AGENT_ENVIRONMENT=production\n",
    ],
)
def test_nonproduction_or_ambiguous_environment_is_rejected(raw):
    with pytest.raises(m.Blocked, match="production_environment_required"):
        m.patch_env(raw, True)


@pytest.mark.parametrize("completed", [False, True])
def test_fresh_recovery_only_approval_after_old_window_expired(f, completed):
    original_authority = f.executor().auth_sha
    if completed:
        f.executor().execute("adopt")
        f.runtime.data["rows"]["learning_events"]["after-old-window"] = "accepted-new"
    else:
        f.runtime.crash_at = "adopt.package.parked"
        with pytest.raises(SimulatedCrash):
            f.executor().execute("adopt")
        f.runtime.crash_at = None
    f.runtime.clock += timedelta(hours=2)
    with pytest.raises(m.Blocked, match="expired"):
        f.executor().execute("rollback" if completed else "recover")
    f.payload["parent_authorization_sha256"] = original_authority
    f.payload["authorization"].update(
        actions=["rollback", "recover"],
        approved_at=f.runtime.clock.isoformat(),
        expires_at=(f.runtime.clock + timedelta(minutes=30)).isoformat(),
    )
    f.payload["maintenance_window"] = {
        "start": f.runtime.clock.isoformat(),
        "end": (f.runtime.clock + timedelta(minutes=30)).isoformat(),
    }
    f.sign()
    snapshot = f.runtime.snapshot()
    f.executor().execute("rollback" if completed else "recover")
    assert f.runtime.snapshot() == snapshot
    f.executor().assert_live("fallback")
    with pytest.raises(m.Blocked, match="action_not_approved"):
        f.executor().execute("adopt")


def test_nginx_context_hash_ignores_only_the_scoped_vhost(f):
    runtime = m.LinuxRuntime({})
    site = str(runtime.paths["nginx"])
    raw = "# configuration file /etc/nginx/nginx.conf:\ninclude conf.d/*.conf;\n"
    raw += "# configuration file " + site + ":\nserver { scoped; }\n"
    raw += "# configuration file /etc/nginx/conf.d/other.conf:\nserver { other; }\n"
    runtime.run = lambda _cmd: raw
    original = runtime.nginx_context()
    runtime.run = lambda _cmd: raw.replace("scoped", "scoped-new")
    assert runtime.nginx_context() == original
    runtime.run = lambda _cmd: raw.replace("other;", "other-new;")
    assert runtime.nginx_context() != original


@pytest.mark.parametrize(
    "fault", ["verified_string", "wrong_dump", "production_restore", "before_drain", "wrong_bucket"]
)
def test_signed_but_invalid_backup_evidence_is_rejected(f, fault):
    gates = m.load(f.control / "maintenance-evidence.json")
    if fault == "verified_string":
        gates["backup"]["dump"]["verified"] = "true"
    elif fault == "wrong_dump":
        gates["restore"]["dump_sha256"] = "0" * 64
    elif fault == "production_restore":
        gates["restore"]["database"] = "os_agent"
    elif fault == "before_drain":
        gates["drained_at"] = f.runtime.clock.isoformat()
    else:
        gates["backup"]["manifest"]["bucket"] = "unapproved-other-bucket"
    for name, value in (
        ("backup-receipt.json", gates["backup"]),
        ("restore-receipt.json", gates["restore"]),
        ("drain-receipt.json", {"drained_at": gates["drained_at"]}),
    ):
        put(f.control / name, value)
        gates["evidence_files"][name] = m.inventory(f.control / name)["sha256"]
    put(f.control / "maintenance-evidence.json", gates)
    f.payload["maintenance_evidence_sha256"] = m.digest(m.canonical(gates))
    f.sign()
    with pytest.raises(m.Blocked):
        f.executor().execute("adopt")
    assert not f.runtime.calls and not (f.control / "adopt.intent.json").exists()


def test_reauthorization_cannot_expand_mutation_scope(f):
    original = f.executor().auth_sha
    f.runtime.crash_at = "adopt.package.parked"
    with pytest.raises(SimulatedCrash):
        f.executor().execute("adopt")
    f.runtime.crash_at = None
    f.payload["parent_authorization_sha256"] = original
    f.payload["authorization"]["actions"] = ["recover"]
    f.payload["fallback"]["env"] = "0" * 64
    f.sign()
    with pytest.raises(m.Blocked, match="recovery_reauthorization_drift"):
        f.executor().execute("recover")
    assert f.runtime.is_closed


def test_already_compatible_program_and_nginx_are_signed_noops(f):
    put(f.runtime.paths["package"] / "body", b"compatible-package")
    put(f.runtime.paths["nginx"], b"compatible-nginx")
    for name in ("package", "nginx"):
        f.payload["before"][name] = m.inventory(f.runtime.paths[name])["sha256"]
    f.refresh_preparation()
    f.sign()
    f.executor().execute("adopt")
    assert not (f.control / "adopt-before-package").exists()
    f.executor().execute("rollback")
    f.executor().assert_live("fallback")


def test_nginx_reenable_retains_existing_exact_patch():
    patch = b"location /diagram { }\n"
    site = b"server {\nlisten 443 ssl;\nserver_name os.uplinkwolf.cn;\n" + patch + b"}\n"
    assert prep.nginx_insertion(site, patch, site.rfind(b"}")) == site


@pytest.mark.parametrize(
    "raw",
    [
        b"OS_AGENT_ENVIRONMENT=production\nos_agent_environment=development\n",
        b'OS_AGENT_ENVIRONMENT="production#other"\n',
        b"OS_AGENT_ENVIRONMENT=\"production'\n",
    ],
)
def test_ambiguous_case_or_quoted_environment_rejected(raw):
    with pytest.raises(m.Blocked, match="production_environment_required"):
        m.patch_env(raw, True)
