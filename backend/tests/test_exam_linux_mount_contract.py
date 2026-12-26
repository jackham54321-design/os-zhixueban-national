"""The default image volume must use the same owned data, with no extra mounts."""

import json
from types import SimpleNamespace

import pytest
from scripts.original_408 import linux_pg_tools


@pytest.mark.parametrize("mutation", [None, "anonymous-volume", "foreign-data", "writable-source"])
def test_container_mount_contract_is_exact(tmp_path, monkeypatch, mutation):
    task = tmp_path / "task"
    cluster = task / "private/os-agent-exam-pg-owned"
    source = task / "private/os-agent-wheel-acceptance-linux-0123456789ab/repo"
    name = "os-agent-qa-test"
    mounts = [
        {
            "Type": "bind",
            "Source": str(cluster / "data"),
            "Destination": str(cluster / "data"),
            "RW": True,
        },
        {
            "Type": "bind",
            "Source": str(cluster / "data"),
            "Destination": "/var/lib/postgresql/data",
            "RW": True,
        },
        {
            "Type": "bind",
            "Source": str(cluster / "socket"),
            "Destination": str(cluster / "socket"),
            "RW": True,
        },
        {"Type": "bind", "Source": str(source), "Destination": str(source), "RW": False},
    ]
    if mutation == "anonymous-volume":
        mounts.append(
            {
                "Type": "volume",
                "Source": "/var/lib/docker/volumes/other",
                "Destination": "/extra",
                "RW": True,
            }
        )
    elif mutation == "foreign-data":
        mounts[1]["Source"] = "/production/data"
    elif mutation == "writable-source":
        mounts[3]["RW"] = True
    obj = {
        "Name": "/" + name,
        "Mounts": mounts,
        "Config": {
            "Image": linux_pg_tools.IMAGE,
            "Labels": {
                "os-agent.acceptance.task": task.name,
                "os-agent.acceptance.cluster": str(cluster),
            },
        },
        "HostConfig": {"NetworkMode": "none", "Memory": 268435456, "NanoCpus": 500000000},
    }
    monkeypatch.setattr(linux_pg_tools, "ROOT", source)
    monkeypatch.setattr(linux_pg_tools, "linux_task_root", lambda p: task)
    monkeypatch.setattr(linux_pg_tools, "owned_linux_source", lambda *a: source)
    monkeypatch.setattr(
        linux_pg_tools,
        "call",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps([obj])),
    )
    if mutation:
        with pytest.raises(ValueError, match="fixture_container_identity_mismatch"):
            linux_pg_tools.inspect_container(name, cluster)
    else:
        assert linux_pg_tools.inspect_container(name, cluster) == obj


@pytest.mark.parametrize(
    "pid_one,ready_exit,expected",
    [("bash", 0, False), ("postgres", 1, False), ("postgres", 0, True)],
)
def test_temporary_initialization_server_is_not_ready(
    tmp_path, monkeypatch, pid_one, ready_exit, expected
):
    def result(args, **kwargs):
        if args[-1] == "/proc/1/comm":
            return SimpleNamespace(returncode=0, stdout=pid_one + "\n")
        return SimpleNamespace(returncode=ready_exit)

    monkeypatch.setattr(linux_pg_tools, "call", result)
    assert linux_pg_tools.final_server_ready("os-agent-qa-test", tmp_path) is expected
