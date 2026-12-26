"""Candidate single-use preparation for fixed production environment paths.

Preparation copies live configuration privately and installs offline inputs into
new final environments. It does not stop/reload services, change live files,
read a credential value into output, sign anything, or write a database. This
candidate is not admitted until a matching independent review and action-specific
signed authorization exist. Failed preparation is retained and never replayed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import pwd
import re
import shutil
import stat
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import environment_production_release as release

old, core = release.old, release.core
SCHEMA = "school-final-production-environment-prepare-v1"
CONTRACT = "formal_production_environment_prepare_v1"
RUNUSER = Path("/usr/sbin/runuser")


def implementation():
    return {
        **release.implementation(),
        "preparer": old.digest(Path(__file__).read_bytes()),
    }


def put(path, raw, mode=0o600):
    path = Path(path)
    old.safe(path.parent, directory=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb", closefd=False) as output:
            output.write(raw)
            output.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    old.sync_dir(path.parent)


def folder(path, mode=0o700):
    old.safe(path.parent, directory=True)
    path.mkdir(mode=mode)
    path.chmod(mode)
    old.sync_dir(path.parent)


def protected_inputs(bundle):
    """Before imported/installable bytes run, require an exclusive root stage."""
    bundle = Path(bundle)
    old.need(
        re.fullmatch(r"/var/tmp/kg-production-inputs-[a-f0-9]{12}/inputs", str(bundle))
        and bundle == bundle.resolve(strict=True),
        "wrong_production_input_stage",
    )
    for path in [bundle, *bundle.rglob("*")]:
        info = path.lstat()
        old.need(
            info.st_uid == 0
            and not info.st_mode & 0o022
            and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            and not path.is_symlink(),
            "unsafe_production_input",
        )
    boundary = bundle.parent.lstat()
    old.need(
        boundary.st_uid == 0
        and stat.S_ISDIR(boundary.st_mode)
        and not boundary.st_mode & 0o077
        and not bundle.parent.is_symlink(),
        "production_stage_not_root_private",
    )
    shared = Path("/var/tmp").lstat()
    old.need(
        shared.st_uid == 0
        and stat.S_ISDIR(shared.st_mode)
        and bool(shared.st_mode & stat.S_ISVTX),
        "untrusted_shared_stage_ancestor",
    )
    manifest = json.loads((bundle / "input-manifest.json").read_bytes())
    old.need(
        manifest["schema"] == "production-environment-inputs-v1",
        "wrong_production_input_schema",
    )
    actual = {
        path.relative_to(bundle).as_posix()
        for path in bundle.rglob("*")
        if path.is_file()
    }
    old.need(
        actual
        == {*manifest["files"], "input-manifest.json", "prepare-authorization.json"},
        "production_input_inventory_drift",
    )
    old.need(
        "prepare-authorization.json" not in manifest["files"],
        "circular_prepare_authorization_manifest",
    )
    for name, digest in manifest["files"].items():
        old.need(
            not Path(name).is_absolute() and ".." not in Path(name).parts,
            "production_input_path_escape",
        )
        old.need(
            old.digest((bundle / name).read_bytes()) == digest,
            "production_input_bytes_drift",
        )
    return manifest


def install_commands(base, bundle, mode):
    old.need(mode in {"candidate", "fallback", "controller"}, "wrong_install_mode")
    base = release.fixed_base(base)
    env = (
        base / "private/controller-env"
        if mode == "controller"
        else base / "public/environments" / mode
    )
    python = env / "bin/python"
    commands = [["/usr/bin/python3.12", "-I", "-B", "-m", "venv", str(env)]]
    for lock in (
        "wheel-build-requirements.lock.txt",
        "requirements.production.lock.txt",
    ):
        commands.append(
            [
                str(python),
                "-I",
                "-B",
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "install",
                "--no-index",
                "--no-cache-dir",
                "--no-compile",
                "--find-links",
                str(bundle / "wheelhouse"),
                "--no-build-isolation",
                "--require-hashes",
                "-r",
                str(bundle / lock),
            ]
        )
    # Candidate and compatible fallback deliberately install the exact same
    # program and dependencies. The retained environment file controls the flag.
    commands.append(
        [
            str(python),
            "-I",
            "-B",
            "-m",
            "pip",
            "--isolated",
            "install",
            "--no-index",
            "--no-cache-dir",
            "--no-compile",
            "--no-deps",
            str(bundle / "application/os_agent_system-0.1.0-py3-none-any.whl"),
        ]
    )
    commands.append([str(python), "-I", "-B", "-m", "pip", "--isolated", "check"])
    return commands


def run_install(arguments):
    old_umask = os.umask(0o022)
    try:
        result = subprocess.run(
            arguments,
            env={
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            capture_output=True,
            timeout=180,
            check=False,
        )
    finally:
        os.umask(old_umask)
    old.need(result.returncode == 0, "offline_environment_install_failed")


def verify_service_imports(base, expected_runuser_sha256):
    old.need(
        old.digest(old.safe(RUNUSER, directory=False).read_bytes())
        == expected_runuser_sha256,
        "prepare_runuser_drift",
    )
    observations = []
    for mode in ("candidate", "fallback"):
        env = base / "public/environments" / mode
        for role, (_unit, user, _app, _port) in release.SERVICES.items():
            script = (
                "import json,os,sys,uvicorn,os_agent_system as p;"
                "print(json.dumps({'uid':os.getuid(),'prefix':sys.prefix,'package':p.__file__}))"
            )
            result = subprocess.run(
                [
                    str(RUNUSER),
                    "-u",
                    user,
                    "--",
                    str(env / "bin/python"),
                    "-I",
                    "-B",
                    "-c",
                    script,
                ],
                env={
                    "PATH": "/usr/bin:/bin",
                    "LANG": "C.UTF-8",
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=25,
            )
            old.need(result.returncode == 0, "prepare_service_import_failed")
            value = json.loads(result.stdout)
            package = old.safe(
                env / "lib/python3.12/site-packages/os_agent_system/__init__.py",
                directory=False,
            )
            imported = Path(value["package"])
            old.need(
                value["uid"] == pwd.getpwnam(user).pw_uid != 0
                and value["prefix"] == str(env)
                and imported
                in {package, env / "lib64/python3.12/site-packages/os_agent_system/__init__.py"}
                and imported.resolve(strict=True) == package
                and (
                    imported == package
                    or (
                        (env / "lib64").is_symlink()
                        and (env / "lib64").resolve(strict=True) == env / "lib"
                    )
                ),
                "prepare_service_import_identity_drift",
            )
            observations.append({"mode": mode, "role": role, **value})
    return observations


class Preparer:
    def __init__(self, bundle, authorization):
        self.bundle = Path(bundle)
        self.authorization = Path(authorization)
        self.payload = json.loads(self.authorization.read_bytes())
        self.base = release.fixed_base(self.payload["target"]["root"])

    def validate(self):
        p = self.payload
        old.need(
            __debug__
            and platform.system() == "Linux"
            and os.getuid() == 0
            and platform.node() == old.SITE["hostname"],
            "not_production_prepare_host",
        )
        protected_inputs(self.bundle)
        old.need(
            self.authorization == self.bundle / "prepare-authorization.json",
            "prepare_authority_path",
        )
        old.verify_release_authorization_signature(p, trust_path=release.TRUST)
        old.need(
            p["schema"] == SCHEMA and p["implementation"] == implementation(),
            "prepare_implementation_drift",
        )
        old.need(
            p["target"] == {**old.SITE, "root": str(self.base)}, "prepare_target_drift"
        )
        a = p["authorization"]
        old.need(
            a["release_contract"] == CONTRACT
            and a["decision"] == "approved"
            and a["course_id"] == old.COURSE
            and a["actions"] == ["prepare"],
            "prepare_not_approved",
        )
        now = release.Runtime.now(self)
        approved, expiry = old.date(a["approved_at"]), old.date(a["expires_at"])
        old.need(
            approved <= now <= expiry <= approved + timedelta(hours=2),
            "prepare_approval_expired",
        )
        review = p["independent_review"]
        old.need(
            review["status"] == "PASS"
            and review["implementation"] == implementation()
            and re.fullmatch(r"[a-f0-9]{64}", review["report_sha256"]),
            "prepare_independent_review_missing",
        )
        old.need(
            old.digest((self.bundle / "input-manifest.json").read_bytes())
            == p["input_manifest_sha256"],
            "prepare_manifest_drift",
        )
        old.need(
            old.digest(Path("/usr/bin/python3.12").read_bytes())
            == p["system_python_sha256"],
            "prepare_system_python_drift",
        )
        old.need(
            old.digest(old.safe(RUNUSER, directory=False).read_bytes())
            == p["runuser_sha256"],
            "prepare_runuser_drift",
        )
        old.need(not self.base.exists(), "preparation_already_consumed")
        if release.RELEASES.exists():
            old.safe(release.RELEASES, directory=True)
            old.need(
                release.RELEASES.stat().st_mode & 0o055 == 0o055,
                "environment_release_parent_not_service_traversable",
            )
        else:
            old.safe(release.RELEASES.parent, directory=True)
        evidence = json.loads(
            (self.bundle / "linux-evidence-summary.json").read_bytes()
        )
        old.need(
            evidence["status"] == "PASS"
            and evidence["cases_passed"] == evidence["cases_expected"] == 18
            and evidence["all_owned_stopped"] is True
            and evidence["production_pids_unchanged"] is True,
            "native_linux_gate_missing",
        )
        for name, expected in p["baseline"]["components"].items():
            old.need(
                name in release.PATHS
                and old.inventory(release.PATHS[name])["sha256"] == expected,
                "prepare_live_baseline_drift",
            )
        old.need(
            set(p["baseline"]["components"]) == set(release.PATHS),
            "prepare_baseline_shape",
        )
        old.need(
            core.environment_identity(
                Path("/www/os-agent-system/backend/.venv"),
                expected=p["baseline"]["environment"],
            )
            == p["baseline"]["environment"],
            "prepare_old_environment_drift",
        )

    def source_inventory(self, source):
        if source not in {self.bundle / "web-on", self.bundle / "web-off"}:
            return old.inventory(source)
        # The exclusive root stage is under /var/tmp, which the legacy live
        # path validator deliberately does not admit. Only these two signed
        # input trees use the stage validator; live and destination paths keep
        # their original checks.
        manifest = protected_inputs(self.bundle)
        old.need(
            old.digest((self.bundle / "input-manifest.json").read_bytes())
            == self.payload["input_manifest_sha256"],
            "prepare_manifest_drift",
        )
        prefix = source.name + "/"
        files = {
            name[len(prefix) :]: {
                "sha256": digest,
                "bytes": (self.bundle / name).stat().st_size,
            }
            for name, digest in manifest["files"].items()
            if name.startswith(prefix)
        }
        old.need(source.is_dir() and files, "prepare_web_input_missing")
        return old.tree_identity(files)

    def copy(self, source, target):
        expected = self.source_inventory(source)["sha256"]
        if source.is_dir():
            shutil.copytree(source, target, symlinks=False)
        else:
            put(target, source.read_bytes())
        old.need(
            expected
            == self.source_inventory(source)["sha256"]
            == old.inventory(target)["sha256"],
            "prepare_copy_drift",
        )

    def prepare(self):
        self.validate()
        p, base = self.payload, self.base
        # The caller's upload wrapper checks this root-owned executable before
        # launch. All input bytes and authority are now checked before mutation.
        if not release.RELEASES.exists():
            folder(release.RELEASES, 0o755)
        folder(base, 0o755)
        private, public = base / "private", base / "public"
        folder(private)
        old.write_new(
            private / "prepare.intent.json",
            {
                "authorization_sha256": old.digest(old.canonical(p)),
                "at": old.stamp(),
                "status": "PREPARING_NEW_ENVIRONMENTS_ONLY",
            },
        )
        for path, mode in (
            (public, 0o755),
            (public / "environments", 0o755),
            (private / "inputs", 0o700),
            (private / "live", 0o700),
            (private / "releases", 0o700),
            (private / "docker-cli", 0o700),
        ):
            folder(path, mode)
        control = private / "releases" / base.name
        folder(control)
        folder(control / "slots")
        folder(control / "pending")
        # Preserve the prepare authority and all non-secret package inputs.
        put(private / "prepare-authorization.json", old.canonical(p) + b"\n")
        put(
            private / "input-manifest.json",
            (self.bundle / "input-manifest.json").read_bytes(),
        )
        put(
            private / "diagram-location.conf",
            (self.bundle / "diagram-location.conf").read_bytes(),
        )
        put(
            private / "inputs/retained_container_pg_dump.py",
            (self.bundle / "infra/scripts/retained_container_pg_dump.py").read_bytes(),
            mode=0o755,
        )
        for arguments in install_commands(base, self.bundle, "controller"):
            run_install(arguments)
        controller_environment = dict(
            core.environment_identity(private / "controller-env"),
            kind="installed-venv",
        )
        before = private / "inputs/before"
        folder(before)
        for name, live in release.PATHS.items():
            self.copy(live, before / name)
        for mode in ("candidate", "fallback"):
            for arguments in install_commands(base, self.bundle, mode):
                run_install(arguments)
            # uv may leave a private advisory lock; it is not used by runtime.
            advisory = public / "environments" / mode / ".lock"
            if advisory.exists():
                advisory.chmod(0o644)
            inputs = private / "inputs" / mode
            folder(inputs)
            env = public / "environments" / mode
            for role in release.SERVICES:
                put(
                    inputs / role,
                    release.unit_candidate((before / role).read_bytes(), env, role),
                )
            put(
                inputs / "env",
                old.patch_env((before / "env").read_bytes(), mode == "candidate"),
            )
            self.copy(
                self.bundle / ("web-on" if mode == "candidate" else "web-off"),
                inputs / "web",
            )
            # Keep every old asset and both new builds at both destinations.
            for assets in (
                before / "web/assets",
                self.bundle / "web-on/assets",
                self.bundle / "web-off/assets",
            ):
                for source in assets.rglob("*"):
                    if source.is_file():
                        target = inputs / "web/assets" / source.relative_to(assets)
                        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
                        if target.exists():
                            old.need(
                                target.read_bytes() == source.read_bytes(),
                                "prepare_asset_collision",
                            )
                        else:
                            put(target, source.read_bytes(), mode=0o644)
            # Archive extraction is private (0600/0700); after installation only
            # these non-secret public assets receive service-readable modes.
            web_root = inputs / "web"
            for path in (web_root, *web_root.rglob("*")):
                old.safe(path)
                path.chmod(0o755 if path.is_dir() else 0o644)
            patch = (private / "diagram-location.conf").read_bytes()
            raw = (before / "nginx").read_bytes()
            old.need(
                old.digest(patch) == old.DIAGRAM_PATCH, "prepare_diagram_patch_drift"
            )
            if patch not in raw:
                anchor = p["nginx_insertion_anchor"].encode()
                old.need(
                    anchor and raw.count(anchor) == 1, "prepare_nginx_anchor_drift"
                )
                raw = raw.replace(anchor, patch + anchor, 1)
            put(inputs / "nginx", raw)
            for name in release.PATHS:
                self.copy(inputs / name, control / "pending" / (mode + "-" + name))
        # The adapter obtains only hashes/metadata; credential values stay in
        # the retained private environment files and never enter JSON receipts.
        tools = {
            key: old.digest(Path(path).read_bytes())
            for key, path in release.TOOLS.items()
        }
        old.write_new(
            private / "profile.json",
            {
                "tools": tools,
                "controller_environment": controller_environment,
                "backup_helper_sha256": old.digest(
                    (private / "inputs/retained_container_pg_dump.py").read_bytes()
                ),
            },
        )
        target = {
            **old.SITE,
            "fixture": False,
            "root": str(base),
            "profile_sha256": old.digest((private / "profile.json").read_bytes()),
        }
        descriptors = {}
        slots = {}
        for mode in core.MODES:
            env = (
                Path("/www/os-agent-system/backend/.venv")
                if mode == "before"
                else public / "environments" / mode
            )
            package = env / "lib/python3.12/site-packages/os_agent_system"
            slot = {
                "schema": "production-environment-slot-v1",
                "mode": mode,
                "environment": dict(
                    core.environment_identity(env), kind="installed-venv"
                ),
                "package_sha256": old.inventory(package)["sha256"],
                "components": {
                    name: {
                        "path": str(private / "inputs" / mode / name),
                        "sha256": old.inventory(private / "inputs" / mode / name)[
                            "sha256"
                        ],
                    }
                    for name in release.PATHS
                },
            }
            old.write_new(control / "slots" / (mode + ".json"), slot)
            slots[mode] = slot
            descriptors[mode] = {
                "file": "slots/" + mode + ".json",
                "sha256": old.digest(
                    (control / "slots" / (mode + ".json")).read_bytes()
                ),
            }
        put(private / "live/active.json", (control / "slots/before.json").read_bytes())
        runtime = release.Runtime(
            base,
            {
                "preserve_bindings": p["baseline"]["bindings"],
                "nginx_context_sha256": p["nginx_context_sha256"],
            },
        )
        for slot in slots.values():
            runtime.verify_slot(slot)
        runtime.verify_asset_union(slots)
        service_imports = verify_service_imports(base, p["runuser_sha256"])
        old.write_new(control / "service-imports.json", service_imports)
        # Revalidate original bytes after all preparation; any concurrent drift
        # makes this retained tree ineligible, without changing the live site.
        for name, digest in p["baseline"]["components"].items():
            old.need(
                old.inventory(release.PATHS[name])["sha256"] == digest,
                "prepare_live_changed_during_install",
            )
        done = {
            "schema": "production-environment-prepared-v1",
            "status": "PREPARED_ONLY_NOT_ADOPTED",
            "target": target,
            "implementation": release.implementation(),
            "slots": descriptors,
            "prepare_authorization_sha256": old.digest(old.canonical(p)),
            "input_manifest_sha256": p["input_manifest_sha256"],
            "at": old.stamp(),
            "production_services_changed": False,
            "database_written": False,
            "controller_environment": controller_environment,
            "service_imports_sha256": old.digest(
                (control / "service-imports.json").read_bytes()
            ),
        }
        old.write_new(control / "prepare.done.json", done)
        return {
            "status": done["status"],
            "prepared_sha256": old.digest(old.canonical(done)),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--authorization", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(Preparer(args.bundle, args.authorization).prepare()))
        return 0
    except old.Blocked as error:
        # Blocked carries only our explicit guard codes; arbitrary exception
        # messages may contain private input and stay out of the receipt.
        print(
            json.dumps(
                {"status": "BLOCKED_PREPARATION_RETAINED_NOT_ADOPTED", "reason": str(error)}
            )
        )
        return 2
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ):
        print(json.dumps({"status": "BLOCKED_PREPARATION_RETAINED_NOT_ADOPTED"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
