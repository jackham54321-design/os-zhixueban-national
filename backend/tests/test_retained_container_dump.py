"""Local boundary/partial-failure tests; Docker replies are explicit doubles.

These do not prove Linux, Docker, real credentials, COS or production behavior.
Every test uses a new owned retained directory and leaves its evidence intact.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import socket
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "retained_dump_candidate", ROOT / "infra/scripts/retained_container_pg_dump.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Docker:
    def __init__(self, directory, credential):
        self.directory, self.credential = directory, credential
        self.calls = []
        self.name = None
        self.running = False
        self.exit_code = 0
        self.fail = None
        self.drift = None
        self.payload = b"PGDMPsynthetic-custom-dump"

    def database(self):
        item = {
            "Name": "/os-agent-postgres",
            "Id": "a" * 64,
            "Image": module.IMAGE,
            "State": {"Running": True, "Health": {"Status": "healthy"}},
            "NetworkSettings": {"Networks": {"os-agent-production_default": {}}},
        }
        if self.drift == "database-image":
            item["Image"] = "b" * 64
        if self.drift == "database-replaced" and self.name:
            item["Id"] = "b" * 64
        return item

    def client(self):
        item = {
            "Name": "/" + self.name,
            "Id": "c" * 64,
            "Image": module.IMAGE,
            "State": {"Running": self.running, "ExitCode": self.exit_code},
            "Config": {"Labels": {"kg.retained-backup": self.directory.name}},
            "HostConfig": {
                "NetworkMode": "container:" + "a" * 64,
                "ReadonlyRootfs": True,
                "AutoRemove": False,
            },
            "Mounts": [
                {
                    "Type": "bind",
                    "Source": str(self.credential),
                    "Destination": "/backup.pgpass",
                    "RW": False,
                },
                {
                    "Type": "bind",
                    "Source": str(self.directory / "readonly-image-data"),
                    "Destination": "/var/lib/postgresql/data",
                    "RW": False,
                },
            ],
        }
        if self.drift == "client-image":
            item["Image"] = "d" * 64
        if self.drift == "client-mount":
            item["Mounts"][0]["RW"] = True
        if self.drift == "client-label":
            item["Config"]["Labels"] = None
        if self.drift == "client-data-source":
            item["Mounts"][1]["Source"] = "/foreign"
        if self.drift == "client-data-writable":
            item["Mounts"][1]["RW"] = True
        if self.drift == "client-volume":
            item["Mounts"][1]["Type"] = "volume"
        return item

    def command(self, config, arguments, *, output=None, timeout=15):
        self.calls.append(copy.deepcopy(arguments))
        if arguments[:3] == ["container", "ls", "--all"]:
            if self.fail == "list":
                raise module.Refused("docker_command_failed")
            return (("c" * 64 + "\n") if self.name else "").encode()
        if arguments[:2] == ["inspect", "--type=container"]:
            if arguments[2] == "os-agent-postgres":
                return json.dumps([self.database()]).encode()
            if self.fail == "inspect":
                raise module.Refused("docker_command_failed")
            return json.dumps([self.client()]).encode()
        if arguments[0] == "run":
            self.name = next(
                value.split("=", 1)[1] for value in arguments if value.startswith("--name=")
            )
            output.write(self.payload)
            if self.fail == "run":
                self.running = True
                self.exit_code = 137
                raise module.Refused("docker_command_unavailable_or_timed_out")
            return None
        if arguments[0] == "stop":
            assert self.running and arguments[-1] == self.name
            self.running = False
            return self.name.encode()
        raise AssertionError(arguments)


@pytest.fixture
def fixture(monkeypatch):
    parent = Path.home() / ".codex/tmp"
    parent.mkdir(mode=0o700, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="kg-retained-client-", dir=parent))
    root.chmod(0o700)
    directory = root / "retained-123456abcdef"
    directory.mkdir(mode=0o700)
    credential_root = root / "credentials"
    credential = credential_root / "kg-retained-backup-123456abcdef.service/pgpass"
    credential.parent.mkdir(mode=0o700, parents=True)
    credential.write_text("127.0.0.1:5432:os_agent:os_agent_backup:synthetic-only\n")
    credential.chmod(0o600)
    docker = root / "docker"
    docker.write_text("synthetic executable, never invoked")
    docker.chmod(0o700)
    monkeypatch.setattr(module, "linux_root", lambda: None)
    monkeypatch.setattr(module, "OWNER", os.getuid())
    monkeypatch.setattr(
        module, "DIRECTORY", re.compile(re.escape(str(root)) + r"/retained-([a-f0-9]{12})")
    )
    monkeypatch.setattr(module, "CREDENTIAL_ROOT", credential_root)
    monkeypatch.setattr(module, "DOCKER", docker)
    monkeypatch.setenv("PGPASSFILE", str(credential))
    double = Docker(directory, credential)
    monkeypatch.setattr(module, "command", double.command)
    output = directory / "20261024T040000Z-12345678.pgcustom"
    arguments = [
        "--format=custom",
        "--no-owner",
        "--no-acl",
        "--file",
        str(output),
        module.DATABASE_URL,
    ]
    return directory, credential, output, arguments, double


def test_fresh_dump_is_exclusive_private_and_retains_client(fixture):
    directory, credential, output, arguments, double = fixture
    original_credential = credential.read_bytes()
    module.dump(arguments)
    assert output.read_bytes() == double.payload
    assert output.stat().st_mode & 0o777 == 0o600
    done = json.loads(next(directory.glob("*.client.done.json")).read_bytes())
    assert done["container_retained"] and done["client_stopped"]
    assert done["credential_contents_recorded"] is False
    assert credential.read_bytes() == original_credential
    assert "synthetic-only" not in "".join(path.read_text() for path in directory.glob("*.json"))
    run = next(call for call in double.calls if call[0] == "run")
    assert "--network=container:" + "a" * 64 in run
    assert "--pull=never" in run and "--read-only" in run
    assert not any(arg.startswith(("--rm", "--publish", "--volume")) for arg in run)
    assert not any("readonly" not in arg for arg in run if arg.startswith("--mount"))
    assert len([arg for arg in run if arg.startswith("--mount")]) == 2
    assert (directory / "readonly-image-data").stat().st_mode & 0o777 == 0o700
    assert list((directory / "readonly-image-data").iterdir()) == []
    assert not any(call[0] in {"rm", "pull", "restart"} for call in double.calls)
    with pytest.raises(module.Refused, match="already_exists"):
        module.dump(arguments)
    assert output.read_bytes() == double.payload


@pytest.mark.parametrize(
    "case", ["url", "traversal", "name", "credential", "permission", "symlink", "existing"]
)
def test_bad_boundary_is_rejected_before_docker(fixture, monkeypatch, case):
    directory, credential, output, arguments, double = fixture
    if case == "url":
        arguments[-1] = "postgresql://postgres@other/os_agent"
    elif case == "traversal":
        arguments[4] = str(directory / "../outside.pgcustom")
    elif case == "name":
        arguments[4] = str(directory / "not-a-backup.pgcustom")
    elif case == "credential":
        monkeypatch.setenv("PGPASSFILE", str(directory / "some-passfile"))
    elif case == "permission":
        directory.chmod(0o770)
    elif case == "symlink":
        credential.rename(credential.with_suffix(".original"))
        credential.symlink_to(credential.with_suffix(".original"))
    else:
        output.write_bytes(b"retained-original")
        output.chmod(0o600)
    with pytest.raises(module.Refused):
        module.dump(arguments)
    assert double.calls == []
    if case == "existing":
        assert output.read_bytes() == b"retained-original"


def test_timeout_stops_only_proven_owned_client_and_preserves_partial(fixture):
    directory, _credential, output, arguments, double = fixture
    double.fail = "run"
    with pytest.raises(module.Refused, match="timed_out"):
        module.dump(arguments)
    assert output.read_bytes() == double.payload
    assert not list(directory.glob("*.client.done.json"))
    assert (
        json.loads(next(directory.glob("*.client.stop.json")).read_bytes())["state"]
        == "verified_stopped"
    )
    assert [call for call in double.calls if call[0] == "stop"] == [
        ["stop", "--time=5", double.name]
    ]


@pytest.mark.parametrize(
    "drift",
    [
        "client-image",
        "client-mount",
        "client-label",
        "client-data-source",
        "client-data-writable",
        "client-volume",
    ],
)
def test_unknown_or_foreign_client_is_never_stopped(fixture, drift):
    directory, _credential, output, arguments, double = fixture
    double.fail, double.drift = "run", drift
    with pytest.raises(module.Refused):
        module.dump(arguments)
    assert output.exists()
    assert not list(directory.glob("*.client.done.json"))
    assert not list(directory.glob("*.client.stop.json"))
    assert not any(call[0] == "stop" for call in double.calls)


@pytest.mark.parametrize("failure", ["list", "inspect"])
def test_daemon_failure_never_becomes_stopped_success(fixture, failure):
    directory, _credential, output, arguments, double = fixture
    if failure == "list":
        # Preflight daemon failure: do not write the intent or output.
        double.fail = failure
        with pytest.raises(module.Refused):
            module.dump(arguments)
        assert not output.exists() and not list(directory.glob("*.client.*.json"))
    else:
        double.fail = "inspect"
        with pytest.raises(module.Refused):
            module.dump(arguments)
        assert output.exists() and not list(directory.glob("*.client.stop.json"))


@pytest.mark.parametrize("drift", ["database-image", "database-replaced"])
def test_database_identity_drift_does_not_emit_done(fixture, drift):
    directory, _credential, _output, arguments, double = fixture
    double.drift = drift
    with pytest.raises(module.Refused):
        module.dump(arguments)
    assert not list(directory.glob("*.client.done.json"))


def test_invalid_dump_keeps_output_and_intent_without_success(fixture):
    directory, _credential, output, arguments, double = fixture
    double.payload = b"not a custom dump"
    with pytest.raises(module.Refused, match="invalid_or_empty"):
        module.dump(arguments)
    assert output.read_bytes() == double.payload
    assert list(directory.glob("*.client.intent.json"))
    assert not list(directory.glob("*.client.done.json"))


def test_execstoppost_is_idempotent_after_success_and_never_repeats_dump(fixture):
    directory, _credential, _output, arguments, double = fixture
    module.dump(arguments)
    module.stop_owned(directory)
    assert sum(call[0] == "run" for call in double.calls) == 1
    assert not any(call[0] == "stop" for call in double.calls)


def test_slow_owned_stop_sequence_fits_service_stop_budget(fixture, monkeypatch):
    directory, _credential, _output, arguments, double = fixture
    double.fail = "run"
    with pytest.raises(module.Refused):
        module.dump(arguments)
    # Recreate the retained client's running state without replaying its dump.
    double.running = True
    next(directory.glob("*.client.stop.json")).rename(directory / "prior-stop-receipt.json")
    budgets = []

    def slow(config, args, *, output=None, timeout=15):
        budgets.append(timeout)
        return double.command(config, args, output=output, timeout=timeout)

    monkeypatch.setattr(module, "command", slow)
    module.stop_owned(directory)
    assert budgets == [15, 15, 12, 15]
    plan = module.service_plan("school-final-env-local-candidate", "012345abcdef")
    timeout = next(arg for arg in plan["argv"] if arg.startswith("--property=TimeoutStopSec="))
    assert int(timeout.rsplit("=", 1)[1]) >= sum(budgets) + 20
    assert double.running is False


def test_docker_command_drops_inherited_secrets_and_masks_error(monkeypatch):
    captured = {}

    def fail(args, **kwargs):
        captured.update(kwargs)
        assert "--host=unix:///var/run/docker.sock" in args
        return subprocess.CompletedProcess(args, 1, b"", b"synthetic-private-daemon-output")

    monkeypatch.setenv("PGPASSWORD", "synthetic-private-password")
    monkeypatch.setenv("DOCKER_HOST", "tcp://untrusted.invalid:2375")
    monkeypatch.setattr(module.subprocess, "run", fail)
    with pytest.raises(module.Refused, match=r"^docker_command_failed$"):
        module.command(Path("/unused-config"), ["inspect", "unused"])
    assert captured["env"] == {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def test_service_plan_binds_stop_hook_credentials_and_persistent_directory():
    plan = module.service_plan("school-final-env-local-candidate", "012345abcdef")
    command = plan["argv"]
    assert plan["decision"] == "pending" and plan["executed"] is False
    assert "--property=Type=oneshot" in command
    assert "--property=TimeoutStartSec=300" in command
    assert "--property=ReadWritePaths=/var/backups/os-agent/retained-012345abcdef" in command
    assert any(
        value.startswith("--property=ExecStopPost=")
        and value.endswith(" --stop-owned /var/backups/os-agent/retained-012345abcdef")
        for value in command
    )
    assert "PGPASSFILE=/run/credentials/kg-retained-backup-012345abcdef.service/pgpass" in command
    assert sum(value.startswith("--property=LoadCredential=") for value in command) == 5
    assert "-i" in command and "run-retained" in command
    for release, tag in [("../other", "012345abcdef"), ("school-final-env-local-candidate", "bad")]:
        with pytest.raises(module.Refused, match="invalid_service_plan_scope"):
            module.service_plan(release, tag)


def test_real_pg17_backup_bridge_roundtrip_preserves_old_and_new_answers(fixture, monkeypatch):
    """Real PG/dump/restore; only Docker transport/root metadata use doubles."""
    from scripts.prelaunch.isolated_recovery import rows_cut
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import URL
    from sqlalchemy.orm import Session

    from os_agent_system.core.config import (
        EXPECTED_ALEMBIC_REVISION,
        EXPECTED_PRODUCTION_DATABASE_CLUSTER,
    )
    from os_agent_system.core.database import Base
    from os_agent_system.modules import models as domain_models  # noqa: F401
    from os_agent_system.modules.content.models import User
    from os_agent_system.modules.learning.models import LearningEvent
    from os_agent_system.modules.operations import backup
    from os_agent_system.modules.operations.restore import RestoreConfig, run_restore_check

    directory, _credential, _output, _arguments, double = fixture
    root = directory.parent
    binary = Path("/opt/homebrew/opt/postgresql@17/bin")
    assert binary.is_dir(), "this local integration requires the already installed PG17"
    (root / "socket").mkdir(mode=0o700)
    (root / "mounted").mkdir(mode=0o700)
    with socket.socket() as binding:
        binding.bind(("127.0.0.1", 0))
        port = binding.getsockname()[1]
    environment = {
        "PATH": "/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
        "PGPASSFILE": "/dev/null",
        "PGSERVICEFILE": "/dev/null",
        "PGCONNECT_TIMEOUT": "5",
    }

    def run(arguments, **kwargs):
        return subprocess.run(
            list(map(str, arguments)),
            env=environment,
            check=True,
            stderr=subprocess.PIPE,
            timeout=90,
            **kwargs,
        )

    def engine(database, role="fixture_admin", *, autocommit=False):
        return create_engine(
            URL.create(
                "postgresql+psycopg", username=role, host="127.0.0.1", port=port, database=database
            ),
            isolation_level="AUTOCOMMIT" if autocommit else "READ COMMITTED",
        )

    started = False
    engines = []
    try:
        run(
            [
                binary / "initdb",
                "-D",
                root / "data",
                "--username=fixture_admin",
                "--auth=trust",
                "--no-locale",
                "-E",
                "UTF8",
            ],
            stdout=subprocess.PIPE,
        )
        run(
            [
                binary / "pg_ctl",
                "-D",
                root / "data",
                "-l",
                root / "server.log",
                "-o",
                f"-c listen_addresses=127.0.0.1 -c port={port} -c unix_socket_permissions=0700 "
                f"-c cluster_name={EXPECTED_PRODUCTION_DATABASE_CLUSTER} -k {root / 'socket'}",
                "-w",
                "start",
            ],
            stdout=subprocess.PIPE,
        )
        started = True
        admin = engine("postgres", autocommit=True)
        engines.append(admin)
        with admin.connect() as db:
            db.execute(text("CREATE ROLE os_agent_backup LOGIN"))
            db.execute(text("CREATE ROLE os_agent_restore LOGIN"))
            db.execute(text("CREATE DATABASE os_agent TEMPLATE template0"))
            db.execute(
                text(
                    "CREATE DATABASE os_agent_restore_bridge "
                    "OWNER os_agent_restore TEMPLATE template0"
                )
            )
        source = engine("os_agent")
        engines.append(source)
        Base.metadata.create_all(source)
        with source.begin() as db:
            db.execute(text("CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)"))
            db.execute(
                text("INSERT INTO alembic_version VALUES (:revision)"),
                {"revision": EXPECTED_ALEMBIC_REVISION},
            )
            db.execute(text("GRANT SELECT ON ALL TABLES IN SCHEMA public TO os_agent_backup"))
            db.execute(text("GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO os_agent_backup"))
        with Session(source) as session, session.begin():
            session.add(User(id="synthetic-bridge-user", display_name="Synthetic only"))
            session.flush()
            for path in ("beginner", "408", "school-final"):
                session.add(
                    LearningEvent(
                        user_id="synthetic-bridge-user",
                        event_type="synthetic-answer",
                        payload={"path": path, "answer": "preserve this original answer"},
                    )
                )
        tables = (*sorted(Base.metadata.tables), "alembic_version")
        with source.connect() as db:
            before = rows_cut(db, tables)
        database_url = f"postgresql://os_agent_backup@127.0.0.1:{port}/os_agent"
        monkeypatch.setattr(module, "DATABASE_URL", database_url)
        original_command = double.command

        def transport(config, arguments, *, output=None, timeout=15):
            if arguments[0] != "run":
                return original_command(config, arguments, output=output, timeout=timeout)
            double.calls.append(copy.deepcopy(arguments))
            double.name = next(
                value.split("=", 1)[1] for value in arguments if value.startswith("--name=")
            )
            # The actual client uses this new fixture's exact endpoint and role.
            run(
                [
                    binary / "pg_dump",
                    "--format=custom",
                    "--no-owner",
                    "--no-acl",
                    "--no-password",
                    database_url,
                ],
                stdout=output,
            )

        monkeypatch.setattr(module, "command", transport)

        def connected_dump(config, path):
            module.dump(
                [
                    "--format=custom",
                    "--no-owner",
                    "--no-acl",
                    "--file",
                    str(path),
                    config.database_url,
                ]
            )

        monkeypatch.setattr(backup, "_run_pg_dump", connected_dump)
        receipt = backup.run_backup(
            backup.BackupConfig(
                database_url=database_url,
                bucket="synthetic-mounted-only",
                region="ap-shanghai",
                role_name="synthetic-unused",
                object_prefix="os-agent/postgresql",
                runtime_directory=directory,
                pg_dump_path=module.DOCKER,
                storage_backend="mounted_filesystem",
                target_directory=root / "mounted",
                require_distinct_device=False,
            ),
            retain_local=True,
        )
        assert receipt["local_retention"]["retained"] is True
        assert receipt["database"]["current_user"] == "os_agent_backup"
        assert receipt["readback"]["dump"]["verified"] is True
        dump_path = Path(receipt["local_retention"]["dump"]["path"])
        manifest = Path(receipt["local_retention"]["manifest"]["path"])
        target_url = f"postgresql://os_agent_restore@127.0.0.1:{port}/os_agent_restore_bridge"
        restored = run_restore_check(
            RestoreConfig(
                target_database_url=target_url,
                dump_path=dump_path,
                manifest_path=manifest,
                pg_restore_path=binary / "pg_restore",
            )
        )
        assert restored["status"] == "isolated_database_restored"
        assert restored["release_gate_eligible"] is False
        clone = engine("os_agent_restore_bridge", "os_agent_restore")
        engines.append(clone)
        with clone.connect() as db:
            assert rows_cut(db, tables) == before
        with Session(source) as session, session.begin():
            session.add(
                LearningEvent(
                    user_id="synthetic-bridge-user",
                    event_type="synthetic-new-answer",
                    payload={"answer": "preserve the post-backup answer"},
                )
            )
        module.stop_owned(directory)
        with source.connect() as db:
            assert db.execute(text("SELECT count(*) FROM learning_events")).scalar_one() == 4
        assert dump_path.is_file() and manifest.is_file()
        assert len(list(directory.glob("*.client.done.json"))) == 1
        evidence = {
            "production_accessed": False,
            "docker_transport": "double",
            "platform_and_root_metadata": "double",
            "postgres_major": 17,
            "real_dump_restore": True,
            "all_tables_identical": len(tables),
            "old_synthetic_answers": 3,
            "post_backup_synthetic_answers_retained": 1,
            "real_cos_tested": False,
            "linux_tested": False,
            "release_gate_eligible": False,
            "root": str(root),
        }
        (root / "real-bridge-evidence.json").write_text(json.dumps(evidence, indent=2))
    finally:
        for item in engines:
            item.dispose()
        if started:
            run(
                [binary / "pg_ctl", "-D", root / "data", "-m", "fast", "-w", "stop"],
                stdout=subprocess.PIPE,
            )
            assert not (root / "data/postmaster.pid").exists()
            evidence_path = root / "real-bridge-evidence.json"
            if evidence_path.is_file():
                evidence = json.loads(evidence_path.read_text())
                evidence["postgres_stopped"] = True
                evidence_path.write_text(json.dumps(evidence, indent=2))
