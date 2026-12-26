"""Bind local recovery material and real transition DTOs; never perform a restore."""

from __future__ import annotations

import argparse
import hashlib
import json
import stat
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from os_agent_system.modules.release.deployment_manifest import (
    COURSE_CURRENT_RECOVERY_KEYS,
    _owner_only_bytes,
    _recovery_path,
    build_deployment_manifest,
)
from os_agent_system.modules.release.prepare_cli import write_receipt

BUILD_KEYS = {
    "project_root",
    "consent_document",
    "content_workbook",
    "content_assets",
    "content_asset_roots",
    "teacher_approval",
    "course_current_recovery",
}
INITIAL_KEYS = {
    "build_inputs",
    "deployment_manifest",
    "backup_manifest",
    "restore_receipt",
    "synthetic",
}
SUPPLEMENT_KEYS = {
    "prepared_disable_receipt",
    "positive_prepared_receipt",
    "target_deployment_receipt",
    "transition_execution_receipt",
    "synthetic",
}
POSITIVE_OPERATIONS = {
    "publish_course_current",
    "enter_course_current_review",
    "restore_course_current",
    "rollback_course_current",
    "publish_exam_408",
}
REFERENCE_KEYS = {"path", "sha256", "size_bytes", "file_count"}
MAX_JSON_BYTES = 32 * 1024 * 1024
PREPARED_FIELDS = {
    "prepared_id",
    "operation",
    "release_id",
    "course_id",
    "expected_pointer_version_id",
    "expected_active_binding_id",
    "expected_draft_binding_id",
    "source_content_version_id",
    "target_content_version_id",
    "workbook_sha256",
    "assets_sha256",
    "materialization_sha256",
    "approval_sha256",
    "authorization_sha256",
    "target_receipt_sha256",
    "expires_at",
    "paired_prepared_id",
    "request_id",
    "publisher_user_id",
    "approved_by",
}


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON fields are not permitted")
        result[key] = value
    return result


def _json_reference(value: Any) -> tuple[dict[str, Any], dict[str, Any], bytes]:
    if (
        not isinstance(value, dict)
        or not set(value) <= REFERENCE_KEYS
        or not isinstance(value.get("path"), str)
    ):
        raise ValueError("expected an explicit JSON file reference")
    path = Path(value["path"])
    _recovery_path(path)
    if stat.S_IMODE(path.lstat().st_mode) != 0o600:
        raise ValueError("JSON evidence must be a private regular file (0600)")
    raw = _owner_only_bytes(path, label="recovery JSON evidence", max_bytes=MAX_JSON_BYTES)
    payload = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(payload, dict):
        raise ValueError("JSON evidence must be an object")
    ref = {"path": str(path), "sha256": _sha(raw), "size_bytes": len(raw), "file_count": 1}
    if any(key in value and value[key] != ref[key] for key in REFERENCE_KEYS - {"path"}):
        raise ValueError("referenced evidence changed")
    return ref, payload, raw


