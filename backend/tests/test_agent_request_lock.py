from __future__ import annotations

import errno
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from os_agent_system.modules.qa.agent_request_lock import (
    AgentRequestLocks,
    AgentWorkAbsent,
    AgentWorkBusy,
    AgentWorkUnavailable,
)


def test_live_work_blocks_same_owner_across_instances_but_keeps_other_work_independent(tmp_path):
    root = tmp_path.resolve()
    first = AgentRequestLocks(root)
    second = AgentRequestLocks(root)
    with first.hold("a" * 64, "answer"):
        with pytest.raises(AgentWorkBusy), second.hold("a" * 64, "answer"):
            pytest.fail("duplicate work was admitted")
        with second.hold("b" * 64, "answer"), second.hold("a" * 64, "memory"):
            pass
    for _ in range(20):
        with first.hold("a" * 64, "answer"):
            pass
    files = list((root / "request-locks.v1").iterdir())
    assert len(files) == 3 and all(p.stat().st_size == 0 for p in files)
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in files)
    assert (root / "request-locks.v1").stat().st_mode & 0o777 == 0o700


def test_exception_releases_work_without_removing_or_replacing_lock_file(tmp_path):
    locks = AgentRequestLocks(tmp_path.resolve())
    with pytest.raises(ValueError, match="synthetic failure"), locks.hold("a" * 64, "answer"):
        before = next((tmp_path / "request-locks.v1").iterdir()).stat().st_ino
        raise ValueError("synthetic failure")
    with locks.hold("a" * 64, "answer"):
        assert next((tmp_path / "request-locks.v1").iterdir()).stat().st_ino == before


def test_dispatch_gate_is_per_owner_bounded_and_release_is_idempotent(tmp_path):
    locks = AgentRequestLocks(tmp_path.resolve())
    first = locks.acquire_dispatch("a" * 64)
    other = locks.acquire_dispatch("b" * 64, timeout=0.05)
    try:
        with pytest.raises(AgentWorkUnavailable, match="dispatch_busy"):
            locks.acquire_dispatch("a" * 64, timeout=0.05)
    finally:
        other.release()
        first.release()
        first.release()
    recovered = locks.acquire_dispatch("a" * 64, timeout=0.05)
    recovered.release()


def test_existing_dispatch_does_not_create_files_and_fails_closed_on_unsafe_or_busy(tmp_path):
    root = tmp_path.resolve()
    locks = AgentRequestLocks(root)
    with pytest.raises(AgentWorkAbsent):
        locks.acquire_dispatch("a" * 64, existing_only=True)
    assert not (root / "request-locks.v1").exists()
    active = locks.acquire_dispatch("a" * 64)
    directory = root / "request-locks.v1"
    try:
        with pytest.raises(AgentWorkAbsent):
            locks.acquire_dispatch("b" * 64, existing_only=True)
        assert len(list(directory.iterdir())) == 1
        with pytest.raises(AgentWorkUnavailable, match="dispatch_busy"):
            locks.acquire_dispatch("a" * 64, timeout=0.05, existing_only=True)
    finally:
        active.release()
    existing = next(directory.iterdir())
    existing.chmod(0o640)
    with pytest.raises(AgentWorkUnavailable) as error:
        locks.acquire_dispatch("a" * 64, existing_only=True)
    assert type(error.value) is AgentWorkUnavailable


@pytest.mark.parametrize("error_number", [errno.ENOENT, errno.EIO])
def test_existing_dispatch_fstat_error_closes_fd_and_is_not_absence(
    tmp_path, monkeypatch, error_number
):
    locks = AgentRequestLocks(tmp_path.resolve())
    lease = locks.acquire_dispatch("a" * 64)
    lease.release()
    real_open, real_fstat = os.open, os.fstat
    opened = []

    def record_open(path, flags, mode=0o777, **kwargs):
        fd = real_open(path, flags, mode, **kwargs)
        if str(path).endswith(".lock"):
            opened.append(fd)
        return fd

    def fail_fstat(fd):
        if fd in opened:
            raise OSError(error_number, "synthetic fstat failure")
        return real_fstat(fd)

    monkeypatch.setattr(os, "open", record_open)
    monkeypatch.setattr(os, "fstat", fail_fstat)
    with pytest.raises(AgentWorkUnavailable) as error:
        locks.acquire_dispatch("a" * 64, existing_only=True)
    assert type(error.value) is AgentWorkUnavailable
    assert len(opened) == 1
    with pytest.raises(OSError) as closed:
        real_fstat(opened[0])
    assert closed.value.errno == errno.EBADF


