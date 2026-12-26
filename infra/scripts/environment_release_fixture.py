"""Local-only lifecycle adapter. Lifecycle is a durable fixture; ASGI may be real.

It cannot control systemd/Nginx, reach production databases, install packages or
open the site. A production adapter still requires its own reviewed admission.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

import environment_program_release as controller
import school_final_program_release as old


class Runtime:
    def __init__(self, root):
        self.root = old.safe(Path(root), directory=True, private=True)
        old.need(
            self.root.name.startswith("kg-environment-executor-")
            and (self.root / "fixture-only").read_text()
            == "synthetic-environment-executor\n",
            "not_owned_environment_fixture",
        )
        self.config = old.load(self.root / "runtime.json")
        for name in ("empty-passfile", "empty-pgservice"):
            path = old.safe(self.root / name, directory=False, private=True)
            old.need(
                path.stat().st_size == 0, "fixture_credential_placeholder_not_empty"
            )
        for name in list(os.environ):
            if name.startswith("PG"):
                os.environ.pop(name)
        os.environ.update(
            PGPASSFILE=str(self.root / "empty-passfile"),
            PGSERVICEFILE=str(self.root / "empty-pgservice"),
            PGCONNECT_TIMEOUT="5",
        )
        self.active = self.root / "live/active.json"
        self.running = self.root / "live/running.json"
        self.expected_bindings = self.config["bindings"]
        self.target = {
            "fixture": True,
            "root": str(self.root),
            "adapter_sha256": old.digest(Path(__file__).read_bytes()),
            "runtime_profile_sha256": old.digest(
                (self.root / "runtime.json").read_bytes()
            ),
        }

    def now(self):
        return datetime.now(UTC)

    def guard(self, control):
        old.need(control.parent == self.root / "releases", "wrong_fixture_control")
        old.need(os.getuid() != 0, "fixture_must_not_be_root")

    def closed(self):
        return not (self.root / "public-open").exists()

    def fault(self, point):
        if os.environ.get("OS_AGENT_ENV_FIXTURE_CRASH_AT") == point:
            if os.environ.get("OS_AGENT_ENV_FIXTURE_SIGNAL") == "SIGKILL":
                os.kill(os.getpid(), signal.SIGKILL)
            os._exit(86)

    def verify_slot(self, slot):
        environment = slot["environment"]
        root = old.safe(Path(environment["root"]), directory=True)
        old.need(
            root.parent == self.root / "environments", "environment_outside_fixture"
        )
        if environment["kind"] == "installed-venv":
            old.need(
                environment
                == dict(
                    controller.environment_identity(root, expected=environment),
                    kind="installed-venv",
                ),
                "environment_tree_or_interpreter_drift",
            )
            expected_entries = {
                role: {"python": str(root / "bin/python"), "factory": factory}
                for role, factory in (
                    ("runtime", "os_agent_system.main:create_runtime_app"),
                    ("identity", "os_agent_system.main:create_identity_app"),
                )
            }
            old.need(slot["service_entries"] == expected_entries, "entrypoint_drift")
        else:
            old.need(
                environment["kind"] == "synthetic-tree"
                and self.config["database"]["kind"] == "synthetic-json"
                and old.inventory(root)["sha256"] == environment["tree_sha256"],
                "synthetic_environment_drift",
            )
        for name, item in slot["inputs"].items():
            path = old.safe(Path(item["path"]), directory=False, private=True)
            old.need(
                path.parent == self.root / "inputs"
                and name in {"wheel", "lock"}
                and old.digest(path.read_bytes()) == item["sha256"],
                "environment_input_drift",
            )
        old.need(set(slot["inputs"]) == {"wheel", "lock"}, "missing_environment_input")

    def verify_asset_union(self, slots):
        required = {}
        for slot in slots.values():
            assets = slot["assets"]
            old.need(Path(assets["root"]) == self.root / "assets", "asset_root_drift")
            for name, digest in assets["required"].items():
                old.need(
                    name not in required or required[name] == digest,
                    "asset_name_collision",
                )
                required[name] = digest
        for name, digest in required.items():
            old.need(
                name and not Path(name).is_absolute() and ".." not in Path(name).parts,
                "bad_asset_path",
            )
            old.need(
                old.digest(
                    old.safe(self.root / "assets" / name, directory=False).read_bytes()
                )
                == digest,
                "old_or_new_asset_missing",
            )

    def stop(self):
        old.need(self.closed(), "public_entry_not_closed")
        if self.running.exists():
            value = old.load(self.running)
            old.need(
                value["active_sha256"] in self.config["allowed_active_sha256"],
                "foreign_lifecycle",
            )
            parked = self.root / "stopped" / (uuid.uuid4().hex + ".json")
            os.rename(self.running, parked)
            old.sync_dir(self.running.parent)
            old.sync_dir(parked.parent)

    def stopped(self):
        return not self.running.exists()

    def start(self, slot):
        old.need(self.closed(), "public_entry_not_closed")
        expected = {"active_sha256": old.digest(old.canonical(slot) + b"\n")}
        old.need(old.load(self.active) == slot, "starting_wrong_environment")
        if self.running.exists():
            old.need(
                old.load(self.running) == expected, "unreconciled_running_environment"
            )
        else:
            old.write_new(self.running, expected)

    def snapshot(self):
        database = self.config["database"]
        if database["kind"] == "synthetic-json":
            return old.load(self.root / "database.json")
        old.need(database["kind"] == "owned-postgres", "unsupported_database")
        pg_root = old.safe(Path(database["root"]), directory=True, private=True)
        old.need(
            pg_root.name.startswith("kg-isolated-recovery-")
            and (pg_root / "fixture-only").read_text() == "synthetic-owned-postgres\n",
            "not_owned_postgres",
        )
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import URL

        engine = create_engine(
            URL.create(
                "postgresql+psycopg",
                username="fixture_admin",
                database="os_agent_restore_environment",
                query={"host": str(pg_root / "socket"), "port": str(database["port"])},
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
                    identity
                    == (
                        "os_agent_restore_environment",
                        "fixture_admin",
                        None,
                        "os-agent-environment-fixture",
                    ),
                    "fixture_database_identity_drift",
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
                                f"SELECT id, encode(sha256(convert_to(row_to_json(x)::text,'UTF8')),'hex') "
                                f"FROM {table} x ORDER BY id"
                            )
                        ).all()
                    )
                return result
        finally:
            engine.dispose()

    def ready(self, slot):
        old.need(not self.stopped(), "services_not_started")
        old.need(old.load(self.active) == slot, "ready_wrong_active_descriptor")
        if slot["environment"]["kind"] == "synthetic-tree":
            old.need(
                old.load(self.running)["active_sha256"]
                == old.digest(self.active.read_bytes()),
                "lifecycle_readiness_drift",
            )
            return
        probe = self.config["probe"]
        script = old.safe(Path(probe["script"]), directory=False)
        old.need(old.digest(script.read_bytes()) == probe["sha256"], "probe_drift")
        database = self.config["database"]
        pg_root = Path(database["root"])
        payload = {
            "root": str(pg_root),
            "main_sha256": probe["main_sha256"],
            "database_url": "postgresql+psycopg://os_agent_probe@/os_agent_restore_environment?host="
            + str(pg_root / "socket"),
        }
        result = subprocess.run(
            [slot["service_entries"]["runtime"]["python"], "-I", "-B", str(script)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
            env={
                "PATH": "/usr/bin:/bin",
                "PGPORT": str(database["port"]),
                "PGPASSFILE": str(self.root / "empty-passfile"),
                "PGSERVICEFILE": str(self.root / "empty-pgservice"),
            },
            timeout=45,
        )
        observation = json.loads(result.stdout)
        old.need(
            observation["ready"] == 200
            and observation["unauthorized"] == 401
            and observation["production_ready_tested"] is False,
            "installed_asgi_not_ready",
        )
        path = self.root / "observations" / (uuid.uuid4().hex + ".json")
        old.write_new(
            path, {"active_sha256": old.digest(self.active.read_bytes()), **observation}
        )