def _build_inputs(value: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(value, dict) or set(value) != BUILD_KEYS:
        raise ValueError("recovery build inputs must have exact fields")
    result = {}
    for name in ("project_root", "consent_document", "content_workbook", "content_assets"):
        if not isinstance(value[name], str):
            raise ValueError("recovery material paths must be strings")
        path = Path(value[name])
        _recovery_path(path)
        result[name] = path
    roots = value["content_asset_roots"]
    recovery = value["course_current_recovery"]
    if (
        not isinstance(roots, list)
        or any(not isinstance(item, str) for item in roots)
        or not isinstance(recovery, dict)
        or set(recovery) != COURSE_CURRENT_RECOVERY_KEYS
        or any(not isinstance(item, str) for item in recovery.values())
    ):
        raise ValueError("recovery material paths are incomplete")
    approval = value["teacher_approval"]
    if approval is not None and not isinstance(approval, str):
        raise ValueError("teacher approval must be a path or null")
    # build_deployment_manifest checks every original path before resolving it.
    kwargs: dict[str, Any] = {
        **result,
        "content_asset_roots": [Path(item) for item in roots],
        "teacher_approval": Path(approval) if approval is not None else None,
        "teacher_review_pending": approval is None,
        "course_current_recovery": {key: Path(item) for key, item in recovery.items()},
    }
    manifest = build_deployment_manifest(**kwargs)
    # Explicit, path-only projection; never copy arbitrary input fields or env contents.
    normalized = {
        **{name: str(item) for name, item in result.items()},
        "content_asset_roots": list(roots),
        "teacher_approval": approval,
        "course_current_recovery": dict(recovery),
    }
    return normalized, manifest


def _project_initial(evidence: Mapping[str, Any]) -> dict[str, Any]:
    if set(evidence) != INITIAL_KEYS or type(evidence["synthetic"]) is not bool:
        raise ValueError("initial evidence fields are invalid")
    inputs, actual = _build_inputs(evidence["build_inputs"])
    manifest_ref, manifest, _ = _json_reference(evidence["deployment_manifest"])
    for key in (
        "schema_version",
        "recovery_contract",
        "deployment_target",
        "alembic_revision",
        "content_binding",
        "content_asset_roots",
        "components",
    ):
        if manifest.get(key) != actual.get(key):
            raise ValueError("recovery manifest differs from actual deployment material")
    backup_ref, backup, _ = _json_reference(evidence["backup_manifest"])
    dump = actual["components"]["recovery_database_dump"]
    if (
        backup.get("schema_version") != 1
        or backup.get("format") != "postgresql-custom"
        or not isinstance(backup.get("backup_id"), str)
        or not backup["backup_id"]
        or not isinstance(backup.get("alembic_revision"), str)
        or not isinstance(backup.get("dump"), dict)
        or backup["dump"].get("sha256") != dump["sha256"]
        or backup["dump"].get("size_bytes") != dump["size_bytes"]
    ):
        raise ValueError("backup manifest does not bind this dump")
    restore_ref, restore, _ = _json_reference(evidence["restore_receipt"])
    database = restore.get("database")
    if (
        restore.get("status") != "isolated_database_restored"
        or restore.get("backup_id") != backup["backup_id"]
        or restore.get("database_restore_within_component_ceiling") is not True
        or restore.get("release_gate_eligible") is not False
        or not isinstance(database, dict)
        or database.get("alembic_revision") != backup["alembic_revision"]
    ):
        raise ValueError("restore receipt does not verify this backup")
    return {
        "build_inputs": inputs,
        "deployment_manifest": manifest_ref,
        "backup_manifest": backup_ref,
        "restore_receipt": restore_ref,
        "deployment_target": manifest["deployment_target"],
        "content_binding": manifest["content_binding"],
        "components": manifest["components"],
        "synthetic": evidence["synthetic"],
    }


def _write(path: Path, body: dict[str, Any]) -> dict[str, Any]:
    _recovery_path(path)
    _recovery_path(path.parent)
    if path.parent.stat().st_mode & 0o002:
        raise ValueError("receipt output directory is world-writable")
    if path.exists() or path.is_symlink():
        raise FileExistsError("receipt output already exists")
    payload = {**body, "payload_sha256": _sha(_canonical(body))}
    raw = _canonical(payload)
    digest = _sha(raw)
    write_receipt(path, raw.decode(), digest)
    return {**payload, "receipt_sha256": digest}


def _load(path: Path, kind: str) -> tuple[dict[str, Any], str]:
    ref, payload, _ = _json_reference({"path": str(path)})
    expected = payload.pop("payload_sha256", None)
    if (
        payload.get("schema_version") != 1
        or payload.get("kind") != kind
        or expected != _sha(_canonical(payload))
    ):
        raise ValueError("recovery receipt integrity is invalid")
    return payload, ref["sha256"]


def build_initial_recovery_receipt(
    output_path: Path,
    *,
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    projection = _project_initial(evidence)
    if _project_initial({key: projection[key] for key in INITIAL_KEYS}) != projection:
        raise ValueError("initial material changed before receipt publication")
    return _write(
        output_path,
        {
            "schema_version": 1,
            "kind": "initial_recovery_receipt",
            "receipt_id": str(uuid4()),
            "created_at": datetime.now(UTC).isoformat(),
            **projection,
        },
    )


def _project_supplement(
    initial: Mapping[str, Any],
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    if (
        set(evidence) != SUPPLEMENT_KEYS
        or type(evidence["synthetic"]) is not bool
        or evidence["synthetic"] != initial["synthetic"]
    ):
        raise ValueError("supplement fields or synthetic boundary are invalid")
    refs = {}
    data = {}
    for key in SUPPLEMENT_KEYS - {"synthetic"}:
        refs[key], data[key], _ = _json_reference(evidence[key])
    disable = data["prepared_disable_receipt"]
    positive = data["positive_prepared_receipt"]
    execution = data["transition_execution_receipt"]
    target = data["target_deployment_receipt"]
    # These are the raw receipt_json bytes written by Task5, not a made-up wrapper.
    if (
        set(disable) != PREPARED_FIELDS
        or set(positive) != PREPARED_FIELDS
        or disable.get("operation") != (
            "disable_exam_408" if positive.get("operation") == "publish_exam_408"
            else "disable_course_current"
        )
        or positive.get("operation") not in POSITIVE_OPERATIONS
        or not isinstance(disable.get("prepared_id"), str)
        or not disable["prepared_id"]
        or not isinstance(positive.get("prepared_id"), str)
        or not positive["prepared_id"]
        or positive["prepared_id"] == disable["prepared_id"]
        or disable.get("paired_prepared_id") is not None
        or positive.get("paired_prepared_id") != disable["prepared_id"]
    ):
        raise ValueError("prepared disable pair is invalid")
    if any(
        not isinstance(positive.get(key), str) or not positive[key]
        for key in ("course_id", "target_content_version_id", "materialization_sha256")
    ):
        raise ValueError("prepared target identifiers are invalid")
    paired_fields = (
        "course_id",
        "source_content_version_id",
        "target_content_version_id",
        "expected_pointer_version_id",
        "expected_active_binding_id",
        "expected_draft_binding_id",
        "workbook_sha256",
        "assets_sha256",
        "materialization_sha256",
        "approval_sha256",
        "target_receipt_sha256",
    )
    if any(
        key not in positive or key not in disable or positive[key] != disable[key]
        for key in paired_fields
    ):
        raise ValueError("prepared pair material differs")
    binding = initial["content_binding"]
    if (
        positive["workbook_sha256"] != binding["workbook_sha256"]
        or positive["assets_sha256"] != binding["assets_sha256"]
        or positive["approval_sha256"] != binding["teacher_approval_sha256"]
        or positive["target_receipt_sha256"] != refs["target_deployment_receipt"]["sha256"]
    ):
        raise ValueError("prepared pair does not bind initial recovery material")
    matches = target.get("component_matches")
    if (
        target.get("schema_version") != 2
        or target.get("source") != "os-agent-target-deployment-verification"
        or target.get("status") != "passed"
        or target.get("release_gate_eligible") is not True
        or target.get("deployment_target") != initial["deployment_target"]
        or target.get("source_manifest_sha256") != initial["deployment_manifest"]["sha256"]
        or target.get("content_binding") != binding
        or not isinstance(matches, dict)
        or set(matches) != set(initial["components"])
        or any(value is not True for value in matches.values())
    ):
        raise ValueError("target deployment evidence does not bind initial recovery material")
    if (
        execution.get("state") != "consumed"
        or execution.get("paired_disable_state") != "armed"
        or execution.get("paired_disable_binding_id") != execution.get("binding_id")
        or execution.get("prepared_id") != positive["prepared_id"]
        or execution.get("paired_prepared_id") != disable["prepared_id"]
        or execution.get("prepared_receipt_sha256") != refs["positive_prepared_receipt"]["sha256"]
        or execution.get("paired_disable_receipt_sha256")
        != refs["prepared_disable_receipt"]["sha256"]
        or execution.get("operation") != positive["operation"]
        or execution.get("course_id") != positive["course_id"]
        or execution.get("content_version_id") != positive["target_content_version_id"]
        or not isinstance(execution.get("binding_id"), str)
        or not execution["binding_id"]
        or not isinstance(execution.get("consumed_at"), str)
        or type(execution.get("replayed")) is not bool
    ):
        raise ValueError("transition execution does not match prepared transition")
    if (
        positive["operation"] in {
            "publish_course_current", "enter_course_current_review", "publish_exam_408",
        }
        and positive["expected_draft_binding_id"] is not None
        and execution["binding_id"] != positive["expected_draft_binding_id"]
    ):
        raise ValueError("transition activated another draft binding")
    return {
        **refs,
        "synthetic": evidence["synthetic"],
        "course_id": positive["course_id"],
        "content_version_id": positive["target_content_version_id"],
        "binding_id": execution["binding_id"],
        "prepared_disable_id": disable["prepared_id"],
    }


def verify_recovery_chain(
    initial_receipt_path: Path,
    supplement_paths: Sequence[Path] = (),
) -> dict[str, Any]:
    initial, initial_sha = _load(initial_receipt_path, "initial_recovery_receipt")
    projection = _project_initial({key: initial.get(key) for key in INITIAL_KEYS})
    if any(initial.get(key) != value for key, value in projection.items()):
        raise ValueError("initial recovery projection differs")
    previous_sha = initial_sha
    ids = {initial.get("receipt_id")}
    for index, path in enumerate(supplement_paths, start=1):
        supplement, digest = _load(path, "recovery_transition_supplement")
        projected = _project_supplement(
            initial,
            {key: supplement.get(key) for key in SUPPLEMENT_KEYS},
        )
        if (
            supplement.get("sequence") != index
            or supplement.get("initial_receipt_sha256") != initial_sha
            or supplement.get("previous_receipt_sha256") != previous_sha
            or supplement.get("receipt_id") in ids
            or any(supplement.get(key) != value for key, value in projected.items())
        ):
            raise ValueError("recovery supplement chain differs")
        previous_sha = digest
        ids.add(supplement["receipt_id"])
    return {
        "status": "verified_recovery_chain",
        "chain_length": 1 + len(supplement_paths),
        "initial_receipt_sha256": initial_sha,
        "last_receipt_sha256": previous_sha,
        "synthetic": initial["synthetic"],
        "release_gate_eligible": False,
        "real_restore_or_transition": "not_claimed",
    }


def build_recovery_supplement(
    initial_receipt_path: Path,
    output_path: Path,
    *,
    evidence: Mapping[str, Any],
    previous_receipt_paths: Sequence[Path] = (),
) -> dict[str, Any]:
    chain = verify_recovery_chain(initial_receipt_path, previous_receipt_paths)
    initial, initial_sha = _load(initial_receipt_path, "initial_recovery_receipt")
    if initial_sha != chain["initial_receipt_sha256"]:
        raise ValueError("initial receipt changed during supplement construction")
    projection = _project_supplement(initial, evidence)
    if (
        _project_supplement(initial, {key: projection[key] for key in SUPPLEMENT_KEYS})
        != projection
        or verify_recovery_chain(initial_receipt_path, previous_receipt_paths) != chain
    ):
        raise ValueError("recovery chain changed before supplement publication")
    return _write(
        output_path,
        {
            "schema_version": 1,
            "kind": "recovery_transition_supplement",
            "receipt_id": str(uuid4()),
            "created_at": datetime.now(UTC).isoformat(),
            "sequence": len(previous_receipt_paths) + 1,
            "initial_receipt_sha256": chain["initial_receipt_sha256"],
            "previous_receipt_sha256": chain["last_receipt_sha256"],
            **projection,
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="os-agent-recovery-supplement")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("initial", "supplement"):
        item = sub.add_parser(command)
        item.add_argument("--evidence", required=True, type=Path)
        item.add_argument("--output", required=True, type=Path)
        if command == "supplement":
            item.add_argument("--initial", required=True, type=Path)
            item.add_argument("--previous", action="append", default=[], type=Path)
    verify = sub.add_parser("verify")
    verify.add_argument("--initial", required=True, type=Path)
    verify.add_argument("--supplement", action="append", default=[], type=Path)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            result = verify_recovery_chain(args.initial, args.supplement)
        else:
            _, evidence, _ = _json_reference({"path": str(args.evidence)})
            result = (
                build_initial_recovery_receipt(args.output, evidence=evidence)
                if args.command == "initial"
                else build_recovery_supplement(
                    args.initial,
                    args.output,
                    evidence=evidence,
                    previous_receipt_paths=args.previous,
                )
            )
        print(
            json.dumps(
                {
                    key: result[key]
                    for key in (
                        "status",
                        "receipt_sha256",
                        "chain_length",
                        "synthetic",
                        "release_gate_eligible",
                    )
                    if key in result
                },
                sort_keys=True,
            )
        )
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"status": "blocked", "code": "recovery_evidence_invalid"}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
