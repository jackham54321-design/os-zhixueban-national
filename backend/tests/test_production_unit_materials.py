"""Security-scoped rendering only; no production unit is loaded or modified."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from scripts.prelaunch.production_unit_materials import (
    OLD_UVICORN,
    SERVICES,
    build_materials,
    render_unit,
    sha,
)

ROOT = Path(__file__).resolve().parents[2]
BASELINE = {"hostname": "VM-0-7-opencloudos", "read_only": True, "units": {}}
for unit, user, _application, _port in SERVICES.values():
    raw = (ROOT / "infra/systemd" / unit).read_bytes()
    BASELINE["units"][unit] = {
        "fragment": raw.decode(),
        "fragment_sha256": sha(raw),
        "state": {
            "FragmentPath": "/etc/systemd/system/" + unit,
            "DropInPaths": "",
            "User": user,
            "ActiveState": "active",
            "MainPID": "2001",
        },
    }
RELEASE = "school-final-env-pending-20261023"
ENVIRONMENT = (
    Path("/www/os-agent-system/.environment-releases") / RELEASE / "public/environments/candidate"
)


@pytest.mark.parametrize("role", SERVICES)
def test_actual_unit_keeps_all_security_and_credential_lines(role):
    unit, user, application, port = SERVICES[role]
    item = BASELINE["units"][unit]
    original = item["fragment"].encode()
    changed = render_unit(
        original, expected_sha256=item["fragment_sha256"], environment=ENVIRONMENT, role=role
    )

    def kept(raw):
        return [
            line
            for line in raw.splitlines()
            if not line.startswith((b"ExecStart=", b"ConditionPathExists="))
        ]

    assert kept(changed) == kept(original)
    assert f"User={user}\n".encode() in changed
    assert b"ProtectSystem=strict\n" in changed and b"NoNewPrivileges=true\n" in changed
    expected_entry = (
        f"ExecStart={ENVIRONMENT}/bin/python -I -B -m uvicorn "
        f"{application} --host 127.0.0.1 --port {port} --workers 1\n"
    )
    assert expected_entry.encode() in changed
    assert f"ConditionPathExists={ENVIRONMENT}/bin/python\n".encode() in changed


@pytest.mark.parametrize(
    "case",
    ["digest", "role", "root", "injection", "user", "duplicate", "section", "entry", "missing"],
)
def test_unknown_unit_or_environment_is_rejected(case):
    raw = BASELINE["units"]["os-agent-api.service"]["fragment"].encode()
    expected, root, role = sha(raw), ENVIRONMENT, "runtime"
    if case == "digest":
        expected = "0" * 64
    elif case == "role":
        role = "identity"
    elif case == "root":
        root = Path("/tmp/foreign-environment")
    elif case == "injection":
        root = ENVIRONMENT / "%n $HOST"
    elif case == "user":
        raw = raw.replace(b"User=os-agent\n", b"User=root\n")
    elif case == "duplicate":
        raw += b"ExecStart=/bin/false\n"
    elif case == "section":
        raw += b"[Service]\n"
    elif case == "entry":
        raw = raw.replace(OLD_UVICORN.encode(), b"/unreviewed/uvicorn")
    else:
        raw = raw.replace(b"Group=os-agent\n", b"")
    if case not in {"digest", "role", "root", "injection"}:
        expected = sha(raw)  # The structural check must reject even a newly signed unsafe baseline.
    with pytest.raises(ValueError):
        render_unit(raw, expected_sha256=expected, environment=root, role=role)


def test_four_candidates_have_distinct_fixed_final_paths_and_no_production_effects():
    files = build_materials(BASELINE, RELEASE)
    assert len(files) == 4
    for name, raw in files.items():
        assert ("/public/environments/" + name.split("/")[0] + "/bin/python").encode() in raw
    for kind in ("override", "host"):
        changed = copy.deepcopy(BASELINE)
        if kind == "override":
            changed["units"]["os-agent-api.service"]["state"]["DropInPaths"] = "/tmp/foreign.conf"
        else:
            changed["hostname"] = "other-host"
        with pytest.raises(ValueError):
            build_materials(changed, RELEASE)
