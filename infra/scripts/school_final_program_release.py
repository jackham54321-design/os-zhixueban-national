"""Signed, single-use program adoption. Never publishes content or writes the DB.

Production CLI deliberately cannot open the public site, sign approvals, fetch
backups, install dependencies, or restore databases. Prepared program slots and
maintenance evidence must exist before adoption. No old program is a fallback.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

SCHEMA = "school-final-program-release-v1"
COURSE = "8983cfa6-07d5-438c-8eba-b3f2b91a4398"
BANK = "adbff61129d4df7f9692a3eaeae7680eefc1c6ec80ca2df21b7d883fdf7481d9"
PACKET = "34fa0f902a79882d4dfa1a3cb0c14460d46f6735e3d837be65bee81a04a4467b"
PACKAGE = "05a0641de5d7f9d15200aba064f1cb08e902a3d3850a8373582b54846081a02e"
DIAGRAM_PATCH = "2138cb4636752a43cdab805fcd04790bd5a835ce46fe3f777e673c6fbbc80e4e"
SITE = {"hostname": "VM-0-7-opencloudos", "origin": "https://os.uplinkwolf.cn", "course_id": COURSE}
KEYS = ("package", "metadata", "env", "web", "nginx")
SERVICES = ("os-agent-api.service", "os-agent-identity.service")
ENV_VALUES = {
    "OS_AGENT_SCHOOL_FINAL_BANK_ENABLED": "true",
    "OS_AGENT_SCHOOL_FINAL_COURSE_ID": COURSE,
    "OS_AGENT_SCHOOL_FINAL_BANK_SHA256": BANK,
    "OS_AGENT_SCHOOL_FINAL_LOCAL_BANK_ENABLED": "false",
}


class Blocked(RuntimeError):
    pass


def need(condition, code):
    if not condition:
        raise Blocked(code)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def stamp():
    return datetime.now(UTC).isoformat()


def date(value):
    parsed = datetime.fromisoformat(value)
    need(parsed.utcoffset() is not None, "naive_time")
    return parsed


def safe(path, *, directory=None, private=False):
    path = Path(path)
    need(path.is_absolute(), "relative_path")
    for part in (path, *path.parents):
        need(not part.is_symlink(), "symlink_path")
        info = part.stat()
        need(info.st_uid in {0, os.getuid()}, "foreign_owner")
        # /tmp can be a shared ancestor; writable parents are never allowed below it.
        need(
            not info.st_mode & 0o022 or str(part) in ("/", "/tmp", "/private/tmp"), "writable_path"
        )
    info = path.stat()
    if directory is not None:
        need(
            stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode),
            "wrong_file_type",
        )
    if private:
        need(not info.st_mode & 0o077, "not_private")
    return path


def inventory(path):
    path = safe(path)
    if path.is_file():
        return {"sha256": digest(path.read_bytes()), "files": 1, "bytes": path.stat().st_size}
    files = {}
    for item in sorted(path.rglob("*")):
        if (path.name == "os_agent_system" or path.name.endswith("package")) and (
            "__pycache__" in item.parts or item.suffix == ".pyc"
        ):
            continue
        safe(item)
        need(item.is_dir() or item.is_file(), "special_file")
        if item.is_file():
            files[item.relative_to(path).as_posix()] = {
                "sha256": digest(item.read_bytes()),
                "bytes": item.stat().st_size,
            }
    return tree_identity(files)


def tree_identity(files):
    return {
        "sha256": digest(
            "".join(
                f"{n}\0{v['sha256']}\0{v['bytes']}\n" for n, v in sorted(files.items())
            ).encode()
        ),
        "files": len(files),
        "bytes": sum(v["bytes"] for v in files.values()),
    }


def verify_release_authorization_signature(payload, *, trust_path):
    """Same Ed25519/canonical contract, independent of the swapped application.

    Only PyCryptodome from the unchanged venv is needed for fresh-process
    recovery, including the window where os_agent_system itself is absent.
    """
    path = safe(trust_path, directory=False)
    need(0 < path.stat().st_size <= 256 * 1024, "invalid_public_trust_size")
    trust = json.loads(path.read_bytes())
    need(
        trust.get("schema_version") == 1
        and trust.get("source") == "os-agent-release-approval-trust"
        and trust.get("algorithm") == "ed25519",
        "invalid_public_trust_schema",
    )
    key = ECC.import_key(trust["public_key_pem"])
    need(not key.has_private() and key.curve == "Ed25519", "not_public_ed25519_trust")
    auth = payload.get("authorization")
    need(isinstance(auth, dict), "missing_authorization")
    signature = auth.get("signature")
    need(
        isinstance(signature, dict)
        and auth.get("approved_by") == trust.get("approver_id")
        and signature.get("key_id") == trust.get("key_id")
        and signature.get("algorithm") == "ed25519",
        "signature_identity_mismatch",
    )
    value = base64.b64decode(signature["value_base64"], validate=True)
    need(len(value) == 64, "signature_length")
    unsigned = json.loads(json.dumps(payload))
    unsigned["authorization"].pop("signature", None)
    eddsa.new(key, "rfc8032").verify(canonical(unsigned), value)
    return trust


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(path, value):
    raw = canonical(value) + b"\n"
    temporary = path.parent / ("." + path.name + ".writing-" + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    # Publish only a complete inode, with no replacement. Retain the private
    # temporary hard link; no cleanup/deletion is part of this controller.
    os.link(temporary, path, follow_symlinks=False)
    sync_dir(path.parent)


def load(path):
    return json.loads(safe(path, directory=False, private=True).read_bytes())


def patch_env(raw, enabled):
    """Only four known keys change; unrelated bytes/credentials never get logged."""
    text = raw.decode("utf-8")
    environment = re.findall(
        r"(?m)^[ \t]*(?:export[ \t]+)?(?i:OS_AGENT_ENVIRONMENT)[ \t]*=([^\n]*)$", text
    )
    need(
        len(environment) == 1
        and re.fullmatch(
            r"(?:production|'production'|\"production\")(?:[ \t]+#.*)?", environment[0].strip()
        ),
        "production_environment_required",
    )
    seen = set()
    kept = []
    for line in text.splitlines(keepends=True):
        match = re.match(r"[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=", line)
        key = match.group(1).upper() if match else None
        if key in ENV_VALUES:
            need(key not in seen, "duplicate_final_setting")
            seen.add(key)
        else:
            kept.append(line)
    prefix = "".join(kept)
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    values = dict(ENV_VALUES, OS_AGENT_SCHOOL_FINAL_BANK_ENABLED="true" if enabled else "false")
    return (prefix + "".join(f"{k}={v}\n" for k, v in values.items())).encode()


def preserve(before, after, *, allow_mutable_updates=False):
    need(before["bindings"] == after["bindings"], "binding_drift")
    need(before["revision"] == after["revision"] == "d2e4f6a8b0c2", "schema_drift")
    for table, rows in before["rows"].items():
        need(table in after["rows"], "history_table_missing")
        if allow_mutable_updates and table != "learning_events":
            # Sessions/attempts may legitimately advance after adoption. Retain
            # their IDs here; the rollback cutover snapshot is checked exactly
            # after recovery, so their current accepted state is never reverted.
            need(set(rows) <= set(after["rows"][table]), "history_record_missing")
            continue
        need(
            all(after["rows"][table].get(k) == v for k, v in rows.items()),
            "history_record_lost_or_changed",
        )


class Executor:
    def __init__(self, control, approval, trust, runtime):
        self.control = safe(Path(control), directory=True, private=True)
        self.approval = safe(Path(approval), directory=False, private=True)
        self.trust = Path(trust)
        self.runtime = runtime
        self.payload = load(self.approval)
        self.auth_sha = digest(canonical(self.payload))
        self.stage = self.control / "prepared"

    def scope_sha(self, payload=None):
        payload = self.payload if payload is None else payload
        return digest(
            canonical(
                {
                    k: v
                    for k, v in payload.items()
                    if k
                    not in {"authorization", "maintenance_window", "parent_authorization_sha256"}
                }
            )
        )

    def archive_authorization(self):
        path = self.control / ("authorization-" + self.auth_sha + ".json")
        if path.exists():
            need(digest(canonical(load(path))) == self.auth_sha, "archived_authorization_drift")
        else:
            write_new(path, self.payload)

    def receipt_authorized(self, auth_sha):
        need(
            isinstance(auth_sha, str) and re.fullmatch(r"[0-9a-f]{64}", auth_sha),
            "invalid_receipt_authority",
        )
        if auth_sha == self.auth_sha:
            return True
        archived = load(self.control / ("authorization-" + auth_sha + ".json"))
        verify_release_authorization_signature(archived, trust_path=self.trust)
        return (
            digest(canonical(archived)) == auth_sha and self.scope_sha(archived) == self.scope_sha()
        )

    @contextmanager
    def locked(self):
        # Shared by every release for this target, not just one control directory.
        fd = os.open(
            self.control.parent / "program-target.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        try:
            need(
                os.fstat(fd).st_uid == os.getuid() and not os.fstat(fd).st_mode & 0o077,
                "unsafe_lock",
            )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Blocked("executor_busy") from error
            yield
        finally:
            os.close(fd)

    def validate(self, action):
        p = self.payload
        verify_release_authorization_signature(p, trust_path=self.trust)
        a = p["authorization"]
        need(
            p.get("schema") == SCHEMA and p.get("target") == self.runtime.target,
            "wrong_program_contract",
        )
        need(
            a.get("release_contract") == "formal_production_v1" and a.get("decision") == "approved",
            "not_approved",
        )
        need(a.get("course_id") == COURSE and action in a.get("actions", []), "action_not_approved")
        need(set(a["actions"]) <= {"adopt", "rollback", "recover"}, "unsupported_action")
        now, approved, expires = self.runtime.now(), date(a["approved_at"]), date(a["expires_at"])
        need(
            approved <= now <= expires <= approved + timedelta(hours=24),
            "approval_expired_or_future",
        )
        window = p["maintenance_window"]
        start, end = date(window["start"]), date(window["end"])
        need(
            approved <= start <= now <= end <= expires and end - start <= timedelta(minutes=60),
            "outside_maintenance_window",
        )
        if action == "adopt":
            need(now < start + timedelta(minutes=35), "adoption_cutoff")
        need(
            re.fullmatch(r"school-final-[a-z0-9-]{6,64}", p.get("release_id", "")),
            "invalid_release_id",
        )
        need(self.control.name == p["release_id"], "wrong_control_directory")
        need(p["executor_sha256"] == digest(Path(__file__).read_bytes()), "executor_drift")
        need(p["packet_sha256"] == PACKET, "wrong_release_packet")
        need(p["bank_sha256"] == BANK, "wrong_bank")
        need(p["preserve_bindings"] == self.runtime.expected_bindings, "wrong_preserved_bindings")
        need(set(p["before"]) == set(KEYS), "bad_baseline_shape")
        need(set(p["candidate"]) == set(KEYS) and set(p["fallback"]) == set(KEYS), "bad_slot_shape")
        need(p["candidate"]["package"] == p["fallback"]["package"], "incompatible_fallback")
        need(p["candidate"]["metadata"] == p["fallback"]["metadata"], "fallback_metadata_differs")
        self.runtime.guard(self.control)
        need(self.runtime.closed(), "public_entry_not_closed")

    def gates(self):
        gates = load(self.control / "maintenance-evidence.json")
        need(
            digest(canonical(gates)) == self.payload["maintenance_evidence_sha256"],
            "gate_receipt_drift",
        )
        need(
            gates["release_id"] == self.payload["release_id"]
            and gates["target"] == self.runtime.target,
            "wrong_gate_target",
        )
        start = date(self.payload["maintenance_window"]["start"])
        drained = date(gates["drained_at"])
        backup = gates["backup"]
        need(
            start <= drained <= date(backup["created_at"]) <= self.runtime.now(),
            "backup_not_after_drain",
        )
        need(
            backup["status"] == "verified"
            and backup["database"] == "os_agent"
            and backup["cluster"] == "os-agent-production-lhins-fkzfrlxk",
            "wrong_backup_database",
        )
        need(
            isinstance(backup["backup_id"], str)
            and re.fullmatch(r"20\d{6}T\d{6}Z-[0-9a-f]{8}", backup["backup_id"]),
            "invalid_backup_id",
        )
        backup_date = date(backup["created_at"]).astimezone(UTC)
        need(
            backup["backup_id"].startswith(backup_date.strftime("%Y%m%dT%H%M%SZ-")),
            "backup_timestamp_disagrees",
        )
        prefix = (
            "os-agent/postgresql/" + backup_date.strftime("%Y/%m/%d/") + backup["backup_id"] + "/"
        )
        for kind in ("dump", "manifest"):
            item = backup[kind]
            need(
                item["verified"] is True
                and item["server_side_encryption"] == "AES256"
                and item["bucket"] == "os-agent-backup-1407321759"
                and type(item["size_bytes"]) is int
                and item["size_bytes"] > 0
                and item["key"]
                == prefix + ("database.pgcustom" if kind == "dump" else "manifest.json")
                and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]),
                "invalid_backup_receipt",
            )
        restored = gates["restore"]
        need(
            restored["backup_id"] == backup["backup_id"]
            and restored["database"].startswith("os_agent_restore_")
            and restored["exit_code"] == 0
            and restored["revision"] == "d2e4f6a8b0c2"
            and restored["application_ready"] is True
            and restored["sha256_verified"] is True
            and restored["dump_sha256"] == backup["dump"]["sha256"]
            and date(backup["created_at"]) <= date(restored["verified_at"]) <= self.runtime.now(),
            "invalid_isolated_restore",
        )
        for name, expected in gates["evidence_files"].items():
            need(re.fullmatch(r"[a-z0-9_-]+\.json", name), "bad_evidence_path")
            need(
                inventory(self.control / name)["sha256"] == expected,
                "underlying_gate_evidence_drift",
            )
        need(
            set(gates["evidence_files"])
            == {"backup-receipt.json", "restore-receipt.json", "drain-receipt.json"},
            "gate_evidence_missing",
        )
        need(
            load(self.control / "backup-receipt.json") == backup
            and load(self.control / "restore-receipt.json") == restored
            and load(self.control / "drain-receipt.json")["drained_at"] == gates["drained_at"],
            "gate_evidence_disagrees",
        )
        return gates

    def check_slots(self):
        receipt_path = self.control / "prepare.done.json"
        need(
            inventory(receipt_path)["sha256"] == self.payload["prepare_receipt_sha256"],
            "preparation_receipt_drift",
        )
        receipt = load(receipt_path)
        need(
            isinstance(receipt["authorization_sha256"], str)
            and re.fullmatch(r"[0-9a-f]{64}", receipt["authorization_sha256"]),
            "invalid_preparation_authority_sha",
        )
        for field in ("before", "candidate", "fallback", "prepared_sha256"):
            need(receipt[field] == self.payload[field], "prepared_receipt_scope_disagrees")
        prepared_auth = load(
            self.control / ("authorization-" + receipt["authorization_sha256"] + ".json")
        )
        verify_release_authorization_signature(prepared_auth, trust_path=self.trust)
        need(
            digest(canonical(prepared_auth)) == receipt["authorization_sha256"]
            and prepared_auth["schema"] == "school-final-program-preparation-v1"
            and prepared_auth["authorization"]["decision"] == "approved"
            and prepared_auth["authorization"]["release_contract"] == "formal_production_v1"
            and prepared_auth["authorization"]["actions"] == ["prepare"]
            and prepared_auth["authorization"]["course_id"] == COURSE
            and date(prepared_auth["authorization"]["approved_at"])
            <= date(receipt["at"])
            <= date(prepared_auth["authorization"]["expires_at"]),
            "invalid_preparation_authority",
        )
        for field in (
            "target",
            "release_id",
            "packet_sha256",
            "executor_sha256",
            "preparer_sha256",
            "nginx_context_sha256",
            "systemd_units_sha256",
            "preserve_bindings",
            "before",
        ):
            need(
                prepared_auth[field] == self.payload[field],
                "preparation_approval_disagrees:" + field,
            )
        need(
            inventory(self.stage)["sha256"] == self.payload["prepared_sha256"],
            "prepared_tree_drift",
        )
        for name in KEYS:
            need(
                inventory(self.runtime.paths[name])["sha256"] == self.payload["before"][name],
                "live_baseline_drift:" + name,
            )
            need(
                inventory(self.stage / ("candidate-" + name))["sha256"]
                == self.payload["candidate"][name],
                "candidate_drift:" + name,
            )
            if name not in ("package", "metadata"):
                need(
                    inventory(self.stage / ("fallback-" + name))["sha256"]
                    == self.payload["fallback"][name],
                    "fallback_drift:" + name,
                )
        self.runtime.check_prepared(self.stage, self.payload)

    def intent(self, action, value):
        path = self.control / (action + ".intent.json")
        need(not path.exists(), "action_already_consumed:" + action)
        self.archive_authorization()
        write_new(
            path,
            {
                "action": action,
                "authorization_sha256": self.auth_sha,
                "scope_sha256": self.scope_sha(),
                "at": stamp(),
                **value,
            },
        )

    def step(self, action, name, operation):
        self.live_guard()
        done = self.control / (action + "." + name + ".done.json")
        if done.exists():
            need(
                self.receipt_authorized(load(done)["authorization_sha256"]),
                "receipt_authorization_drift",
            )
            if name in {"start", "stop", "nginx-test"}:
                # A receipt proves the earlier command, not today's unit state.
                # systemctl start/stop are idempotent desired-state operations.
                operation()
            return
        intent = self.control / (action + "." + name + ".intent.json")
        if not intent.exists():
            write_new(intent, {"authorization_sha256": self.auth_sha, "at": stamp()})
        else:
            need(
                self.receipt_authorized(load(intent)["authorization_sha256"]),
                "intent_authorization_drift",
            )
        operation()
        self.runtime.fault(action + "." + name + ".after")
        write_new(done, {"authorization_sha256": self.auth_sha, "at": stamp()})
        self.runtime.fault(action + "." + name + ".durable")

    def live_guard(self):
        need(
            self.runtime.now() <= date(self.payload["maintenance_window"]["end"])
            and self.runtime.now() <= date(self.payload["authorization"]["expires_at"]),
            "execution_window_expired",
        )
        need(self.runtime.closed(), "public_entry_not_closed")

    def assert_live(self, mode):
        for name in KEYS:
            need(
                inventory(self.runtime.paths[name])["sha256"] == self.payload[mode][name],
                "final_component_drift:" + name,
            )

    def exchange(self, action, name, source, allowed_before, wanted):
        self.live_guard()
        live = self.runtime.paths[name]
        old = self.control / (action + "-before-" + name)
        if live.exists() and inventory(live)["sha256"] == wanted:
            if (
                wanted in allowed_before
                and not old.exists()
                and source.exists()
                and inventory(source)["sha256"] == wanted
            ):
                return  # Already compatible at the signed baseline: a real no-op.
            # A completed physical rename can precede its durable done receipt.
            need(
                old.exists() and inventory(old)["sha256"] in allowed_before and not source.exists(),
                "unproven_completed_exchange",
            )
            return
        if live.exists():
            need(
                inventory(live)["sha256"] in allowed_before and not old.exists(),
                "unexpected_live_or_preimage:" + name,
            )
            need(inventory(source)["sha256"] == wanted, "source_drift:" + name)
            os.rename(live, old)
            sync_dir(live.parent)
            sync_dir(old.parent)
            self.runtime.fault(action + "." + name + ".parked")
        else:
            need(
                old.exists() and inventory(old)["sha256"] in allowed_before,
                "missing_valid_preimage:" + name,
            )
        need(
            inventory(source)["sha256"] == wanted and not live.exists(),
            "missing_staged_source:" + name,
        )
        os.rename(source, live)
        sync_dir(source.parent)
        sync_dir(live.parent)
        need(inventory(live)["sha256"] == wanted, "adopted_component_mismatch")

    def stopped_snapshot(self):
        self.runtime.stop()
        need(self.runtime.stopped(), "services_not_stopped")
        snapshot = self.runtime.snapshot()
        need(snapshot["bindings"] == self.payload["preserve_bindings"], "binding_drift")
        need(snapshot["revision"] == "d2e4f6a8b0c2", "schema_drift")
        return snapshot

    def adopt(self):
        self.validate("adopt")
        need(
            not (self.control / "adopt.intent.json").exists()
            and not (self.control / "rollback.intent.json").exists(),
            "adoption_already_consumed",
        )
        self.check_slots()
        gates = self.gates()
        snapshot = self.runtime.snapshot()
        need(
            snapshot["bindings"] == self.payload["preserve_bindings"],
            "signed_bindings_do_not_match_database",
        )
        need(snapshot["revision"] == "d2e4f6a8b0c2", "schema_drift")
        need(
            digest(canonical(snapshot)) == gates["database_cut_sha256"],
            "database_changed_since_final_backup",
        )
        self.intent("adopt", {"snapshot": snapshot})
        self.step("adopt", "stop", self.runtime.stop)
        need(self.runtime.stopped(), "services_not_stopped")
        need(
            digest(canonical(self.runtime.snapshot())) == gates["database_cut_sha256"],
            "accepted_write_after_backup_cut",
        )
        for name in KEYS:
            self.step(
                "adopt",
                name,
                lambda n=name: self.exchange(
                    "adopt",
                    n,
                    self.stage / ("candidate-" + n),
                    {self.payload["before"][n]},
                    self.payload["candidate"][n],
                ),
            )
        self.step("adopt", "nginx-test", self.runtime.nginx_test)
        self.step("adopt", "reload", self.runtime.nginx_reload)
        self.step("adopt", "start", self.runtime.start)
        self.runtime.ready(self.payload["candidate"]["package"])
        self.assert_live("candidate")
        preserve(snapshot, self.runtime.snapshot())
        need(self.runtime.closed(), "public_entry_opened")
        write_new(
            self.control / "adopt.done.json",
            {"authorization_sha256": self.auth_sha, "at": stamp(), "public_open": False},
        )
        return {"status": "ADOPTED_MAINTENANCE_CLOSED", "public_open": False}

    def rollback(self, *, recover=False):
        self.validate("recover" if recover else "rollback")
        need((self.control / "adopt.intent.json").exists(), "nothing_to_recover")
        original = load(self.control / "adopt.intent.json")
        if original["authorization_sha256"] != self.auth_sha:
            need(
                set(self.payload["authorization"]["actions"]) <= {"rollback", "recover"}
                and self.payload.get("parent_authorization_sha256")
                == original["authorization_sha256"]
                and original["scope_sha256"] == self.scope_sha()
                and self.receipt_authorized(original["authorization_sha256"]),
                "recovery_reauthorization_drift",
            )
        self.archive_authorization()
        need(not (self.control / "rollback.done.json").exists(), "rollback_already_consumed")
        pending = self.control / "rollback.intent.json"
        need(
            not recover or pending.exists() or not (self.control / "adopt.done.json").exists(),
            "completed_adoption_use_explicit_rollback",
        )
        if pending.exists():
            need(recover, "rollback_incomplete_use_recover")
            intent = load(pending)
            need(
                self.receipt_authorized(intent["authorization_sha256"]),
                "rollback_authorization_drift",
            )
            snapshot = intent["snapshot"]
        else:
            need(
                recover or (self.control / "adopt.done.json").exists(),
                "incomplete_adoption_use_recover",
            )
            snapshot = self.stopped_snapshot()
            preserve(original["snapshot"], snapshot, allow_mutable_updates=True)
            self.intent("rollback", {"snapshot": snapshot})
        self.runtime.stop()
        need(self.runtime.stopped(), "services_not_stopped")
        # Finish interrupted program components forward; never restore the old program.
        for name in ("package", "metadata"):
            self.exchange(
                "adopt",
                name,
                self.stage / ("candidate-" + name),
                {self.payload["before"][name]},
                self.payload["candidate"][name],
            )
        for name in ("env", "web", "nginx"):
            # Complete a parked adoption rename before creating a distinct rollback preimage.
            if (
                not self.runtime.paths[name].exists()
                and not (self.control / ("rollback-before-" + name)).exists()
            ):
                self.exchange(
                    "adopt",
                    name,
                    self.stage / ("candidate-" + name),
                    {self.payload["before"][name]},
                    self.payload["candidate"][name],
                )
            wanted = self.payload["fallback"][name]
            if (
                name == "nginx"
                and self.runtime.paths[name].exists()
                and inventory(self.runtime.paths[name])["sha256"] == wanted
            ):
                continue  # Identical candidate/fallback diagram policy needs no second rename.
            self.step(
                "rollback",
                name,
                lambda n=name: self.exchange(
                    "rollback",
                    n,
                    self.stage / ("fallback-" + n),
                    {self.payload["before"][n], self.payload["candidate"][n]},
                    self.payload["fallback"][n],
                ),
            )
        self.step("rollback", "nginx-test", self.runtime.nginx_test)
        self.step("rollback", "reload", self.runtime.nginx_reload)
        self.step("rollback", "start", self.runtime.start)
        self.runtime.ready(self.payload["fallback"]["package"])
        self.assert_live("fallback")
        preserve(snapshot, self.runtime.snapshot())
        need(self.runtime.closed(), "public_entry_opened")
        write_new(
            self.control / "rollback.done.json",
            {
                "authorization_sha256": self.auth_sha,
                "at": stamp(),
                "snapshot_sha256": digest(canonical(snapshot)),
                "public_open": False,
                "database_restored": False,
            },
        )
        return {"status": "COMPATIBLE_FALLBACK_MAINTENANCE_CLOSED", "database_restored": False}

    def execute(self, action):
        with self.locked():
            if action == "adopt":
                return self.adopt()
            need(action in ("rollback", "recover"), "unsupported_action")
            return self.rollback(recover=action == "recover")


class LinuxRuntime:
    target = SITE

    def __init__(self, preserve_bindings, nginx_context_sha256=None, systemd_units_sha256=None):
        self.expected_bindings = preserve_bindings
        self.expected_nginx_context = nginx_context_sha256
        self.expected_systemd_units = systemd_units_sha256
        base = Path("/www/os-agent-system/backend/.venv/lib/python3.12/site-packages")
        self.paths = {
            "package": base / "os_agent_system",
            "metadata": base / "os_agent_system-0.1.0.dist-info",
            "env": Path("/etc/os-agent/os-agent.env"),
            "web": Path("/www/os-agent-system/web/dist"),
            "nginx": Path("/etc/nginx/conf.d/os-agent-http-bootstrap.conf"),
        }
        self.bin_root = Path("/www/os-agent-system/backend/.venv/bin")

    def guard(self, control):
        need(
            platform.system() == "Linux"
            and platform.node() == SITE["hostname"]
            and os.getuid() == 0,
            "not_production_host",
        )
        need(control.parent == Path("/www/os-agent-system/.program-releases"), "wrong_control_root")
        for name, path in self.paths.items():
            need(not path.is_symlink(), "unsafe_target")
            safe(path.parent, directory=True)
            if path.exists():
                safe(path)
            else:
                parked = [
                    control / (action + "-before-" + name) for action in ("adopt", "rollback")
                ]
                need(any(p.exists() and safe(p) for p in parked), "missing_unrecorded_target")
            need(path.parent.stat().st_dev == control.stat().st_dev, "cross_device_adoption")
        need(
            isinstance(self.expected_systemd_units, dict)
            and set(self.expected_systemd_units) == set(SERVICES),
            "unit_baseline_missing",
        )
        for unit in SERVICES:
            current = self.run(["/usr/bin/systemctl", "cat", unit]).encode()
            need(digest(current) == self.expected_systemd_units[unit], "systemd_unit_drift")

    def now(self):
        return datetime.now(UTC)

    def fault(self, _point):
        pass

    def closed(self):
        marker = Path("/etc/nginx/os-agent-release-20260906.public-open")
        need(not marker.is_symlink(), "unsafe_public_marker")
        if marker.exists():
            return False
        # Test effective public guard, not merely absence of a marker file.
        try:
            urllib.request.urlopen(SITE["origin"] + "/api/health/ready", timeout=8)
        except urllib.error.HTTPError as error:
            return error.code == 503
        return False

    def run(self, command):
        result = subprocess.run(command, capture_output=True, timeout=45, check=False)
        need(result.returncode == 0, "fixed_command_failed:" + command[0])
        return result.stdout.decode()

    def stop(self):
        self.run(["/usr/bin/systemctl", "stop", *SERVICES])

    def stopped(self):
        return all(
            self.run(["/usr/bin/systemctl", "show", name, "--property=MainPID", "--value"]).strip()
            == "0"
            for name in SERVICES
        )

    def start(self):
        self.run(["/usr/bin/systemctl", "start", *SERVICES])

    def nginx_test(self):
        need(self.nginx_context() == self.expected_nginx_context, "nginx_context_drift")
        self.run(["/usr/sbin/nginx", "-t"])

    def nginx_reload(self):
        need(self.nginx_context() == self.expected_nginx_context, "nginx_context_drift")
        self.run(["/usr/bin/systemctl", "reload", "nginx.service"])

    def nginx_context(self):
        raw = self.run(["/usr/sbin/nginx", "-T"])
        sections = re.split(r"(?m)^# configuration file ([^\n]+):\n", raw)
        need(len(sections) > 2 and len(sections) % 2 == 1, "nginx_context_shape")
        target = str(self.paths["nginx"])
        need(sections[1::2].count(target) == 1, "nginx_target_include_shape")
        retained = sections[0] + "".join(
            "# configuration file " + name + ":\n" + body
            for name, body in zip(sections[1::2], sections[2::2], strict=True)
            if name != target
        )
        return digest(retained.encode())

    def ready(self, expected):
        for _ in range(15):
            try:
                for port in (8010, 8011):
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health/ready", timeout=2
                    ) as response:
                        need(json.load(response)["status"] == "ready", "not_ready")
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/internal/deployment-attestation", timeout=2
                    ) as response:
                        value = json.load(response)
                    need(
                        value["startup_package_sha256"]
                        == value["current_disk_package_sha256"]
                        == expected,
                        "runtime_package_drift",
                    )
                return
            except (OSError, Blocked):
                time.sleep(1)
        raise Blocked("dual_service_readiness_failed")

    def snapshot(self):
        sql = "BEGIN READ ONLY; SET LOCAL statement_timeout='8s';\n"
        sql += (
            "SELECT json_build_object('revision',(SELECT version_num FROM alembic_version),"
            "'database',current_database(),'cluster',current_setting('cluster_name'),"
            "'read_only',current_setting('transaction_read_only'));\n"
        )
        sql += (
            "SELECT json_build_object('bindings',(SELECT json_agg(row_to_json(x)) FROM "
            "(SELECT id,course_id,path_type,content_version_id,status "
            "FROM course_path_content_bindings "
            f"WHERE course_id='{COURSE}' AND status='active' ORDER BY path_type)x),"
            "'pointer',(SELECT current_content_version_id FROM courses "
            f"WHERE id='{COURSE}'));\n"
        )
        for table in (
            "learning_events",
            "learning_sessions",
            "stage_attempts",
            "question_attempts",
        ):
            sql += (
                f"SELECT json_build_object('table','{table}','rows',coalesce(json_object_agg(x.id,"
                "encode(sha256(convert_to(row_to_json(x)::text,'UTF8')),'hex')),'{}'::json)) "
                f"FROM {table} x;\n"
            )
        sql += "ROLLBACK;"
        result = subprocess.run(
            [
                "/usr/bin/docker",
                "exec",
                "-i",
                "--user",
                "postgres",
                "os-agent-postgres",
                "psql",
                "-X",
                "-U",
                "postgres",
                "-d",
                "os_agent",
                "-A",
                "-t",
                "-v",
                "ON_ERROR_STOP=1",
            ],
            input=sql,
            text=True,
            capture_output=True,
            timeout=35,
            check=False,
        )
        need(result.returncode == 0, "readonly_database_probe_failed")
        rows = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        need(len(rows) == 6, "database_probe_shape")
        need(
            rows[0]["database"] == "os_agent"
            and rows[0]["cluster"] == "os-agent-production-lhins-fkzfrlxk"
            and rows[0]["read_only"] == "on",
            "wrong_actual_database_identity",
        )
        return {
            "revision": rows[0]["revision"],
            "bindings": rows[1],
            "rows": {row["table"]: row["rows"] for row in rows[2:]},
        }

    def check_prepared(self, stage, payload):
        need(self.nginx_context() == self.expected_nginx_context, "nginx_context_drift")
        need(payload["candidate"]["package"] == PACKAGE, "not_compatible_frozen_program")
        for mode, enabled in (("candidate", True), ("fallback", False)):
            need(
                (stage / (mode + "-env")).read_bytes()
                == patch_env(self.paths["env"].read_bytes(), enabled),
                "non_scoped_environment_change",
            )
        before_meta = (self.paths["metadata"] / "METADATA").read_text()
        after_meta = (stage / "candidate-metadata" / "METADATA").read_text()
        need(
            [s for s in before_meta.splitlines() if s.startswith("Requires-Dist:")]
            == [s for s in after_meta.splitlines() if s.startswith("Requires-Dist:")],
            "dependency_change_not_allowed",
        )
        need(
            (self.paths["metadata"] / "entry_points.txt").read_bytes()
            == (stage / "candidate-metadata" / "entry_points.txt").read_bytes(),
            "entrypoint_change_not_allowed",
        )
        old = self.paths["nginx"].read_bytes()
        new = (stage / "candidate-nginx").read_bytes()
        patch = (stage / "diagram-location.conf").read_bytes()
        need(digest(patch) == DIAGRAM_PATCH, "diagram_patch_not_frozen_r3")
        need(
            patch
            and new.count(patch) == 1
            and (
                (old.count(patch) == 0 and new.replace(patch, b"", 1) == old)
                or (old.count(patch) == 1 and new == old)
            ),
            "non_scoped_nginx_change",
        )
        need((stage / "fallback-nginx").read_bytes() == new, "fallback_diagram_policy_changed")
        for source in (self.paths["web"], stage / "candidate-web", stage / "fallback-web"):
            for asset in (source / "assets").rglob("*"):
                if asset.is_file():
                    for mode in ("candidate", "fallback"):
                        other = stage / (mode + "-web") / asset.relative_to(source)
                        need(
                            other.is_file()
                            and digest(other.read_bytes()) == digest(asset.read_bytes()),
                            "old_or_paired_assets_missing",
                        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("adopt", "rollback", "recover", "status"))
    parser.add_argument("--control", required=True, type=Path)
    parser.add_argument("--authorization", required=True, type=Path)
    parser.add_argument(
        "--trust", type=Path, default=Path("/etc/os-agent/release-approval-trust.json")
    )
    args = parser.parse_args()
    try:
        need(
            args.trust == Path("/etc/os-agent/release-approval-trust.json"),
            "production_trust_cannot_be_overridden",
        )
        payload = load(args.authorization)
        runtime = LinuxRuntime(
            payload["preserve_bindings"],
            payload["nginx_context_sha256"],
            payload["systemd_units_sha256"],
        )
        runtime.guard(args.control)
        executor = Executor(args.control, args.authorization, args.trust, runtime)
        if args.action == "status":
            result = {
                "read_only": True,
                "receipts": sorted(p.name for p in args.control.glob("*.done.json")),
            }
        else:
            result = executor.execute(args.action)
        print(json.dumps(result))
        return 0
    except (Blocked, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        # Never print config contents, answer bodies, subprocess output or credentials.
        print(json.dumps({"status": "BLOCKED_KEEP_MAINTENANCE_CLOSED"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
