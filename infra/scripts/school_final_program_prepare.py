"""Prepare server-private slots from the frozen r3 packet; never alters live paths.

Requires a separate signed preparation authorization. Does not read private keys,
upload, stop services, back up, deploy, or create an adoption authorization.
"""

from __future__ import annotations

import argparse
import base64
import configparser
import csv
import io
import json
import os
import re
import sys
import zipfile
from datetime import timedelta
from pathlib import Path, PurePosixPath

# Explicit sibling import also works with python -I, without the application.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import school_final_program_release as release


def new_file(path, raw, mode=0o644):
    # A private staging root stays private. Only newly created artifact folders
    # get their declared public traversal mode, independent of caller umask.
    parents = []
    parent = path.parent
    while not parent.exists():
        parents.append(parent)
        parent = parent.parent
    for directory in reversed(parents):
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def zip_members(archive):
    members = archive.namelist()
    release.need(len(set(members)) == len(members), "duplicate_zip_member")
    for name in members:
        parts = PurePosixPath(name)
        release.need(
            not parts.is_absolute() and ".." not in parts.parts and "\\" not in name,
            "unsafe_zip_path",
        )
        release.need(
            (archive.getinfo(name).external_attr >> 16) & 0o170000 != 0o120000, "zip_symlink"
        )
    return [n for n in members if not n.endswith("/")]


def nginx_insertion(old, patch, offset):
    """Insert only at a reviewed TLS server's top level; never replace its body."""
    release.need(type(offset) is int and 0 <= offset <= len(old), "invalid_nginx_offset")
    # Offset and complete before-hash are signed. Reject insertion into a location,
    # quote/comment, or an HTTP/other-site server even when nginx syntax could pass.
    text = old.decode("utf-8")
    prefix = old[:offset].decode("utf-8")
    stack, quote, escape, comment, start = [], None, False, False, 0
    servers = []
    for index, char in enumerate(text):
        if comment:
            if char == "\n":
                comment = False
            else:
                continue
        if quote:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == quote:
                quote = None
            continue
        if char == "#":
            comment = True
        elif char in "\"'":
            quote = char
        elif char == "{":
            header = re.sub(r"#[^\n]*", "", text[start:index]).strip()
            stack.append((header, index))
            start = index + 1
        elif char == "}":
            release.need(bool(stack), "nginx_unbalanced")
            header, opened = stack.pop()
            if header == "server":
                servers.append((opened, index, text[opened:index]))
            start = index + 1
        elif char == ";":
            start = index + 1
    release.need(not stack and quote is None, "nginx_unbalanced")
    at = len(prefix)
    matching = [
        body
        for lo, hi, body in servers
        if lo < at <= hi
        and not text[at:hi].strip()
        and "server_name os.uplinkwolf.cn;" in body
        and "listen 443" in body
    ]
    release.need(len(matching) == 1, "not_target_tls_server")
    # Require a line boundary immediately before the TLS server's closing brace.
    release.need(prefix.endswith("\n") and text[at:].lstrip().startswith("}"), "not_tls_server_end")
    release.need(bool(patch), "empty_diagram_patch")
    if patch in old:
        release.need(
            old.count(patch) == 1 and patch.decode() in matching[0],
            "diagram_patch_not_in_target_server",
        )
        return old  # Re-enable after compatible fallback retains this exact policy.
    return old[:offset] + patch + old[offset:]


