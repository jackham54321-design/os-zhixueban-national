"""Verify one signed transition, then persist/recover its exact database receipt."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from os_agent_system.core.config import get_settings, privileged_database_url
from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.content.release_policy import (
    is_original_408_content_version,
    is_wangdao_408_content_version,
)
from os_agent_system.modules.release.assessment import (
    ReleaseAuthorizationBlocked,
    _load_authorization,
    _validate_loaded_release_authorization,
)
from os_agent_system.modules.release.database_api import (
    OPERATIONS,
    ReleaseDatabaseError,
    TransitionRequest,
    cancel_transition,
    prepare_transition,
)

TRANSITION_FIELDS = {
    "expected_pointer_version_id", "expected_active_binding_id", "expected_draft_binding_id",
    "source_content_version_id", "target_content_version_id", "materialization_sha256",
    "approval_sha256", "paired_prepared_id",
}


def prepare_from_authorization(
    db: Session, authorization_path: Path, *, request_id: str,
) -> dict[str, Any]:
    payload, raw = _load_authorization(authorization_path)
    transition = payload.get("transition")
    authorization = payload.get("authorization")
    if not isinstance(transition, dict) or not isinstance(authorization, dict):
        raise ValueError("signed transition and authorization objects are required")
    if set(transition) != TRANSITION_FIELDS or any(
        value is not None and not isinstance(value, str) for value in transition.values()
    ):
        raise ValueError("signed transition must contain the exact supported fields")
    operation = authorization.get("operation")
    if operation not in OPERATIONS or not isinstance(authorization.get("course_id"), str):
        raise ValueError("a supported signed path operation and course are required")
    target = transition["target_content_version_id"]
    if not target:
        raise ValueError("a target content version is required")
    version = db.get(ContentVersion, target)
    if version is None:
        raise ValueError("target content version is unavailable")
    path_type = (
        "exam_408" if operation in {"publish_exam_408", "disable_exam_408"}
        else "course_current"
    )
    if path_type == "exam_408" and (
        not is_original_408_content_version(version) or is_wangdao_408_content_version(version)
    ):
        raise ValueError("exam-408 preparation requires original exam-408 content")
    evidence = _validate_loaded_release_authorization(
        payload, raw, authorization_path=authorization_path, version=version,
        course_id=authorization["course_id"], expected_operation=operation,
        expected_path_type=path_type, require_live_runtime=True,
    )
    artifact = payload.get("deployment_artifact")
    if not isinstance(artifact, dict):
        raise ValueError("target deployment evidence is required")
    receipt_sha256 = artifact.get("target_receipt_sha256")
    if not isinstance(receipt_sha256, str) or len(receipt_sha256) != 64:
        raise ValueError("target deployment receipt digest is required")
    request = TransitionRequest(
        operation=operation, release_id=evidence.release_id, course_id=evidence.course_id,
        expected_pointer_version_id=transition["expected_pointer_version_id"],
        expected_active_binding_id=transition["expected_active_binding_id"],
        expected_draft_binding_id=transition["expected_draft_binding_id"],
        source_content_version_id=transition["source_content_version_id"],
        target_content_version_id=target,
        workbook_sha256=version.workbook_sha256, assets_sha256=version.assets_sha256,
        materialization_sha256=transition["materialization_sha256"],
        approval_sha256=transition["approval_sha256"],
        authorization_sha256=evidence.authorization_file_sha256,
        target_receipt_sha256=receipt_sha256, expires_at=evidence.expires_at,
        paired_prepared_id=transition["paired_prepared_id"], request_id=request_id,
    )
    return prepare_transition(
        db, request, publisher_user_id=evidence.publisher_user_id, approved_by=evidence.approved_by,
    )


def write_receipt(path: Path, receipt_json: str, expected_digest: str) -> None:
    """Never overwrite a receipt; identical 0600 bytes permit lost-response replay."""
    raw = receipt_json.encode("utf-8")
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError("database receipt digest mismatch")
    if path.exists() or path.is_symlink():
        _payload, existing = read_receipt(path)
        if existing != raw:
            raise ValueError("output exists with different receipt bytes")
        return
    # Stage all bytes on the same filesystem before an atomic no-replace link.
    # Keep the private staging file for recovery; never delete operator artifacts.
    descriptor, staged_name = tempfile.mkstemp(
        prefix="." + path.name + "-", suffix=".pending", dir=path.parent,
    )
    with os.fdopen(descriptor, "wb") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.link(staged_name, path, follow_symlinks=False)
    except FileExistsError:
        _payload, existing = read_receipt(path)
        if existing != raw:
            raise ValueError("output exists with different receipt bytes") from None
    directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def read_receipt(path: Path) -> tuple[dict[str, Any], bytes]:
    metadata = path.lstat()
    if stat.S_IMODE(metadata.st_mode) != 0o600 or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("prepared receipt must be a private regular file (0600)")
    return _load_authorization(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="os-agent-release-prepare")
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser(
        "prepare", help="Validate signed/live evidence and prepare, never execute"
    )
    prepare.add_argument("--authorization", required=True, type=Path)
    prepare.add_argument("--request-id", required=True)
    prepare.add_argument("--output", required=True, type=Path)
    cancel = sub.add_parser("cancel", help="Cancel only an unarmed preparation")
    cancel.add_argument("--prepared-id", required=True)
    cancel.add_argument("--request-id", required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    database: Database | None = None
    try:
        settings = get_settings()
        if settings.environment != "production":
            raise ValueError("release preparation requires production mode")
        database = Database(privileged_database_url(settings, "release_prepare"))
        with database.session_factory.begin() as db:
            if args.command == "cancel":
                result = cancel_transition(
                    db, prepared_id=args.prepared_id, request_id=args.request_id
                )
            else:
                result = prepare_from_authorization(
                    db, args.authorization, request_id=args.request_id
                )
        if args.command == "prepare":
            # Commit before file output. If interrupted, repeat the identical
            # authorization/request to recover the same receipt; never execute here.
            write_receipt(args.output, result.pop("receipt_json"), result["receipt_sha256"])
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str))
    except ReleaseAuthorizationBlocked as error:
        print(json.dumps({"status": "blocked", "codes": [b.code for b in error.blockers]}))
        raise SystemExit(2) from None
    except (ValueError, OSError, ReleaseDatabaseError) as error:
        print(json.dumps({"status": "blocked", "code": (
            error.code if isinstance(error, ReleaseDatabaseError) else "release_preparation_invalid"
        )}))
        raise SystemExit(2) from None
    except SQLAlchemyError:
        print(json.dumps({"status": "blocked", "code": "release_database_unavailable"}))
        raise SystemExit(2) from None
    finally:
        if database is not None:
            database.engine.dispose()


if __name__ == "__main__":
    main()
