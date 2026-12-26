#!/usr/bin/python3.12 -I
"""Fresh pg_dump adapter for one explicitly approved retained production backup.

This local candidate is not installed or admitted for production execution.
The scheduled backup helpers are deliberately unchanged. The container and any
partial dump are retained; this helper has no remove, pull, restart or retry path.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from pathlib import Path

DOCKER = Path("/usr/bin/docker")
IMAGE = "sha256:d2ef61f42ef767baa5a1475393303cc235bcd92febd9d7014eddb48b41f3bad0"
DATABASE_URL = "postgresql://os_agent_backup@127.0.0.1:5432/os_agent"
DIRECTORY = re.compile(r"/var/backups/os-agent/retained-([0-9a-f]{12})")
BACKUP_ID = re.compile(r"20[0-9]{6}T[0-9]{6}Z-[0-9a-f]{8}")
CREDENTIAL_ROOT = Path("/run/credentials")
OWNER = 0


class Refused(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise Refused(code)


def linux_root():
    require(
        sys.platform == "linux"
        and os.geteuid() == 0
        and platform.node() == "VM-0-7-opencloudos",
        "approved_linux_host_root_required",
    )


def protected(path, *, directory=False, private=False):
    """Validate every component before root opens a path or gives it to Docker."""
    require(path.is_absolute(), "absolute_path_required")
    require(path == path.resolve(strict=True), "noncanonical_or_linked_path")
    for part in (path, *path.parents):
        metadata = part.lstat()
        require(
            not stat.S_ISLNK(metadata.st_mode)
            and metadata.st_uid in {0, OWNER}
            and not metadata.st_mode & 0o022,
            "unprotected_path",
        )
    metadata = path.lstat()
    require(
        (stat.S_ISDIR if directory else stat.S_ISREG)(metadata.st_mode),
        "wrong_path_type",
    )
    if private:
        require(not metadata.st_mode & 0o077, "private_path_required")
    return path


def write_new(path, payload):
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "wb") as output:
        output.write(json.dumps(payload, sort_keys=True).encode() + b"\n")
        output.flush()
        os.fsync(output.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def command(config, arguments, *, output=None, timeout=15):
    # No Docker context, remote daemon, login config, inherited proxy, PG or
    # application variables. In particular, never serialize a CalledProcessError
    # containing daemon output or passfile data to the caller.
    try:
        result = subprocess.run(
            [
                str(DOCKER),
                "--host=unix:///var/run/docker.sock",
                "--config=" + str(config),
                *arguments,
            ],
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            check=False,
            stdout=output if output is not None else subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            umask=0o077,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused("docker_command_unavailable_or_timed_out") from error
    require(result.returncode == 0, "docker_command_failed")
    return result.stdout


def inspect_database(config):
    raw = command(config, ["inspect", "--type=container", "os-agent-postgres"])
    try:
        rows = json.loads(raw)
        require(isinstance(rows, list) and len(rows) == 1, "database_inspect_shape")
        item = rows[0]
        require(
            item["Name"] == "/os-agent-postgres"
            and re.fullmatch(r"[0-9a-f]{64}", item["Id"])
            and item["Image"] == IMAGE
            and item["State"]["Running"] is True
            and item["State"]["Health"]["Status"] == "healthy"
            and "os-agent-production_default" in item["NetworkSettings"]["Networks"],
            "production_database_container_drift",
        )
        return item["Id"]
    except (KeyError, TypeError, ValueError) as error:
        raise Refused("database_inspect_invalid") from error


def client_arguments(directory, credential, database_id, name):
    # Joining the exact database container's network namespace preserves the
    # passfile's 127.0.0.1 endpoint; no credential copy or rewrite is necessary.
    # pg_dump goes to stdout and the host writes an O_EXCL/0600 file. The client
    # receives no writable host directory, shell, published port or host Docker
    # socket, and the stopped container is retained (there is no --rm).
    return [
        "run",
        "--name=" + name,
        "--pull=never",
        "--network=container:" + database_id,
        "--read-only",
        "--user=0:0",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--pids-limit=64",
        "--memory=256m",
        "--cpus=0.50",
        "--label=kg.retained-backup=" + directory.name,
        "--mount=type=bind,source="
        + str(credential)
        + ",target=/backup.pgpass,readonly",
        # The pinned image declares a data VOLUME. Override it explicitly so
        # Docker cannot silently create a writable anonymous volume for a client.
        "--mount=type=bind,source="
        + str(directory / "readonly-image-data")
        + ",target=/var/lib/postgresql/data,readonly",
        "--env=PGPASSFILE=/backup.pgpass",
        "--env=PGSERVICEFILE=/dev/null",
        "--env=PGCONNECT_TIMEOUT=5",
        "--entrypoint=pg_dump",
        IMAGE,
        "--format=custom",
        "--no-owner",
        "--no-acl",
        "--no-password",
        DATABASE_URL,
    ]


def inspect_client(config, name, database_id, credential, directory):
    raw = command(config, ["inspect", "--type=container", name])
    try:
        rows = json.loads(raw)
        require(isinstance(rows, list) and len(rows) == 1, "client_inspect_shape")
        item = rows[0]
        mounts = item["Mounts"]
        empty = protected(
            directory / "readonly-image-data", directory=True, private=True
        )
        require(not any(empty.iterdir()), "image_data_directory_not_empty")
        expected_mounts = {
            "/backup.pgpass": str(credential),
            "/var/lib/postgresql/data": str(empty),
        }
        require(
            item["Name"] == "/" + name
            and item["Image"] == IMAGE
            and re.fullmatch(r"[0-9a-f]{64}", item["Id"])
            and item["Config"]["Labels"]["kg.retained-backup"] == directory.name
            and item["HostConfig"]["NetworkMode"] == "container:" + database_id
            and item["HostConfig"]["ReadonlyRootfs"] is True
            and item["HostConfig"]["AutoRemove"] is False
            and len(mounts) == 2
            and {mount["Destination"] for mount in mounts} == set(expected_mounts)
            and all(
                mount["Type"] == "bind"
                and mount["Source"] == expected_mounts[mount["Destination"]]
                and mount["RW"] is False
                for mount in mounts
            ),
            "client_completion_not_proven",
        )
        return item
    except (KeyError, TypeError, ValueError) as error:
        raise Refused("client_inspect_invalid") from error


def credential_for(tag):
    return CREDENTIAL_ROOT / f"kg-retained-backup-{tag}.service/pgpass"


def service_plan(release_id, tag):
    """Reviewable transient-unit argv only; this function never dispatches it."""
    require(
        re.fullmatch(r"school-final-env-[a-z0-9-]{6,64}", release_id)
        and re.fullmatch(r"[a-f0-9]{12}", tag),
        "invalid_service_plan_scope",
    )
    root = Path("/www/os-agent-system/.environment-releases") / release_id
    directory = Path("/var/backups/os-agent") / ("retained-" + tag)
    helper = root / "private/inputs/retained_container_pg_dump.py"
    python = root / "private/controller-env/bin/python"
    unit = "kg-retained-backup-" + tag + ".service"
    credential = Path("/run/credentials") / unit
    properties = {
        "Type": "oneshot",
        "User": "root",
        "UMask": "0077",
        "WorkingDirectory": str(directory),
        "TimeoutStartSec": "300",
        "TimeoutStopSec": "80",
        "KillMode": "control-group",
        "MemoryMax": "384M",
        "CPUQuota": "35%",
        "NoNewPrivileges": "yes",
        "PrivateTmp": "yes",
        "ProtectHome": "yes",
        "ProtectSystem": "strict",
        "ReadWritePaths": str(directory),
        "ExecStopPost": str(helper) + " --stop-owned " + str(directory),
    }
    credentials = {
        "pgpass": "backup_pgpass",
        "writer_id": "cos_backup_writer_secret_id",
        "writer_key": "cos_backup_writer_secret_key",
        "reader_id": "cos_backup_reader_secret_id",
        "reader_key": "cos_backup_reader_secret_key",
    }
    environment = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PGSERVICEFILE": "/dev/null",
        "PGCONNECT_TIMEOUT": "5",
        "PGPASSFILE": str(credential / "pgpass"),
        "OS_AGENT_BACKUP_DATABASE_URL": DATABASE_URL,
        "OS_AGENT_BACKUP_STORAGE_BACKEND": "cos_credential_file",
        "OS_AGENT_BACKUP_COS_BUCKET": "os-agent-backup-1407321759",
        "OS_AGENT_BACKUP_COS_REGION": "ap-shanghai",
        "OS_AGENT_BACKUP_COS_PREFIX": "os-agent/postgresql",
        "OS_AGENT_BACKUP_COS_WRITER_SECRET_ID_FILE": str(credential / "writer_id"),
        "OS_AGENT_BACKUP_COS_WRITER_SECRET_KEY_FILE": str(credential / "writer_key"),
        "OS_AGENT_BACKUP_COS_READER_SECRET_ID_FILE": str(credential / "reader_id"),
        "OS_AGENT_BACKUP_COS_READER_SECRET_KEY_FILE": str(credential / "reader_key"),
        "OS_AGENT_BACKUP_RUNTIME_DIRECTORY": str(directory),
        "OS_AGENT_BACKUP_PG_DUMP": str(helper),
    }
    return {
        "schema": "retained-backup-service-plan-v1",
        "decision": "pending",
        "executed": False,
        "target_hostname": "VM-0-7-opencloudos",
        "prerequisites": [
            "explicit current maintenance/COS upload approval",
            "independent review of this new sensitive helper",
            "root-protected final controller environment and helper byte identities",
            "fresh root-owned 0700 empty persistent output directory",
            "existing backup/readback credential metadata and COS region verified",
            "write barrier and final database cut recorded before backup",
        ],
        "argv": [
            "/usr/bin/systemd-run",
            "--quiet",
            "--collect",
            "--unit=" + unit,
            *[f"--property={key}={value}" for key, value in properties.items()],
            *[
                f"--property=LoadCredential={key}:/etc/os-agent/credentials/{value}"
                for key, value in credentials.items()
            ],
            "/usr/bin/env",
            "-i",
            *[f"{key}={value}" for key, value in environment.items()],
            str(python),
            "-I",
            "-B",
            "-m",
            "os_agent_system.modules.operations.backup",
            "run-retained",
            "--output-directory",
            str(directory),
        ],
    }


def stop_owned(directory):
    """ExecStopPost entry: stop only an exactly proven client, never remove it."""
    linux_root()
    match = DIRECTORY.fullmatch(str(directory))
    require(match is not None, "outside_retained_backup_root")
    protected(directory, directory=True, private=True)
    intents = list(directory.glob("*.client.intent.json"))
    require(len(intents) <= 1, "multiple_client_intents")
    if not intents:
        return
    intent_path = protected(intents[0], private=True)
    try:
        intent = json.loads(intent_path.read_bytes())
        backup_id = intent_path.name.removesuffix(".client.intent.json")
        name = "kg-retained-dump-" + match[1] + "-" + backup_id.lower()
        require(
            BACKUP_ID.fullmatch(backup_id)
            and intent["schema"] == "retained-container-dump-intent-v1"
            and intent["container"] == name
            and intent["image"] == IMAGE
            and intent["output"] == backup_id + ".pgcustom"
            and re.fullmatch(r"[0-9a-f]{64}", intent["database_container_id"]),
            "client_intent_drift",
        )
        config = protected(directory / "docker-cli", directory=True, private=True)
        credential = credential_for(match[1])
        # An unavailable daemon/inspect error is not proof of absence.
        existing = command(
            config,
            ["container", "ls", "--all", "--quiet", "--filter", "name=^/" + name + "$"],
        )
        if not existing.strip():
            result = {"container": name, "state": "verified_absent"}
        else:
            item = inspect_client(
                config, name, intent["database_container_id"], credential, directory
            )
            if item["State"]["Running"] is True:
                command(config, ["stop", "--time=5", name], timeout=12)
            item = inspect_client(
                config, name, intent["database_container_id"], credential, directory
            )
            require(item["State"]["Running"] is False, "client_still_running")
            result = {
                "container": name,
                "container_id": item["Id"],
                "state": "verified_stopped",
            }
        receipt = directory / (backup_id + ".client.stop.json")
        if receipt.exists():
            require(
                json.loads(protected(receipt, private=True).read_bytes()) == result,
                "stop_receipt_drift",
            )
        else:
            write_new(receipt, result)
    except (KeyError, TypeError, ValueError) as error:
        raise Refused("client_stop_input_invalid") from error


def dump(arguments):
    linux_root()
    require(
        len(arguments) == 6
        and arguments[:4] == ["--format=custom", "--no-owner", "--no-acl", "--file"]
        and arguments[5] == DATABASE_URL,
        "unexpected_dump_arguments",
    )
    output = Path(arguments[4])
    match = DIRECTORY.fullmatch(str(output.parent))
    require(match is not None, "outside_retained_backup_root")
    require(
        output.suffix == ".pgcustom" and BACKUP_ID.fullmatch(output.stem),
        "invalid_backup_filename",
    )
    directory = protected(output.parent, directory=True, private=True)
    tag = match[1]
    credential = Path(os.environ.get("PGPASSFILE", ""))
    require(
        credential == credential_for(tag),
        "credential_outside_approved_service",
    )
    protected(credential, private=True)
    require(credential.stat().st_size > 0, "empty_backup_credential")
    protected(DOCKER)
    require(os.access(DOCKER, os.X_OK), "docker_not_executable")
    intent = directory / (output.stem + ".client.intent.json")
    require(
        not output.exists() and not output.is_symlink() and not intent.exists(),
        "dump_or_intent_already_exists",
    )
    config = directory / "docker-cli"
    # A fresh directory prevents inheriting ~/.docker/config.json or contexts.
    config.mkdir(mode=0o700)
    (directory / "readonly-image-data").mkdir(mode=0o700)
    database_id = inspect_database(config)
    name = "kg-retained-dump-" + tag + "-" + output.stem.lower()
    prior = command(
        config,
        ["container", "ls", "--all", "--quiet", "--filter", "name=^/" + name + "$"],
    )
    require(not prior.strip(), "retained_client_name_already_exists")
    write_new(
        intent,
        {
            "schema": "retained-container-dump-intent-v1",
            "container": name,
            "database_container_id": database_id,
            "image": IMAGE,
            "output": output.name,
            "credential_contents_recorded": False,
            "automatic_remove": False,
        },
    )
    descriptor = os.open(
        output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    try:
        with os.fdopen(descriptor, "wb") as target:
            command(
                config,
                client_arguments(directory, credential, database_id, name),
                output=target,
                timeout=180,
            )
            target.flush()
            os.fsync(target.fileno())
    finally:
        # SIGKILL cannot run finally; the approved parent unit must invoke this
        # same entry using ExecStopPost=... --stop-owned <directory> as well.
        stop_owned(directory)
    require(
        inspect_database(config) == database_id,
        "database_container_replaced_during_dump",
    )
    client = inspect_client(config, name, database_id, credential, directory)
    require(
        client["State"]["Running"] is False and client["State"]["ExitCode"] == 0,
        "dump_client_failed",
    )
    protected(output, private=True)
    with output.open("rb") as source:
        require(source.read(5) == b"PGDMP", "invalid_or_empty_custom_dump")
        source.seek(0)
        hashed = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            hashed.update(chunk)
        digest = hashed.hexdigest()
    write_new(
        directory / (output.stem + ".client.done.json"),
        {
            "schema": "retained-container-dump-done-v1",
            "container": name,
            "container_id": client["Id"],
            "database_container_id": database_id,
            "image": IMAGE,
            "output": output.name,
            "size_bytes": output.stat().st_size,
            "sha256": digest,
            "client_stopped": True,
            "container_retained": True,
            "credential_contents_recorded": False,
        },
    )


def main():
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--service-plan":
            print(json.dumps(service_plan(*sys.argv[2:]), indent=2))
        elif len(sys.argv) == 3 and sys.argv[1] == "--stop-owned":
            protected(DOCKER)
            stop_owned(Path(sys.argv[2]))
        else:
            dump(sys.argv[1:])
    except (Refused, OSError) as error:
        # Do not print arbitrary paths, subprocess output, command args or the
        # environment on a production credential-bearing boundary.
        code = str(error) if isinstance(error, Refused) else "local_io_failed"
        print("retained_dump_refused=" + code, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
