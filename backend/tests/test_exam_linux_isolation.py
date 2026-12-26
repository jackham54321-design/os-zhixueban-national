"""Reject wrong cleanup inputs and container sources before any root subprocess."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.original_408 import (
    fixture_profiles,
    linux_pair_driver,
    linux_pg_tools,
    linux_stage_driver,
)


@pytest.mark.parametrize("kind", ["outside", "symlink", "wrong-name", "public-mode"])
def test_cleanup_rejects_wrong_input_before_subprocess(tmp_path, monkeypatch, kind):
    task = tmp_path / "task"
    private = task / "private"
    private.mkdir(parents=True)
    target = private / "os-agent-wheel-acceptance-linux-0123456789ab"
    target.mkdir(mode=0o700)
    monkeypatch.setattr(fixture_profiles, "linux_task_root", lambda p: task)
    monkeypatch.setattr(linux_stage_driver, "owned_linux_input", fixture_profiles.owned_linux_input)
    calls = []
    monkeypatch.setattr(linux_stage_driver.subprocess, "run", lambda *a, **k: calls.append(a))
    if kind == "outside":
        target = tmp_path / "outside"
    elif kind == "symlink":
        linked = private / "os-agent-wheel-acceptance-linux-abcdefabcdef"
        linked.symlink_to(target, target_is_directory=True)
        target = linked
    elif kind == "wrong-name":
        target = private / "unrelated"
    else:
        target.chmod(0o755)
    with pytest.raises(ValueError, match="not_owned_linux_input"):
        linux_stage_driver.stop_owned_fixtures(task, target)
    assert calls == []


def test_container_rejects_unrelated_source_before_docker(tmp_path, monkeypatch):
    task = tmp_path / "task"
    cluster = task / "private/os-agent-exam-pg-owned"
    cluster.mkdir(parents=True)
    monkeypatch.setattr(fixture_profiles, "linux_task_root", lambda p: task)
    monkeypatch.setattr(linux_pg_tools, "linux_task_root", lambda p: task)
    monkeypatch.setattr(linux_pg_tools, "owned_fixture_directory", lambda *a: cluster)
    monkeypatch.setattr(linux_pg_tools, "owned_linux_source", fixture_profiles.owned_linux_source)
    monkeypatch.setattr(linux_pg_tools, "ROOT", Path("/unrelated/checkout"))
    calls = []
    monkeypatch.setattr(linux_pg_tools, "call", lambda *a, **k: calls.append(a))
    with pytest.raises(ValueError, match="not_owned_linux_input"):
        linux_pg_tools.run("initdb", ["-D", str(cluster / "data")])
    assert calls == []
    assert not (cluster / "data").exists()


def test_installer_drains_both_large_output_pipes(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_stage_driver, "healthy", lambda: True)
    result = linux_stage_driver.guarded_command(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys;sys.stdout.write('x'*1048576);sys.stderr.write('y'*1048576)",
        ],
        {"PATH": "/usr/bin:/bin"},
        tmp_path,
    )
    assert result.returncode == 0
    assert len(result.stdout) == len(result.stderr) == 1048576


def test_pair_cleanup_continues_after_prepare_timeout(tmp_path, monkeypatch):
    task = tmp_path / "os-agent-acceptance-fixture"
    task.mkdir()
    cluster = task / "cluster"
    called = []

    def fake_run(command, **kwargs):
        called.append(command)
        if command[:2] == ["systemctl", "stop"] and command[2].endswith("prepare"):
            raise subprocess.TimeoutExpired(command, 50)
        output = "loaded\n" if "--property=LoadState" in command else "inactive\n"
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(linux_pair_driver, "run", fake_run)
    monkeypatch.setattr(
        linux_pair_driver, "helper", lambda *args: called.append(["fixture", args[-1]])
    )
    with pytest.raises(RuntimeError, match="pair_cleanup_incomplete"):
        linux_pair_driver.stop(task, tmp_path, cluster)
    stops = [c[2] for c in called if c[:2] == ["systemctl", "stop"]]
    assert [s.rsplit("-", 1)[1] for s in stops] == ["prepare", "runtime", "identity"]
    assert ["fixture", "stop"] in called
    receipt = json.loads((tmp_path / "pair-cleanup-receipt.json").read_text())
    assert receipt["failures"] and receipt["synthetic_token_revocation"] == "not_issued"


def test_pair_health_failure_stops_prepare_unit(monkeypatch):
    class HungProcess:
        returncode = None
        stopped = False

        def communicate(self, timeout):
            if not self.stopped:
                raise subprocess.TimeoutExpired("prepare", timeout)
            return "", ""

        def poll(self):
            return None

        def terminate(self):
            self.stopped = True

    process = HungProcess()
    called = []
    monkeypatch.setattr(linux_pair_driver.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(linux_pair_driver, "healthy", lambda: False)
    monkeypatch.setattr(linux_pair_driver, "run", lambda command, **k: called.append(command))
    with pytest.raises(RuntimeError, match="pair_prepare_health_or_time_guard"):
        linux_pair_driver.guarded_prepare(["prepared"], "owned-prepare")
    assert called == [["systemctl", "stop", "owned-prepare"]]
    assert process.stopped


@pytest.mark.parametrize(
    "kind", ["foreign-dump", "existing-dump", "duplicate-database", "clean-restore"]
)
def test_backup_tool_rejects_unscoped_or_destructive_args_before_docker(
    tmp_path, monkeypatch, kind
):
    cluster = tmp_path / "os-agent-exam-pg-owned"
    (cluster / "data").mkdir(parents=True)
    dump = cluster / "data" / ("acceptance-backup-" + "a" * 32 + ".pgcustom")
    args = [
        "-h",
        str(cluster / "socket"),
        "-p",
        "55436",
        "-U",
        "os_agent_fixture_admin",
        "-d",
        "os_agent_exam_fixture",
    ]
    tool = "pg_restore" if kind == "clean-restore" else "pg_dump"
    if kind in {"clean-restore", "existing-dump"}:
        dump.write_bytes(b"synthetic")
        dump.chmod(0o600)
    if kind == "clean-restore":
        args[7] = "os_agent_exam_restore_fixture"
    if kind == "foreign-dump":
        dump = tmp_path / dump.name
    args += (
        ["--exit-on-error", "--no-owner", "--no-acl", str(dump)]
        if tool == "pg_restore"
        else ["-Fc", "--no-owner", "--no-acl", "-f", str(dump)]
    )
    if kind == "clean-restore":
        args.insert(-1, "--clean")
    if kind == "duplicate-database":
        args.extend(["--dbname", "postgres"])
    calls = []
    monkeypatch.setattr(linux_pg_tools, "call", lambda *a, **k: calls.append(a))
    with pytest.raises(
        ValueError, match=r"not_(owned_fixture_dump|exact_fixture_backup_arguments)"
    ):
        linux_pg_tools.run(tool, args)
    assert calls == []
