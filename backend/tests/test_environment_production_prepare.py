"""Preparation with local filesystem/installer doubles, no production access."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.prelaunch.environment_fixture_setup import old, put

prepare = importlib.import_module("environment_production_prepare")
release = prepare.release


def test_offline_commands_use_same_named_wheel_and_no_live_service_action():
    base = release.RELEASES / "school-final-env-synthetic-20261024"
    bundle = Path("/var/tmp/kg-production-inputs-abcdef123456/inputs")
    commands = {
        mode: prepare.install_commands(base, bundle, mode)
        for mode in ("candidate", "fallback", "controller")
    }
    for mode, planned in commands.items():
        assert planned[0] == [
            "/usr/bin/python3.12",
            "-I",
            "-B",
            "-m",
            "venv",
            str(
                base / "private/controller-env"
                if mode == "controller"
                else base / "public/environments" / mode
            ),
        ]
        assert sum("--require-hashes" in command for command in planned) == 2
        assert all("--no-index" in command for command in planned[1:-1])
        wheel = planned[-2][-1]
        assert wheel == str(bundle / "application/os_agent_system-0.1.0-py3-none-any.whl")
        assert all(
            "systemctl" not in " ".join(command) and "sudo" not in command for command in planned
        )
    assert commands["candidate"][-2][-1] == commands["fallback"][-2][-1]


@pytest.mark.parametrize("failure", [False, True])
def test_install_masks_inherited_secrets_and_restores_umask_even_on_failure(
    monkeypatch, tmp_path, failure
):
    observations = []

    def run(arguments, **kwargs):
        folder = tmp_path / "installed-directory"
        folder.mkdir()
        observations.append((arguments, kwargs, folder.stat().st_mode & 0o777))
        return SimpleNamespace(returncode=1 if failure else 0)

    monkeypatch.setattr(prepare.subprocess, "run", run)
    inherited = os.umask(0o077)
    try:
        if failure:
            with pytest.raises(old.Blocked, match="offline_environment_install_failed"):
                prepare.run_install(["synthetic-only"])
        else:
            prepare.run_install(["synthetic-only"])
        current = os.umask(0o077)
        assert current == 0o077
    finally:
        os.umask(inherited)
    assert observations[0][2] == 0o755
    assert set(observations[0][1]["env"]) == {"PATH", "LANG", "PYTHONDONTWRITEBYTECODE"}


def test_private_write_is_exclusive_and_refuses_symlink(tmp_path):
    target = tmp_path / "retained"
    prepare.put(target, b"first")
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        prepare.put(target, b"overwrite")
    symlink = tmp_path / "link"
    symlink.symlink_to(target)
    with pytest.raises(FileExistsError):
        prepare.put(symlink, b"overwrite")
    assert target.read_bytes() == b"first"


def test_foreign_staging_path_is_rejected_before_reading_manifest(tmp_path):
    with pytest.raises(old.Blocked, match="wrong_production_input_stage"):
        prepare.protected_inputs(tmp_path)


@pytest.mark.parametrize(
    "case",
    [
        "valid", "valid-lib64", "foreign-uid", "foreign-prefix", "failed-import",
        "tool-drift", "foreign-lib64", "unexpected-alias", "symlink-lib",
    ],
)
def test_service_import_proof_checks_both_real_account_identities(monkeypatch, tmp_path, case):
    tool = tmp_path / "runuser"
    put(tool, b"synthetic runuser transport")
    monkeypatch.setattr(prepare, "RUNUSER", tool)
    base = tmp_path / "owned-environments"
    monkeypatch.setattr(
        prepare.pwd,
        "getpwnam",
        lambda name: SimpleNamespace(pw_uid=1001 if name == "os-agent" else 1002),
    )
    calls = []
    for mode in ("candidate", "fallback"):
        env = base / "public/environments" / mode
        package = env / "lib/python3.12/site-packages/os_agent_system"
        package.mkdir(parents=True, mode=0o755)
        put(package / "__init__.py", b"synthetic installed package")
        if case == "foreign-lib64":
            foreign = tmp_path / ("foreign-" + mode)
            (foreign / "python3.12/site-packages/os_agent_system").mkdir(parents=True)
            put(foreign / "python3.12/site-packages/os_agent_system/__init__.py", b"foreign")
            (env / "lib64").symlink_to(foreign, target_is_directory=True)
        elif case in {"valid-lib64", "unexpected-alias"}:
            (env / ("lib64" if case == "valid-lib64" else "alternate")).symlink_to(
                env / "lib", target_is_directory=True
            )
        elif case == "symlink-lib":
            real_lib = env / "lib"
            moved_lib = env / "unexpected-lib"
            real_lib.rename(moved_lib)
            real_lib.symlink_to(moved_lib, target_is_directory=True)

    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        env = Path(arguments[4]).parent.parent
        value = {
            "uid": 0 if case == "foreign-uid" else (1001 if arguments[2] == "os-agent" else 1002),
            "prefix": "/foreign" if case == "foreign-prefix" else str(env),
            "package": str(
                env
                / (
                    "lib64" if case in {"valid-lib64", "foreign-lib64"}
                    else "alternate" if case == "unexpected-alias" else "lib"
                )
                / "python3.12/site-packages/os_agent_system/__init__.py"
            ),
        }
        return SimpleNamespace(
            returncode=1 if case == "failed-import" else 0, stdout=json.dumps(value)
        )

    monkeypatch.setattr(prepare.subprocess, "run", run)
    digest = "0" * 64 if case == "tool-drift" else old.digest(tool.read_bytes())
    if case in {"valid", "valid-lib64"}:
        proof = prepare.verify_service_imports(base, digest)
        assert len(proof) == len(calls) == 4
        assert {(item["mode"], item["role"]) for item in proof} == {
            (mode, role) for mode in ("candidate", "fallback") for role in release.SERVICES
        }
        assert all(call[0][0] == str(tool) and call[0][5:7] == ["-I", "-B"] for call in calls)
    else:
        with pytest.raises(old.Blocked):
            prepare.verify_service_imports(base, digest)
        assert len(calls) == (0 if case == "tool-drift" else 1)


def prepared_fixture(tmp_path, monkeypatch, *, fail_install=False):
    releases = tmp_path / "release-parent"
    releases.mkdir(mode=0o755)
    base = releases / "school-final-env-synthetic-20261024"
    monkeypatch.setattr(release, "RELEASES", releases)
    live = tmp_path / "live"
    live.mkdir(mode=0o700)
    paths = {name: live / name for name in release.PATHS}
    monkeypatch.setattr(release, "PATHS", paths)
    tools = {}
    for name in release.TOOLS:
        tool = tmp_path / ("synthetic-tool-" + name)
        put(tool, name.encode())
        tools[name] = str(tool)
    monkeypatch.setattr(release, "TOOLS", tools)
    source_root = Path(__file__).resolve().parents[2]
    for role in release.SERVICES:
        unit = release.SERVICES[role][0]
        put(paths[role], (source_root / "infra/systemd" / unit).read_bytes())
    put(paths["env"], b"OS_AGENT_ENVIRONMENT=production\nSYNTHETIC_ONLY=retained-not-output\n")
    put(paths["nginx"], b"server {\n    location / { return 503; }\n}\n")
    paths["web"].mkdir(mode=0o755)
    (paths["web"] / "assets").mkdir(mode=0o755)
    put(paths["web"] / "index.html", b"old html")
    put(paths["web"] / "assets/old-hash.js", b"old chunk")
    bundle = tmp_path / "bundle"
    bundle.mkdir(mode=0o700)
    put(bundle / "input-manifest.json", b"{}\n")
    (bundle / "infra/scripts").mkdir(parents=True, mode=0o700)
    put(bundle / "infra/scripts/retained_container_pg_dump.py", b"synthetic helper bytes")
    patch = b"    location /diagrams/ { return 404; }\n"
    put(bundle / "diagram-location.conf", patch)
    monkeypatch.setattr(old, "DIAGRAM_PATCH", old.digest(patch))
    for mode in ("on", "off"):
        web = bundle / ("web-" + mode)
        web.mkdir(mode=0o755)
        (web / "assets").mkdir(mode=0o755)
        put(web / "index.html", mode.encode())
        put(web / "assets" / (mode + "-hash.js"), (mode + " chunk").encode())
    manifest = {
        "schema": "production-environment-inputs-v1",
        "files": {
            path.relative_to(bundle).as_posix(): old.digest(path.read_bytes())
            for path in bundle.rglob("*")
            if path.is_file() and path.name != "input-manifest.json"
        },
    }
    (bundle / "input-manifest.json").write_bytes(old.canonical(manifest))

    def local_protected_inputs(path):
        # Local path/owner transport double only. The real fixed root-owned
        # /var/tmp admission is exercised separately on the Linux host.
        assert path == bundle
        old.need(bundle.stat().st_mode & 0o077 == 0, "production_stage_not_root_private")
        current = json.loads((bundle / "input-manifest.json").read_bytes())
        actual = {
            item.relative_to(bundle).as_posix(): old.digest(item.read_bytes())
            for item in bundle.rglob("*")
            if item.is_file() and item.name != "input-manifest.json"
        }
        old.need(actual == current["files"], "production_input_bytes_drift")
        return current

    monkeypatch.setattr(prepare, "protected_inputs", local_protected_inputs)
    p = {
        "target": {"root": str(base)},
        "baseline": {
            "components": {name: old.inventory(path)["sha256"] for name, path in paths.items()},
            "bindings": {"synthetic": True},
        },
        "nginx_context_sha256": "a" * 64,
        "nginx_insertion_anchor": "    location / { return 503; }",
        "input_manifest_sha256": old.digest((bundle / "input-manifest.json").read_bytes()),
        "runuser_sha256": "d" * 64,
    }
    preparer = object.__new__(prepare.Preparer)
    preparer.payload, preparer.base, preparer.bundle = p, base, bundle

    def validate():
        old.need(not base.exists(), "preparation_already_consumed")

    preparer.validate = validate
    commands = []

    def install(arguments):
        commands.append(arguments)
        if fail_install:
            raise old.Blocked("synthetic_install_failure")
        if arguments[0] == "/usr/bin/python3.12":
            env = Path(arguments[-1])
            package = env / "lib/python3.12/site-packages/os_agent_system"
            package.mkdir(mode=0o755, parents=True)
            put(package / "__init__.py", b"same synthetic package")

    monkeypatch.setattr(prepare, "run_install", install)
    monkeypatch.setattr(
        prepare.core,
        "environment_identity",
        lambda env, **_kwargs: {"root": str(env), "synthetic_transport_double": True},
    )
    checks = []
    monkeypatch.setattr(
        release,
        "Runtime",
        lambda *_args: SimpleNamespace(
            verify_slot=lambda slot: checks.append(slot["mode"]),
            verify_asset_union=lambda slots: checks.append(set(slots)),
        ),
    )
    monkeypatch.setattr(
        prepare,
        "verify_service_imports",
        lambda *_args: [
            {"synthetic_transport_double": True, "mode": mode, "role": role}
            for mode in ("candidate", "fallback")
            for role in release.SERVICES
        ],
    )
    # Only the before package identity is stubbed; configuration copies and the
    # all-version web asset union are real filesystem operations in this test.
    original_inventory = old.inventory

    def inventory(path):
        if (
            str(path)
            == "/www/os-agent-system/backend/.venv/lib/python3.12/site-packages/os_agent_system"
        ):
            return {"sha256": "c" * 64}
        return original_inventory(path)

    monkeypatch.setattr(old, "inventory", inventory)
    return preparer, paths, commands, checks


def test_complete_preparation_retains_live_bytes_and_old_new_assets(monkeypatch, tmp_path):
    preparer, paths, commands, checks = prepared_fixture(tmp_path, monkeypatch)
    before = {name: old.inventory(path)["sha256"] for name, path in paths.items()}
    result = preparer.prepare()
    assert result["status"] == "PREPARED_ONLY_NOT_ADOPTED"
    assert {name: old.inventory(path)["sha256"] for name, path in paths.items()} == before
    private = preparer.base / "private"
    control = private / "releases" / preparer.base.name
    assert len(commands) == 15 and checks == [
        "before",
        "candidate",
        "fallback",
        {"before", "candidate", "fallback"},
    ]
    for mode in ("candidate", "fallback"):
        for filename in ("old-hash.js", "on-hash.js", "off-hash.js"):
            assert (private / "inputs" / mode / "web/assets" / filename).is_file()
        assert (control / "pending" / (mode + "-env")).stat().st_mode & 0o777 == 0o600
    assert b"retained-not-output" not in (control / "prepare.done.json").read_bytes()
    assert (private / "inputs/before/env").read_bytes() == paths["env"].read_bytes()
    assert preparer.base.stat().st_mode & 0o777 == 0o755
    assert private.stat().st_mode & 0o777 == 0o700
    assert (
        private / "controller-env/lib/python3.12/site-packages/os_agent_system/__init__.py"
    ).is_file()
    assert (
        private / "inputs/retained_container_pg_dump.py"
    ).read_bytes() == b"synthetic helper bytes"
    assert (private / "docker-cli").stat().st_mode & 0o777 == 0o700
    assert old.load(private / "profile.json")["controller_environment"]["root"] == str(
        private / "controller-env"
    )
    with pytest.raises(old.Blocked, match="preparation_already_consumed"):
        preparer.prepare()


def test_failed_install_retains_intent_and_cannot_replay(monkeypatch, tmp_path):
    preparer, paths, commands, _checks = prepared_fixture(tmp_path, monkeypatch, fail_install=True)
    before = {name: old.inventory(path)["sha256"] for name, path in paths.items()}
    with pytest.raises(old.Blocked, match="synthetic_install_failure"):
        preparer.prepare()
    private = preparer.base / "private"
    assert (private / "prepare.intent.json").is_file()
    assert not list(private.rglob("prepare.done.json"))
    assert {name: old.inventory(path)["sha256"] for name, path in paths.items()} == before
    with pytest.raises(old.Blocked, match="preparation_already_consumed"):
        preparer.prepare()
    assert len(commands) == 1


@pytest.mark.parametrize("mode", ["on", "off"])
def test_signed_web_copy_avoids_legacy_shared_ancestor_gate(monkeypatch, tmp_path, mode):
    preparer, _paths, _commands, _checks = prepared_fixture(tmp_path, monkeypatch)
    source, target = preparer.bundle / ("web-" + mode), tmp_path / "copied-web"
    legacy_inventory = old.inventory
    expected = legacy_inventory(source)
    observations = []

    def inventory(path):
        if path == source:
            raise old.Blocked("writable_path")
        observations.append(path)
        return legacy_inventory(path)

    monkeypatch.setattr(old, "inventory", inventory)
    preparer.copy(source, target)
    assert legacy_inventory(target) == expected
    assert observations == [target]


@pytest.mark.parametrize("drift", ["bytes", "extra-file", "manifest", "private-stage"])
def test_signed_web_copy_rejects_input_drift_before_creating_target(monkeypatch, tmp_path, drift):
    preparer, _paths, _commands, _checks = prepared_fixture(tmp_path, monkeypatch)
    source, target = preparer.bundle / "web-on", tmp_path / "never-created"
    if drift == "bytes":
        (source / "index.html").write_bytes(b"tampered")
    elif drift == "extra-file":
        put(source / "unexpected.js", b"not covered")
    elif drift == "manifest":
        manifest_path = preparer.bundle / "input-manifest.json"
        manifest_path.write_bytes(manifest_path.read_bytes() + b"\n")
    else:
        preparer.bundle.chmod(0o755)
    with pytest.raises(old.Blocked):
        preparer.copy(source, target)
    assert not target.exists()


@pytest.mark.parametrize("drift", ["source", "target"])
def test_signed_web_copy_rechecks_after_copy_and_retains_failed_target(
    monkeypatch, tmp_path, drift
):
    preparer, _paths, _commands, _checks = prepared_fixture(tmp_path, monkeypatch)
    source, target = preparer.bundle / "web-on", tmp_path / "retained-failed-copy"
    copytree = prepare.shutil.copytree

    def corrupt_copy(*args, **kwargs):
        result = copytree(*args, **kwargs)
        ((source if drift == "source" else target) / "index.html").write_bytes(b"changed")
        return result

    monkeypatch.setattr(prepare.shutil, "copytree", corrupt_copy)
    with pytest.raises(old.Blocked):
        preparer.copy(source, target)
    assert target.is_dir()


def test_only_two_exact_web_roots_bypass_legacy_inventory(monkeypatch, tmp_path):
    preparer, _paths, _commands, _checks = prepared_fixture(tmp_path, monkeypatch)
    source = preparer.bundle / "web-on/assets"
    calls = []

    def reject(path):
        calls.append(path)
        raise old.Blocked("writable_path")

    monkeypatch.setattr(old, "inventory", reject)
    with pytest.raises(old.Blocked, match="writable_path"):
        preparer.copy(source, tmp_path / "never-created")
    assert calls == [source]


@pytest.mark.parametrize("guard", [True, False])
def test_cli_reports_explicit_guard_code_without_arbitrary_error_text(
    monkeypatch, tmp_path, capsys, guard
):
    monkeypatch.setattr(
        prepare.sys, "argv",
        ["prepare", "--bundle", str(tmp_path), "--authorization", str(tmp_path / "authority")],
    )

    def fail(*_args):
        raise old.Blocked("synthetic_guard") if guard else OSError("SYNTHETIC_SECRET")

    monkeypatch.setattr(prepare, "Preparer", fail)
    assert prepare.main() == 2
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["status"] == "BLOCKED_PREPARATION_RETAINED_NOT_ADOPTED"
    assert result.get("reason") == ("synthetic_guard" if guard else None)
    assert "SYNTHETIC_SECRET" not in output
