"""Linux-only, transient systemd/Nginx adapter for an owned synthetic lab.

This is deliberately a separate CLI. It does not admit production targets or
interpret arbitrary unit names, configuration paths, commands or database URLs.
The existing environment controller and its local-file adapter remain unchanged.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

# The lab verifies this private source directory before launching the CLI.
# Isolated Python intentionally omits a script's directory from sys.path.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import environment_program_release as core
import school_final_program_release as old

ROLES = ("runtime", "identity")
FACTORIES = {role: f"os_agent_system.main:create_{role}_app" for role in ROLES}
PORTS = {"runtime": 8010, "identity": 8011}
TOOLS = {
    "systemctl": "/usr/bin/systemctl",
    "systemd-run": "/usr/bin/systemd-run",
    "nsenter": "/usr/bin/nsenter",
    "nginx": "/usr/sbin/nginx",
    "env": "/usr/bin/env",
}


def lab_base(value):
    path = Path(value)
    old.need(
        re.fullmatch(r"/opt/kg-environment-lab-[a-f0-9]{12}", str(path)),
        "not_dedicated_linux_lab",
    )
    return path


def tag_for(base):
    return "kg-env-" + lab_base(base).name.rsplit("-", 1)[1]


def nginx_config(base):
    """No external includes, credentials, production origin or host listener."""
    base = lab_base(base)
    tag = tag_for(base)
    locations = "".join(
        f"location = /__fixture__/{role}/ready {{ proxy_pass http://127.0.0.1:{PORTS[role]}/health/ready; }}\n"
        f"location = /__fixture__/{role}/denied {{ proxy_pass http://127.0.0.1:{PORTS[role]}"
        + ("/api/v1/learning/overview" if role == "runtime" else "/api/v1/auth/session")
        + "; }\n"
        for role in ROLES
    )
    return (
        f"daemon off;\npid /run/{tag}/nginx.pid;\nerror_log stderr;\n"
        f"user kgel{tag.rsplit('-', 1)[1]}n;\nevents {{}}\nhttp {{\n"
        "access_log off;\n"
        f"client_body_temp_path /run/{tag}/client;\n"
        f"proxy_temp_path /run/{tag}/proxy;\n"
        f"fastcgi_temp_path /run/{tag}/fastcgi;\n"
        f"uwsgi_temp_path /run/{tag}/uwsgi;\n"
        f"scgi_temp_path /run/{tag}/scgi;\n"
        "server { listen 127.0.0.1:18080; server_name fixture.invalid;\n"
        + locations
        + f"location /__fixture__/assets/ {{ alias {base}/public/assets/; autoindex off; }}\n"
        "location / { return 503; }\n}\n}\n"
    ).encode()


def unit_properties(base, role):
    old.need(role in (*ROLES, "nginx"), "unknown_fixture_role")
    tag = tag_for(base)
    props = {
        "Type": "exec",
        "DynamicUser": "yes",
        "User": "kgel" + tag.rsplit("-", 1)[1] + role[0],
        "PrivateNetwork": "yes",
        "PrivateTmp": "yes",
        "ProtectSystem": "strict",
        "ProtectHome": "yes",
        "NoNewPrivileges": "yes",
        "KillMode": "control-group",
        "TimeoutStopSec": "20",
        "RuntimeMaxSec": "1500",
        "MemoryMax": "256M" if role != "nginx" else "64M",
        "CPUQuota": "20%" if role != "nginx" else "5%",
        "UMask": "0077",
        "InaccessiblePaths": f"{base}/private /etc/os-agent /etc/nginx /www /root /home",
        "WorkingDirectory": f"{base}/public",
    }
    if role == "nginx":
        props.update(RuntimeDirectory=tag, RuntimeDirectoryMode="0700")
    else:
        props["JoinsNamespaceOf"] = tag + "-nginx.service"
        props["After"] = tag + "-nginx.service"
        props["BindsTo"] = tag + "-nginx.service"
    return props


def transient_command(base, role, command):
    properties = unit_properties(base, role)
    return [
        TOOLS["systemd-run"],
        "--quiet",
        "--collect",
        "--unit=" + tag_for(base) + "-" + role + ".service",
        *[f"--property={key}={value}" for key, value in properties.items()],
        TOOLS["env"],
        "-i",
        "PATH=/usr/bin:/bin",
        "LANG=C.UTF-8",
        "PYTHONDONTWRITEBYTECODE=1",
        *map(str, command),
    ]


def publish(path, raw):
    """Immutable public fixture input; retain every prior entry and staging link."""
    if path.exists():
        old.need(
            old.safe(path, directory=False).read_bytes() == raw, "published_input_drift"
        )
        return
    old.write_new(path, json.loads(raw))
    path.chmod(0o644)
    old.sync_dir(path.parent)


class Runtime:
    def __init__(self, root):
        self.root = old.safe(Path(root), directory=True, private=True)
        self.base = lab_base(self.root.parent)
        old.need(self.root == self.base / "private", "wrong_private_control_root")
        self.public = old.safe(self.base / "public", directory=True)
        old.need(
            (self.root / "fixture-only").read_text()
            == "synthetic-systemd-environment-v1\n",
            "missing_fixture_marker",
        )
        self.profile_path = self.root / "runtime.json"
        self.config = old.load(self.profile_path)
        self.active = self.root / "live/active.json"
        self.expected_bindings = self.config["bindings"]
        self.tag = tag_for(self.base)
        self.units = {
            role: self.tag + "-" + role + ".service" for role in (*ROLES, "nginx")
        }
        self.target = {
            "fixture": True,
            "root": str(self.root),
            "adapter_sha256": old.digest(Path(__file__).read_bytes()),
            "runtime_profile_sha256": old.digest(self.profile_path.read_bytes()),
        }

    def now(self):
        return datetime.now(UTC)

    def command(self, args, *, allow_missing=False, timeout=30):
        old.need(args[0] in TOOLS.values(), "unbound_command")
        name = next(name for name, path in TOOLS.items() if path == args[0])
        old.need(
            old.digest(old.safe(Path(args[0]), directory=False).read_bytes())
            == self.config["tools"][name],
            "tool_binary_drift",
        )
        result = subprocess.run(
            list(map(str, args)),
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        old.need(
            result.returncode == 0
            or (allow_missing and "LoadState=not-found" in result.stdout),
            "fixture_command_failed",
        )
        return result.stdout

    def state(self, role):
        old.need(role in self.units, "foreign_unit")
        raw = self.command(
            [
                TOOLS["systemctl"],
                "show",
                self.units[role],
                "--property=LoadState,ActiveState,MainPID,User,DynamicUser,Transient,PrivateNetwork,JoinsNamespaceOf,NoNewPrivileges,ProtectSystem,ProtectHome,KillMode",
            ],
            allow_missing=True,
        )
        return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)

    def process(self, pid):
        old.need(pid > 1, "invalid_fixture_pid")
        root = Path("/proc") / str(pid)
        status = (root / "status").read_text()
        uids = next(
            line.split()[1:] for line in status.splitlines() if line.startswith("Uid:")
        )
        gids = next(
            line.split()[1:] for line in status.splitlines() if line.startswith("Gid:")
        )
        return {
            "uids": list(map(int, uids)),
            "gids": list(map(int, gids)),
            "argv": (root / "cmdline").read_bytes().rstrip(b"\0").decode().split("\0"),
            "net": os.readlink(root / "ns/net"),
            "exe": str((root / "exe").resolve(strict=True)),
            "start": (root / "stat").read_text().rsplit(") ", 1)[1].split()[19],
        }

    def host_network(self):
        return os.readlink("/proc/1/ns/net")

    def inspect(self, role):
        state = self.state(role)
        old.need(
            state.get("Transient") == "yes"
            and state.get("PrivateNetwork") == "yes"
            and state.get("DynamicUser") == "yes"
            and state.get("User") == unit_properties(self.base, role)["User"],
            "unit_identity_or_isolation_drift",
        )
        old.need(
            state.get("NoNewPrivileges") == "yes"
            and state.get("ProtectSystem") == "strict"
            and state.get("ProtectHome") == "yes"
            and state.get("KillMode") == "control-group",
            "unit_sandbox_drift",
        )
        pid = int(state["MainPID"])
        proc = self.process(pid)
        old.need(
            len(proc["uids"]) == 4
            and len(set(proc["uids"])) == 1
            and 61184 <= proc["uids"][0] <= 65519,
            "not_dynamic_unprivileged_uid",
        )
        old.need(proc["net"] != self.host_network(), "host_network_namespace")
        old.need(
            len(proc["gids"]) == 4
            and len(set(proc["gids"])) == 1
            and 61184 <= proc["gids"][0] <= 65519,
            "not_dynamic_unprivileged_gid",
        )
        if role != "nginx":
            old.need(
                self.units["nginx"] in state.get("JoinsNamespaceOf", "").split(),
                "wrong_namespace_anchor",
            )
        return {"pid": pid, **proc}

    def anchor(self):
        proc = self.inspect("nginx")
        old.need(proc["exe"] == TOOLS["nginx"], "wrong_nginx_process")
        old.need(
            {key: proc[key] for key in ("pid", "start", "net")}
            == self.config["nginx_anchor"],
            "nginx_anchor_changed",
        )
        return proc

    def guard(self, control):
        old.need(
            sys.platform == "linux" and os.getuid() == 0, "requires_linux_fixture_owner"
        )
        old.need(control.parent == self.root / "releases", "foreign_control_directory")
        old.need(
            self.config["schema"] == "systemd-environment-fixture-v1",
            "wrong_profile_schema",
        )
        old.need(self.config["tools"].keys() == TOOLS.keys(), "missing_bound_tool")
        for key, expected in self.config["tools"].items():
            path = old.safe(Path(TOOLS[key]), directory=False)
            old.need(old.digest(path.read_bytes()) == expected, "tool_binary_drift")
        for name in ("service", "http_probe"):
            path = old.safe(self.public / (name + ".py"), directory=False)
            old.need(
                old.digest(path.read_bytes()) == self.config["scripts"][name],
                "fixture_script_drift",
            )
        old.need(
            (self.public / "nginx.conf").read_bytes() == nginx_config(self.base),
            "nginx_configuration_drift",
        )
        env = self.config["controller_environment"]
        old.need(Path(sys.prefix) == Path(env["root"]), "controller_interpreter_drift")
        old.need(
            core.environment_identity(Path(env["root"]), expected=env) == env,
            "controller_environment_drift",
        )
        old.need(
            Path(env["root"]) == self.base / "controller-env",
            "controller_not_independent",
        )
        for name in ("empty-passfile", "empty-pgservice"):
            old.need(
                old.safe(self.root / name, directory=False, private=True).stat().st_size
                == 0,
                "nonempty_credential_placeholder",
            )
        self.anchor()

    def fault(self, point):
        if os.environ.get("OS_AGENT_SYSTEMD_FIXTURE_CRASH_AT") == point:
            if os.environ.get("OS_AGENT_SYSTEMD_FIXTURE_SIGNAL") == "SIGKILL":
                os.kill(os.getpid(), signal.SIGKILL)
            os._exit(86)

    def http(self, path):
        old.need(path in ("/", "/api/", "/__fixture__/report"), "unbound_http_path")
        anchor = self.anchor()
        old.need(
            old.digest(
                old.safe(self.public / "http_probe.py", directory=False).read_bytes()
            )
            == self.config["scripts"]["http_probe"],
            "fixture_script_drift",
        )
        raw = self.command(
            [
                TOOLS["nsenter"],
                "--target",
                str(anchor["pid"]),
                "--net",
                "--",
                sys.executable,
                "-I",
                "-B",
                str(self.public / "http_probe.py"),
                path,
            ],
            timeout=12,
        )
        return json.loads(raw)

    def closed(self):
        return self.http("/")["status"] == 503 and self.http("/api/")["status"] == 503

    def verify_slot(self, slot):
        old.need(
            old.digest(old.canonical(slot) + b"\n") in self.config["slot_sha256"],
            "unadmitted_slot",
        )
        env = slot["environment"]
        root = old.safe(Path(env["root"]), directory=True)
        old.need(root.parent == self.public / "environments", "foreign_environment")
        old.need(env["kind"] == "installed-venv", "requires_installed_environment")
        old.need(
            env
            == dict(
                core.environment_identity(root, expected=env), kind="installed-venv"
            ),
            "installed_environment_drift",
        )
        old.need(
            slot["service_entries"]
            == {
                role: {"python": str(root / "bin/python"), "factory": FACTORIES[role]}
                for role in ROLES
            },
            "service_factory_drift",
        )
        for name in ("lock", "wheel"):
            item = slot["inputs"][name]
            path = old.safe(Path(item["path"]), directory=False)
            old.need(
                path.parent == self.root / "inputs"
                and old.digest(path.read_bytes()) == item["sha256"],
                "input_drift",
            )
        old.need(set(slot["inputs"]) == {"lock", "wheel"}, "input_shape_drift")

    def verify_asset_union(self, slots):
        required = {}
        for slot in slots.values():
            old.need(
                Path(slot["assets"]["root"]) == self.public / "assets", "foreign_assets"
            )
            for name, digest in slot["assets"]["required"].items():
                old.need(
                    name not in required or required[name] == digest, "asset_collision"
                )
                required[name] = digest
        for name, digest in required.items():
            old.need(re.fullmatch(r"[a-zA-Z0-9_-]+\.js", name), "unsafe_fixture_asset")
            old.need(
                old.digest(
                    old.safe(
                        self.public / "assets" / name, directory=False
                    ).read_bytes()
                )
                == digest,
                "asset_union_drift",
            )

    def entry(self, role, slot):
        old.need(role in ROLES, "foreign_service_role")
        return {
            "schema": "dual-service-fixture-v1",
            "base": str(self.base),
            "role": role,
            "user": unit_properties(self.base, role)["User"],
            "environment": slot["environment"]["root"],
            "factory": FACTORIES[role],
            "flags": slot["flags"],
            "port": PORTS[role],
            "database_url": f"postgresql+psycopg://fixture_{role}@/os_agent_restore_environment?host={self.public}/socket",
            "slot_sha256": old.digest(old.canonical(slot) + b"\n"),
        }

    def entry_path(self, role, slot):
        raw = old.canonical(self.entry(role, slot)) + b"\n"
        return self.public / "entries" / (old.digest(raw) + ".json"), raw

    def argv(self, role, slot):
        path, _ = self.entry_path(role, slot)
        return [
            slot["service_entries"][role]["python"],
            "-I",
            "-B",
            str(self.public / "service.py"),
            str(path),
        ]

    def assert_service(self, role, slots):
        end = time.monotonic() + 3
        wrapper_pid = None
        while True:
            proc = self.inspect(role)
            old.need(
                proc["net"] == self.anchor()["net"], "service_outside_fixture_network"
            )
            old.need(
                wrapper_pid is None or proc["pid"] == wrapper_pid, "launch_pid_changed"
            )
            if any(
                proc["argv"] == self.argv(role, slot)
                and proc["exe"] == slot["environment"]["interpreter"]
                for slot in slots
            ):
                return proc
            # Type=exec has executed env(1), not necessarily its final Python.
            # Wait only for this exact admitted wrapper under the same verified
            # unit/UID/GID/namespace/PID; every foreign process still fails now.
            prefix = [
                TOOLS["env"],
                "-i",
                "PATH=/usr/bin:/bin",
                "LANG=C.UTF-8",
                "PYTHONDONTWRITEBYTECODE=1",
            ]
            old.need(
                proc["exe"] == str(Path(TOOLS["env"]).resolve())
                and any(
                    proc["argv"] == prefix + self.argv(role, slot) for slot in slots
                ),
                "unrecognized_service_process",
            )
            old.need(time.monotonic() < end, "service_env_handoff_timed_out")
            if wrapper_pid is None:
                old.write_new(
                    self.root
                    / "observations"
                    / ("handoff-" + str(time.time_ns()) + ".json"),
                    {
                        "event": "verified_env_wrapper_before_python",
                        "role": role,
                        "pid": proc["pid"],
                        "argv_sha256": old.digest(old.canonical(proc["argv"])),
                        "synthetic": True,
                        "release_gate_eligible": False,
                    },
                )
            wrapper_pid = proc["pid"]
            time.sleep(0.02)

    def admitted_slots(self):
        slots = [
            old.load(self.root / "slots" / (mode + ".json")) for mode in core.MODES
        ]
        old.need(
            all(
                old.digest(old.canonical(slot) + b"\n") in self.config["slot_sha256"]
                for slot in slots
            ),
            "stored_slot_drift",
        )
        return slots

    def stop(self):
        old.need(self.closed(), "entry_not_closed")
        for role in ROLES:
            state = self.state(role)
            if state.get("LoadState") == "not-found":
                continue
            if int(state.get("MainPID", "0")):
                self.assert_service(role, self.admitted_slots())
            else:
                old.need(
                    state.get("Transient") == "yes"
                    and state.get("User") == unit_properties(self.base, role)["User"],
                    "foreign_inactive_unit",
                )
            self.command([TOOLS["systemctl"], "stop", self.units[role]])
            self.fault("services.stop." + role + ".effect")
            end = time.monotonic() + 5
            while self.state(role).get("LoadState") != "not-found":
                old.need(time.monotonic() < end, "transient_unit_not_collected")
                time.sleep(0.1)

    def stopped(self):
        return all(self.state(role).get("LoadState") == "not-found" for role in ROLES)

    def start(self, slot):
        old.need(self.closed() and old.load(self.active) == slot, "wrong_start_state")
        self.verify_slot(slot)
        old.need(
            (self.public / "nginx.conf").read_bytes() == nginx_config(self.base)
            and old.digest((self.public / "service.py").read_bytes())
            == self.config["scripts"]["service"],
            "service_configuration_drift",
        )
        self.command(self.nginx_test_command())
        self.anchor()
        self.command(
            [
                TOOLS["systemctl"],
                "kill",
                self.units["nginx"],
                "--kill-whom=main",
                "--signal=HUP",
            ]
        )
        self.fault("nginx.reload.effect")
        for role in ROLES:
            path, raw = self.entry_path(role, slot)
            publish(path, raw)
            state = self.state(role)
            if state.get("LoadState") == "not-found":
                self.command(transient_command(self.base, role, self.argv(role, slot)))
            self.assert_service(role, [slot])
            self.fault("services.start." + role + ".effect")
        first, second = [self.assert_service(role, [slot]) for role in ROLES]
        old.need(first["uids"][0] != second["uids"][0], "service_uids_not_distinct")

    def nginx_test_command(self):
        anchor = self.anchor()
        return [
            TOOLS["nsenter"],
            "--target",
            str(anchor["pid"]),
            "--mount",
            "--net",
            "--setgid",
            str(anchor["gids"][0]),
            "--setuid",
            str(anchor["uids"][0]),
            "--",
            TOOLS["nginx"],
            "-e",
            "stderr",
            "-t",
            "-p",
            str(self.public) + "/",
            "-c",
            str(self.public / "nginx.conf"),
        ]

    def ready(self, slot):
        end = time.monotonic() + 35
        while True:
            processes = {role: self.assert_service(role, [slot]) for role in ROLES}
            old.need(
                len({proc["uids"][0] for proc in processes.values()}) == 2,
                "service_uids_not_distinct",
            )
            report = self.http("/__fixture__/report")
            if report.get("dual_ready") is True:
                break
            old.need(time.monotonic() < end, "dual_service_readiness_failed")
            time.sleep(0.25)
        old.need(self.closed(), "nginx_entry_opened")
        for role, proc in processes.items():
            proof = report[role]["proof"]["body"]
            old.need(
                proof["pid"] == proc["pid"]
                and proof["uid"] == proc["uids"][0]
                and proof["role"] == role
                and proof["factory"] == FACTORIES[role]
                and proof["prefix"] == slot["environment"]["root"]
                and proof["slot_sha256"] == old.digest(old.canonical(slot) + b"\n")
                and proof["flags"] == slot["flags"]
                and proof["private_control_readable"] is False
                and proof["private_control_denial"] == "PermissionError"
                and proof["environment_writable"] is False
                and proof["environment"] == "test"
                and proof["production_ready_tested"] is False,
                "service_attestation_drift",
            )
        for name, expected in slot["assets"]["required"].items():
            old.need(
                report["assets"][name]["sha256"] == expected, "nginx_asset_bytes_drift"
            )
        old.write_new(
            self.root / "observations" / (str(time.time_ns()) + ".json"),
            {
                "processes": processes,
                "http": report,
                "slot_sha256": old.digest(old.canonical(slot) + b"\n"),
                "production_ready_tested": False,
                "release_gate_eligible": False,
            },
        )

    def snapshot(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import URL

        # Unix socket and database/user names are derived, never supplied as a URL.
        env = {key: value for key, value in os.environ.items() if key.startswith("PG")}
        for key in env:
            os.environ.pop(key)
        os.environ.update(
            PGPASSFILE=str(self.root / "empty-passfile"),
            PGSERVICEFILE=str(self.root / "empty-pgservice"),
        )
        engine = create_engine(
            URL.create(
                "postgresql+psycopg",
                username="fixture_admin",
                database="os_agent_restore_environment",
                query={"host": str(self.public / "socket")},
            )
        )
        try:
            with engine.connect() as db, db.begin():
                db.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                )
                identity = db.execute(
                    text(
                        "SELECT current_database(), current_user, inet_server_addr(), current_setting('cluster_name')"
                    )
                ).one()
                old.need(
                    tuple(identity)
                    == (
                        "os_agent_restore_environment",
                        "fixture_admin",
                        None,
                        self.tag,
                    ),
                    "database_fixture_identity_drift",
                )
                result = {
                    "revision": db.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar_one(),
                    "bindings": db.execute(
                        text("SELECT value FROM fixture_bindings")
                    ).scalar_one(),
                    "rows": {},
                }
                for table in (
                    "learning_events",
                    "learning_sessions",
                    "stage_attempts",
                    "question_attempts",
                ):
                    result["rows"][table] = dict(
                        db.execute(
                            text(
                                f"SELECT id, encode(sha256(convert_to(row_to_json(x)::text,'UTF8')),'hex') FROM {table} x ORDER BY id"
                            )
                        ).all()
                    )
                return result
        finally:
            engine.dispose()
            for key in tuple(os.environ):
                if key.startswith("PG"):
                    os.environ.pop(key)
            os.environ.update(env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("adopt", "rollback", "recover", "status"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--trust", type=Path, required=True)
    args = parser.parse_args()
    try:
        runtime = Runtime(args.root)
        executor = core.Executor(args.control, args.authorization, args.trust, runtime)
        if args.action == "status":
            runtime.guard(args.control)
            result = {
                "active_sha256": executor.active_sha(),
                "stopped": runtime.stopped(),
                "closed": runtime.closed(),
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