def test_prior_state_reader_preserves_all_three_lock_files(tmp_path):
    # Import only the previously released reader; its deployment main is not run.
    source = (
        Path(__file__).resolve().parents[2]
        / "outputs/20261030-graph-scope-release-r2/operator.py"
    )
    spec = importlib.util.spec_from_file_location("old_qa_state_reader", source)
    assert spec and spec.loader
    operator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(operator)
    root = tmp_path / "qa-state"
    root.mkdir(mode=0o700)
    journal = root / "forget-journal"
    journal.write_bytes(b"synthetic journal\n")
    journal.chmod(0o600)
    locks = AgentRequestLocks(root.resolve())
    with locks.hold("a" * 64, "answer"), locks.hold("a" * 64, "memory"):
        dispatch = locks.acquire_dispatch("a" * 64)
        try:
            before = operator.snapshot_qa_state(root, owner_uid=os.geteuid())
            assert len([name for name in before if name.endswith(".lock")]) == 3
            assert operator.snapshot_qa_state(root, owner_uid=os.geteuid()) == before
        finally:
            dispatch.release()


@pytest.mark.parametrize("purpose", ["answer", "memory"])
def test_process_crash_releases_work_lock(tmp_path, purpose):
    root = tmp_path.resolve()
    import os_agent_system

    installed = Path(os_agent_system.__file__).resolve().parent.parent
    code = (
        "import sys;from pathlib import Path;sys.path.insert(0,"
        + repr(str(installed))
        + ");from os_agent_system.modules.qa.agent_request_lock import AgentRequestLocks;"
        + "lock=AgentRequestLocks(Path("
        + repr(str(root))
        + "));"
        + "\nwith lock.hold('a'*64,"
        + repr(purpose)
        + "):\n print('ready',flush=True)\n sys.stdin.read()\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(AgentWorkBusy), AgentRequestLocks(root).hold("a" * 64, purpose):
            pytest.fail("other process work was admitted")
        process.kill()
        process.wait(timeout=10)
        with AgentRequestLocks(root).hold("a" * 64, purpose):
            pass
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()


def test_dispatch_gate_serializes_across_processes_and_recovers_on_exit(tmp_path):
    import os_agent_system

    root = tmp_path.resolve()
    installed = Path(os_agent_system.__file__).resolve().parent.parent
    code = (
        "import sys;from pathlib import Path;sys.path.insert(0,"
        + repr(str(installed))
        + ");from os_agent_system.modules.qa.agent_request_lock import AgentRequestLocks;"
        + "lease=AgentRequestLocks(Path("
        + repr(str(root))
        + ")).acquire_dispatch('a'*64);"
        + "print('ready',flush=True);sys.stdin.read()"
    )
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        locks = AgentRequestLocks(root)
        with pytest.raises(AgentWorkUnavailable, match="dispatch_busy"):
            locks.acquire_dispatch("a" * 64, timeout=0.05)
        process.kill()
        process.wait(timeout=10)
        lease = locks.acquire_dispatch("a" * 64, timeout=0.05)
        lease.release()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()


def test_unsafe_lock_directory_and_file_fail_closed(tmp_path):
    root = tmp_path.resolve()
    directory = root / "request-locks.v1"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)
    with pytest.raises(AgentWorkUnavailable), AgentRequestLocks(root).hold("a" * 64, "answer"):
        pytest.fail("unsafe directory was admitted")
    directory.chmod(0o700)
    with AgentRequestLocks(root).hold("a" * 64, "answer"):
        path = next(directory.iterdir())
    path.chmod(0o640)
    with pytest.raises(AgentWorkUnavailable), AgentRequestLocks(root).hold("a" * 64, "answer"):
        pytest.fail("unsafe file was admitted")


def test_symlink_directory_is_rejected_without_following_it(tmp_path):
    root = tmp_path.resolve()
    elsewhere = root / "unrelated-synthetic-directory"
    elsewhere.mkdir()
    (root / "request-locks.v1").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(AgentWorkUnavailable), AgentRequestLocks(root).hold("a" * 64, "answer"):
        pytest.fail("symlink directory was followed")
    assert not list(elsewhere.iterdir())