def prepare_slots(control, packet, runtime, payload):
    prepared = control / "prepared"
    prepared.mkdir(mode=0o700)  # exclusive: failed/partial preparations are retained
    with zipfile.ZipFile(packet) as archive:
        names = zip_members(archive)
        manifest = json.loads(archive.read("manifest.json"))
        release.need(
            set(names) == set(manifest["files"]) | {"manifest.json"}, "packet_manifest_shape"
        )
        for name, expected in manifest["files"].items():
            raw = archive.read(name)
            release.need(
                release.digest(raw) == expected["sha256"] and len(raw) == expected["bytes"],
                "packet_member_drift",
            )
        with zipfile.ZipFile(
            io.BytesIO(archive.read("backend/os_agent_system-0.1.0-py3-none-any.whl"))
        ) as wheel:
            for name in zip_members(wheel):
                if name.startswith("os_agent_system/"):
                    new_file(
                        prepared / "candidate-package" / name.removeprefix("os_agent_system/"),
                        wheel.read(name),
                    )
                elif name.startswith("os_agent_system-0.1.0.dist-info/"):
                    if name.endswith("/RECORD"):
                        continue
                    new_file(
                        prepared
                        / "candidate-metadata"
                        / name.removeprefix("os_agent_system-0.1.0.dist-info/"),
                        wheel.read(name),
                    )
                else:
                    raise release.Blocked("unsupported_wheel_member")
        # The staged folder name differs; RECORD must contain the final dist-info name.
        meta = prepared / "candidate-metadata"
        original_name = "os_agent_system-0.1.0.dist-info"
        entry = configparser.ConfigParser()
        entry.read_string((meta / "entry_points.txt").read_text())
        record = io.StringIO()
        writer = csv.writer(record, lineterminator="\n")
        for base, logical in (
            (prepared / "candidate-package", "os_agent_system"),
            (meta, original_name),
        ):
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    raw = path.read_bytes()
                    writer.writerow(
                        (
                            logical + "/" + path.relative_to(base).as_posix(),
                            "sha256="
                            + base64.urlsafe_b64encode(bytes.fromhex(release.digest(raw)))
                            .decode()
                            .rstrip("="),
                            len(raw),
                        )
                    )
        for name in entry["console_scripts"]:
            release.need(name.replace("-", "_").isidentifier(), "invalid_console_name")
            raw = release.safe(runtime.bin_root / name, directory=False).read_bytes()
            writer.writerow(
                (
                    "../../../bin/" + name,
                    "sha256="
                    + base64.urlsafe_b64encode(bytes.fromhex(release.digest(raw)))
                    .decode()
                    .rstrip("="),
                    len(raw),
                )
            )
        writer.writerow((original_name + "/RECORD", "", ""))
        new_file(meta / "RECORD", record.getvalue().encode())
        webs = {
            mode: {
                n.removeprefix(mode + "/web/"): archive.read(n)
                for n in names
                if n.startswith(mode + "/web/")
            }
            for mode in ("candidate", "fallback")
        }
        assets = {}
        for path in (runtime.paths["web"] / "assets").rglob("*"):
            if path.is_file():
                release.safe(path)
                assets[path.relative_to(runtime.paths["web"]).as_posix()] = path.read_bytes()
        for files in webs.values():
            for name, raw in files.items():
                if name.startswith("assets/"):
                    release.need(name not in assets or raw == assets[name], "asset_collision")
                    assets[name] = raw
        for mode in webs:
            files = {
                p.relative_to(runtime.paths["web"]).as_posix(): p.read_bytes()
                for p in runtime.paths["web"].rglob("*")
                if p.is_file()
            }
            files.update(webs[mode])
            files.update(assets)
            for name, raw in files.items():
                new_file(prepared / (mode + "-web") / name, raw)
            new_file(
                prepared / (mode + "-env"),
                release.patch_env(runtime.paths["env"].read_bytes(), mode == "candidate"),
                0o600,
            )
        patch = archive.read("nginx/course-diagrams.location.conf")
        new_file(prepared / "diagram-location.conf", patch)
        site = nginx_insertion(
            runtime.paths["nginx"].read_bytes(), patch, payload["nginx_insert_offset"]
        )
        for mode in webs:
            new_file(prepared / (mode + "-nginx"), site)
    candidate = {
        n: release.inventory(prepared / ("candidate-" + n))["sha256"] for n in release.KEYS
    }
    fallback = {
        n: candidate[n]
        if n in ("package", "metadata")
        else release.inventory(prepared / ("fallback-" + n))["sha256"]
        for n in release.KEYS
    }
    result = {
        "prepared_sha256": release.inventory(prepared)["sha256"],
        "candidate": candidate,
        "fallback": fallback,
    }
    runtime.check_prepared(prepared, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    args = parser.parse_args()
    try:
        payload = release.load(args.authorization)
        trust = Path("/etc/os-agent/release-approval-trust.json")
        release.verify_release_authorization_signature(payload, trust_path=trust)
        runtime = release.LinuxRuntime(
            payload["preserve_bindings"],
            payload["nginx_context_sha256"],
            payload["systemd_units_sha256"],
        )
        runtime.guard(args.control)
        release.need(
            payload["schema"] == "school-final-program-preparation-v1"
            and payload["target"] == runtime.target,
            "wrong_preparation_contract",
        )
        a, now = payload["authorization"], runtime.now()
        release.need(
            a["decision"] == "approved"
            and a["actions"] == ["prepare"]
            and a["course_id"] == release.COURSE
            and a["release_contract"] == "formal_production_v1",
            "preparation_not_approved",
        )
        release.need(
            release.date(a["approved_at"])
            <= now
            <= release.date(a["expires_at"])
            <= release.date(a["approved_at"]) + timedelta(hours=24),
            "preparation_expired",
        )
        release.need(
            args.control.name == payload["release_id"]
            and payload["packet_sha256"] == release.PACKET
            and release.digest(release.safe(args.packet, directory=False).read_bytes())
            == release.PACKET,
            "preparation_target_drift",
        )
        release.need(
            payload["executor_sha256"] == release.digest(Path(release.__file__).read_bytes())
            and payload["preparer_sha256"] == release.digest(Path(__file__).read_bytes()),
            "preparation_code_drift",
        )
        release.need(set(payload["before"]) == set(release.KEYS), "bad_preparation_baseline")
        executor = release.Executor(args.control, args.authorization, trust, runtime)
        with executor.locked():
            release.need(
                not (args.control / "prepare.intent.json").exists(), "preparation_already_consumed"
            )
            for name in release.KEYS:
                release.need(
                    release.inventory(runtime.paths[name])["sha256"] == payload["before"][name],
                    "preparation_baseline_drift",
                )
            executor.intent("prepare", {})
            result = prepare_slots(args.control, args.packet, runtime, payload)
            release.write_new(
                args.control / "prepare.done.json",
                {
                    "at": release.stamp(),
                    "authorization_sha256": executor.auth_sha,
                    "before": payload["before"],
                    **result,
                },
            )
        print(
            json.dumps(
                {
                    "status": "PREPARED_ONLY_NOT_ADOPTED",
                    "receipt_sha256": release.inventory(args.control / "prepare.done.json")[
                        "sha256"
                    ],
                }
            )
        )
        return 0
    except (release.Blocked, ValueError, KeyError, OSError, zipfile.BadZipFile):
        print(json.dumps({"status": "PREPARATION_BLOCKED_LIVE_PATHS_UNCHANGED"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
