"""Unadmitted production environment adapter; requires signed, reviewed inputs.

This separate candidate leaves both existing executors unchanged. It installs no
dependencies, opens no public entry and has no database restore operation. The
only CLI actions are adoption and compatible recovery of a previously prepared,
fixed pair of environments. No production execution is authorized by this file.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import pwd
import re
import subprocess
import sys
import time
import urllib.request
from datetime import timedelta
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import environment_program_release as core
import school_final_program_release as old

SCHEMA = "school-final-production-environment-release-v1"
CONTRACT = "formal_production_environment_v1"
RELEASES = Path("/www/os-agent-system/.environment-releases")
TRUST = Path("/etc/os-agent/release-approval-trust.json")
SERVICES = {
    "api": ("os-agent-api.service", "os-agent", "os_agent_system.main:app", 8010),
    "identity": (
        "os-agent-identity.service",
        "os-agent-identity",
        "os_agent_system.identity_main:app",
        8011,
    ),
}
PATHS = {
    "api": Path("/etc/systemd/system/os-agent-api.service"),
    "identity": Path("/etc/systemd/system/os-agent-identity.service"),
    "env": Path("/etc/os-agent/os-agent.env"),
    "web": Path("/www/os-agent-system/web/dist"),
    "nginx": Path("/etc/nginx/conf.d/os-agent-http-bootstrap.conf"),
}
TOOLS = {
    "systemctl": "/usr/bin/systemctl",
    "nginx": "/usr/sbin/nginx",
    "docker": "/usr/bin/docker",
}


def implementation():
    return {
        **core.implementation(),
        "production_adapter": old.digest(Path(__file__).read_bytes()),
    }


def fixed_base(path):
    path = Path(path)
    old.need(
        path.parent == RELEASES
        and re.fullmatch(r"school-final-env-[a-z0-9-]{6,64}", path.name),
        "wrong_production_environment_root",
    )
    return path


def unit_candidate(original, environment, role):
    """Render only the final interpreter and condition from the baseline."""
    old.need(role in SERVICES, "foreign_unit_role")
    _unit, user, application, port = SERVICES[role]
    original_lines = original.decode().splitlines(keepends=True)
    old_entry = (
        "/www/os-agent-system/backend/.venv/bin/uvicorn "
        f"{application} --host 127.0.0.1 --port {port} --workers 1"
    )
    expected = {
        "ConditionPathExists=/www/os-agent-system/backend/.venv/bin/uvicorn\n": f"ConditionPathExists={environment}/bin/python\n",
        f"ExecStart={old_entry}\n": f"ExecStart={environment}/bin/python -I -B -m uvicorn "
        f"{application} --host 127.0.0.1 --port {port} --workers 1\n",
    }
    old.need(
        all(original_lines.count(line) == 1 for line in expected)
        and original_lines.count(f"User={user}\n") == 1
        and original_lines.count(f"Group={user}\n") == 1,
        "unit_baseline_shape",
    )
    return "".join(expected.get(line, line) for line in original_lines).encode()


def unit_delta(original, candidate, environment, role):
    old.need(
        candidate == unit_candidate(original, environment, role),
        "non_scoped_unit_change:" + SERVICES[role][0],
    )


def retained_exchange(
    control,
    live,
    source,
    *,
    action,
    name,
    allowed,
    wanted,
    fault,
    guard,
    candidate_source=None,
    candidate_sha256=None,
    baseline_sha256=None,
):
    """Reuse the original exchange primitive, including interrupted rename repair."""

    class Exchange:
        def __init__(self):
            self.control = control
            self.runtime = self
            self.paths = {name: live}

        def live_guard(self):
            guard()

    exchange = Exchange()
    exchange.fault = fault
    if (
        action == "rollback"
        and not live.exists()
        and not (control / ("rollback-before-" + name)).exists()
    ):
        old.need(
            candidate_source is not None
            and candidate_sha256 is not None
            and baseline_sha256 is not None,
            "missing_candidate_exchange_repair",
        )
        # A crash can park the old file before publishing the candidate. Finish
        # that signed intermediate exchange while stopped, then apply fallback.
        old.Executor.exchange(
            exchange,
            "adopt",
            name,
            candidate_source,
            {baseline_sha256},
            candidate_sha256,
        )
    old.Executor.exchange(exchange, action, name, source, allowed, wanted)


class Runtime(old.LinuxRuntime):
    def __init__(self, base, payload):
        self.base = fixed_base(base)
        self.root = old.safe(self.base / "private", directory=True, private=True)
        self.profile_path = self.root / "profile.json"
        self.config = old.load(
            old.safe(self.profile_path, directory=False, private=True)
        )
        self.payload = payload
        super().__init__(payload["preserve_bindings"], payload["nginx_context_sha256"])
        self.paths = dict(PATHS)
        self.active = self.root / "live/active.json"
        self.target = {
            **old.SITE,
            "fixture": False,
            "root": str(self.base),
            "profile_sha256": old.digest(self.profile_path.read_bytes()),
        }

    def guard(self, control):
        old.need(
            platform.system() == "Linux"
            and platform.node() == old.SITE["hostname"]
            and os.getuid() == 0,
            "not_production_host",
        )
        old.need(
            control == self.root / "releases" / self.base.name,
            "wrong_production_environment_control",
        )
        old.safe(control, directory=True, private=True)
        old.safe(self.base, directory=True)
        old.need(
            self.base.stat().st_dev == control.stat().st_dev, "cross_device_control"
        )
        old.need(
            set(self.config["tools"]) == set(TOOLS), "production_tool_profile_shape"
        )

    def command(self, arguments, *, input=None, timeout=45):
        old.need(arguments[0] in TOOLS.values(), "unbound_production_tool")
        key = next(key for key, path in TOOLS.items() if path == arguments[0])
        old.need(
            old.digest(old.safe(Path(arguments[0]), directory=False).read_bytes())
            == self.config["tools"][key],
            "production_tool_drift",
        )
        result = subprocess.run(
            list(map(str, arguments)),
            capture_output=True,
            check=False,
            text=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            input=input,
            timeout=timeout,
        )
        old.need(result.returncode == 0, "production_fixed_command_failed")
        return result.stdout

    def state(self, role):
        old.need(role in SERVICES, "foreign_production_service")
        raw = self.command(
            [
                TOOLS["systemctl"],
                "show",
                SERVICES[role][0],
                "--property=FragmentPath,DropInPaths,User,Group,MainPID,ActiveState,Transient",
            ]
        )
        result = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        old.need(
            result.get("FragmentPath") == str(self.paths[role])
            and result.get("DropInPaths") == ""
            and result.get("User") == result.get("Group") == SERVICES[role][1]
            and result.get("Transient") == "no",
            "production_unit_identity_drift",
        )
        return result

    def validate_target(self, slots, action):
        old.need(self.closed(), "public_entry_not_closed")
        for role in SERVICES:
            state = self.state(role)
            if action == "adopt":
                old.need(
                    state["ActiveState"] == "active"
                    and int(state["MainPID"]) > 1
                    and state["MainPID"]
                    == self.payload["production_baseline"]["pids"][role],
                    "production_baseline_process_drift",
                )
        for name, live in self.paths.items():
            old.safe(live.parent, directory=True)
            old.need(
                live.parent.stat().st_dev == self.root.stat().st_dev,
                "cross_device_exchange",
            )
            allowed = {slot["components"][name]["sha256"] for slot in slots.values()}
            if action == "adopt":
                old.need(
                    live.exists()
                    and old.inventory(live)["sha256"]
                    == slots["before"]["components"][name]["sha256"],
                    "production_adoption_baseline_drift:" + name,
                )
            if live.exists():
                old.need(
                    old.inventory(live)["sha256"] in allowed,
                    "live_component_drift:" + name,
                )
            else:
                old.need(
                    self.valid_parked_component(name, allowed),
                    "missing_unrecorded_component:" + name,
                )
        old.need(
            self.nginx_context() == self.expected_nginx_context, "nginx_context_drift"
        )

    def valid_parked_component(self, name, allowed):
        rollback = self.control / ("rollback-before-" + name)
        parked = (
            rollback if rollback.exists() else self.control / ("adopt-before-" + name)
        )
        return parked.exists() and old.inventory(parked)["sha256"] in allowed

    def verify_controller(self):
        expected = self.config["controller_environment"]
        root = self.root / "controller-env"
        old.need(
            expected["root"] == str(root)
            and expected["kind"] == "installed-venv"
            and dict(
                core.environment_identity(root, expected=expected),
                kind="installed-venv",
            )
            == expected,
            "private_controller_environment_drift",
        )
        helper = old.safe(
            self.root / "inputs/retained_container_pg_dump.py", directory=False
        )
        old.need(
            old.digest(helper.read_bytes()) == self.config["backup_helper_sha256"],
            "prepared_backup_helper_drift",
        )

    def verify_slot(self, slot):
        mode = slot["mode"]
        old.need(mode in core.MODES, "bad_production_slot_mode")
        environment = slot["environment"]
        env_root = Path(environment["root"])
        expected_root = (
            Path("/www/os-agent-system/backend/.venv")
            if mode == "before"
            else self.base / "public/environments" / mode
        )
        old.need(
            env_root == expected_root and environment["kind"] == "installed-venv",
            "production_environment_path",
        )
        old.need(
            environment
            == dict(
                core.environment_identity(env_root, expected=environment),
                kind="installed-venv",
            ),
            "production_environment_drift",
        )
        old.need(set(slot["components"]) == set(PATHS), "production_component_shape")
        for name, item in slot["components"].items():
            source = Path(item["path"])
            old.need(
                source == self.root / "inputs" / mode / name, "production_input_path"
            )
            old.need(
                old.inventory(source)["sha256"] == item["sha256"],
                "production_input_drift",
            )
            if name == "web" and mode != "before":
                for path in (source, *source.rglob("*")):
                    old.need(
                        path.stat().st_mode & 0o777
                        == (0o755 if path.is_dir() else 0o644),
                        "public_web_mode_drift",
                    )
        if mode != "before":
            for role in SERVICES:
                unit_delta(
                    (self.root / "inputs/before" / role).read_bytes(),
                    (self.root / "inputs" / mode / role).read_bytes(),
                    env_root,
                    role,
                )
            baseline = (self.root / "inputs/before/env").read_bytes()
            old.need(
                (self.root / "inputs" / mode / "env").read_bytes()
                == old.patch_env(baseline, mode == "candidate"),
                "non_scoped_environment_flags",
            )
        package = env_root / "lib/python3.12/site-packages/os_agent_system"
        old.need(
            old.inventory(package)["sha256"] == slot["package_sha256"],
            "environment_package_drift",
        )

    def verify_asset_union(self, slots):
        old.need(
            slots["candidate"]["package_sha256"] == slots["fallback"]["package_sha256"],
            "incompatible_fallback_package",
        )
        old.need(
            slots["candidate"]["environment"]["runtime"]["distributions"]
            == slots["fallback"]["environment"]["runtime"]["distributions"],
            "incompatible_fallback_dependencies",
        )
        required = {}
        for mode in slots:
            web = self.root / "inputs" / mode / "web"
            for asset in (web / "assets").rglob("*"):
                if asset.is_file():
                    name = asset.relative_to(web / "assets").as_posix()
                    digest = old.digest(old.safe(asset, directory=False).read_bytes())
                    old.need(
                        name not in required or required[name] == digest,
                        "asset_name_collision",
                    )
                    required[name] = digest
        for mode in ("candidate", "fallback"):
            for name, digest in required.items():
                asset = self.root / "inputs" / mode / "web/assets" / name
                old.need(
                    old.digest(old.safe(asset, directory=False).read_bytes()) == digest,
                    "old_or_new_asset_missing",
                )
        nginx = self.root / "inputs"
        patch = old.safe(
            self.root / "diagram-location.conf", directory=False
        ).read_bytes()
        before = (nginx / "before/nginx").read_bytes()
        candidate = (nginx / "candidate/nginx").read_bytes()
        old.need(old.digest(patch) == old.DIAGRAM_PATCH, "diagram_policy_drift")
        old.need(
            candidate.count(patch) == 1
            and (
                (
                    before.count(patch) == 0
                    and candidate.replace(patch, b"", 1) == before
                )
                or (before.count(patch) == 1 and before == candidate)
            )
            and (nginx / "fallback/nginx").read_bytes() == candidate,
            "non_scoped_nginx_change",
        )

    def nginx_context(self):
        target = self.paths["nginx"]
        old.safe(target.parent, directory=True)
        present = target.exists()
        if not present:
            # A stopped exchange may have parked the signed preimage. Permit
            # that precise absence so recover can publish its compatible slot.
            allowed = {
                slot["components"]["nginx"]["sha256"]
                for slot in self.executor.slots.values()
            }
            old.need(
                self.valid_parked_component("nginx", allowed),
                "nginx_missing_without_signed_preimage",
            )
        raw = self.command([TOOLS["nginx"], "-T"])
        sections = re.split(r"(?m)^# configuration file ([^\n]+):\n", raw)
        old.need(len(sections) > 2 and len(sections) % 2 == 1, "nginx_context_shape")
        old.need(
            sections[1::2].count(str(target)) == int(present),
            "nginx_target_include_shape",
        )
        retained = sections[0] + "".join(
            "# configuration file " + name + ":\n" + body
            for name, body in zip(sections[1::2], sections[2::2], strict=True)
            if name != str(target)
        )
        return old.digest(retained.encode())

    def run(self, arguments):
        return self.command(arguments)

    def stop(self):
        old.need(self.closed(), "public_entry_not_closed")
        for role in SERVICES:
            self.state(role)
        self.command([TOOLS["systemctl"], "stop", *old.SERVICES])
        old.need(self.stopped(), "production_services_not_stopped")

    def stopped(self):
        states = [self.state(role) for role in SERVICES]
        return all(
            state.get("MainPID") == "0"
            and state.get("ActiveState") in {"inactive", "failed"}
            for state in states
        )

    def snapshot(self):
        config = old.safe(self.root / "docker-cli", directory=True, private=True)
        old.need(not any(config.iterdir()), "nonempty_private_docker_configuration")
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
            f"WHERE course_id='{old.COURSE}' AND status='active' ORDER BY path_type)x),"
            "'pointer',(SELECT current_content_version_id FROM courses "
            f"WHERE id='{old.COURSE}'));\n"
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
        raw = self.command(
            [
                TOOLS["docker"],
                "--host=unix:///var/run/docker.sock",
                "--config",
                str(config),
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
            timeout=35,
        )
        rows = [json.loads(line) for line in raw.splitlines() if line.startswith("{")]
        old.need(len(rows) == 6, "database_probe_shape")
        old.need(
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

    def start(self, slot):
        self.executor.guard_live()
        old.need(old.load(self.active) == slot, "starting_wrong_production_slot")
        mode = slot["mode"]
        old.need(mode in {"candidate", "fallback"}, "cannot_start_old_environment")
        action = "adopt" if mode == "candidate" else "rollback"
        # Reconciliation can follow a completed start whose done receipt was lost.
        for name in PATHS:
            self.executor.guard_live()
            item = slot["components"][name]
            allowed = {self.executor.slots["before"]["components"][name]["sha256"]}
            if action == "rollback":
                allowed.add(
                    self.executor.slots["candidate"]["components"][name]["sha256"]
                )
            pending = self.control / "pending" / (mode + "-" + name)
            live = self.paths[name]
            if not live.exists() or old.inventory(live)["sha256"] != item["sha256"]:
                old.need(self.stopped(), "configuration_change_while_running")
            retained_exchange(
                self.control,
                live,
                pending,
                action=action,
                name=name,
                allowed=allowed,
                wanted=item["sha256"],
                fault=self.fault,
                guard=self.executor.guard_live,
                candidate_source=self.control / "pending" / ("candidate-" + name),
                candidate_sha256=self.executor.slots["candidate"]["components"][name][
                    "sha256"
                ],
                baseline_sha256=self.executor.slots["before"]["components"][name][
                    "sha256"
                ],
            )
        self.executor.guard_live()
        self.command([TOOLS["systemctl"], "daemon-reload"])
        self.nginx_test()
        self.nginx_reload()
        self.command([TOOLS["systemctl"], "start", *old.SERVICES])

    def ready(self, slot):
        for _ in range(15):
            try:
                for role, (_unit, user, app, port) in SERVICES.items():
                    state = self.state(role)
                    pid = int(state["MainPID"])
                    old.need(
                        state["ActiveState"] == "active" and pid > 1,
                        "production_worker_not_running",
                    )
                    proc = Path("/proc") / str(pid)
                    argv = (
                        (proc / "cmdline")
                        .read_bytes()
                        .rstrip(b"\0")
                        .decode()
                        .split("\0")
                    )
                    expected = [
                        slot["environment"]["root"] + "/bin/python",
                        "-I",
                        "-B",
                        "-m",
                        "uvicorn",
                        app,
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                        "--workers",
                        "1",
                    ]
                    uids = next(
                        line.split()[1:]
                        for line in (proc / "status").read_text().splitlines()
                        if line.startswith("Uid:")
                    )
                    old.need(
                        argv == expected
                        and set(map(int, uids)) == {pwd.getpwnam(user).pw_uid},
                        "production_worker_identity_drift",
                    )
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health/ready", timeout=2
                    ) as response:
                        old.need(
                            json.load(response)["status"] == "ready",
                            "production_worker_not_ready",
                        )
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/internal/deployment-attestation",
                        timeout=2,
                    ) as response:
                        value = json.load(response)
                    old.need(
                        value["startup_package_sha256"]
                        == value["current_disk_package_sha256"]
                        == slot["package_sha256"]
                        and value["startup_import_origin"]
                        == str(
                            Path(slot["environment"]["root"])
                            / "lib/python3.12/site-packages/os_agent_system/__init__.py"
                        ),
                        "production_import_or_package_drift",
                    )
                return
            except (OSError, ValueError, old.Blocked):
                time.sleep(1)
        raise old.Blocked("production_dual_service_readiness_failed")


class Executor(core.Executor):
    def __init__(self, control, authorization, runtime):
        self.control = old.safe(Path(control), directory=True, private=True)
        self.authorization = Path(authorization)
        old.need(
            self.authorization.parent == self.control, "authority_path_outside_control"
        )
        self.trust, self.runtime = TRUST, runtime
        runtime.guard(self.control)
        self.payload = old.load(
            old.safe(self.authorization, directory=False, private=True)
        )
        self.auth_sha = old.digest(old.canonical(self.payload))
        runtime.control, runtime.executor = self.control, self

    def validate(self, action):
        p, r = self.payload, self.runtime
        old.verify_release_authorization_signature(p, trust_path=TRUST)
        a = p["authorization"]
        old.need(
            p["schema"] == SCHEMA and p["implementation"] == implementation(),
            "production_controller_drift",
        )
        old.need(
            p["target"] == r.target and p["target"]["fixture"] is False,
            "production_target_drift",
        )
        old.need(
            a["release_contract"] == CONTRACT
            and a["decision"] == "approved"
            and a["course_id"] == old.COURSE,
            "not_approved",
        )
        old.need(
            action in a["actions"]
            and set(a["actions"]) <= {"adopt", "rollback", "recover"},
            "action_not_approved",
        )
        approved, expiry = old.date(a["approved_at"]), old.date(a["expires_at"])
        start, end = (
            old.date(p["maintenance_window"][key]) for key in ("start", "end")
        )
        old.need(
            approved
            <= start
            <= r.now()
            <= end
            <= expiry
            <= approved + timedelta(hours=24)
            and end - start <= timedelta(minutes=60),
            "outside_approved_window",
        )
        if action == "adopt":
            old.need(r.now() < start + timedelta(minutes=35), "adoption_cutoff")
        old.need(
            p["release_id"] == r.base.name == self.control.name, "wrong_release_id"
        )
        old.need(
            p["preserve_bindings"] == r.expected_bindings
            and set(p["slots"]) == set(core.MODES),
            "production_scope_shape",
        )
        prepared = old.load(
            old.safe(self.control / "prepare.done.json", directory=False, private=True)
        )
        old.need(
            old.digest(old.canonical(prepared)) == p["prepared_sha256"]
            and prepared["schema"] == "production-environment-prepared-v1"
            and prepared["status"] == "PREPARED_ONLY_NOT_ADOPTED"
            and prepared["target"] == r.target
            and prepared["implementation"] == implementation()
            and prepared["slots"] == p["slots"],
            "production_preparation_drift",
        )
        review = p["independent_review"]
        old.need(
            review["status"] == "PASS"
            and review["implementation"] == implementation()
            and re.fullmatch(r"[a-f0-9]{64}", review["report_sha256"]),
            "production_independent_review_missing",
        )
        r.verify_controller()
        self.slots = {}
        for mode in core.MODES:
            item = p["slots"][mode]
            old.need(
                item["file"] == "slots/" + mode + ".json", "bad_production_slot_path"
            )
            path = old.safe(self.control / item["file"], directory=False, private=True)
            old.need(
                old.digest(path.read_bytes()) == item["sha256"],
                "production_slot_descriptor_drift",
            )
            slot = old.load(path)
            old.need(
                slot["schema"] == "production-environment-slot-v1"
                and slot["mode"] == mode,
                "production_slot_schema",
            )
            r.verify_slot(slot)
            self.slots[mode] = slot
        r.verify_asset_union(self.slots)
        r.validate_target(self.slots, action)

    def gate(self):
        # The original production gates require real COS, post-drain backup and
        # isolated restoration receipts. Synthetic fixture receipts cannot pass.
        gates = old.load(self.control / "maintenance-evidence.json")
        old.need(
            gates.get("synthetic") is False
            and gates.get("release_gate_eligible") is True,
            "synthetic_or_ineligible_production_gates",
        )
        old.Executor.gates(self)
        old.need(
            old.digest(old.canonical(self.snapshot()))
            == self.payload["gate"]["snapshot_sha256"],
            "production_database_changed_since_cut",
        )

    def adopt(self):
        result = super().adopt()
        return {
            **result,
            "status": "PRODUCTION_ENVIRONMENT_ADOPTED_CLOSED",
            "production_admitted": True,
        }

    def rollback(self, recovering):
        result = super().rollback(recovering)
        return {
            **result,
            "status": "PRODUCTION_COMPATIBLE_FALLBACK_CLOSED",
            "production_admitted": True,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("adopt", "rollback", "recover", "status"))
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--authorization", required=True, type=Path)
    args = parser.parse_args()
    try:
        base = fixed_base(args.base)
        control = base / "private/releases" / base.name
        old.need(args.authorization.parent == control, "authority_path_outside_control")
        payload = old.load(old.safe(args.authorization, directory=False, private=True))
        runtime = Runtime(base, payload)
        executor = Executor(control, args.authorization, runtime)
        if args.action == "status":
            result = {
                "read_only": True,
                "receipts": sorted(path.name for path in control.glob("*.done.json")),
            }
        else:
            result = executor.execute(args.action)
        print(json.dumps(result))
        return 0
    except (
        old.Blocked,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ):
        print(json.dumps({"status": "BLOCKED_KEEP_MAINTENANCE_CLOSED"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
