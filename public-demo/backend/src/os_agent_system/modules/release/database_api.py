"""Narrow PostgreSQL transition calls; no ORM lifecycle-write fallback."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

OPERATIONS = (
    "enter_course_current_review", "publish_course_current", "disable_course_current",
    "restore_course_current", "rollback_course_current",
    "publish_exam_408", "disable_exam_408",
)


class ReleaseDatabaseError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class TransitionRequest:
    operation: str
    release_id: str
    course_id: str
    expected_pointer_version_id: str | None
    expected_active_binding_id: str | None
    expected_draft_binding_id: str | None
    source_content_version_id: str | None
    target_content_version_id: str
    workbook_sha256: str
    assets_sha256: str
    materialization_sha256: str
    approval_sha256: str | None
    authorization_sha256: str
    target_receipt_sha256: str
    expires_at: datetime
    paired_prepared_id: str | None
    request_id: str


def _require_postgresql(db: Session) -> None:
    if db.get_bind().dialect.name != "postgresql":
        raise ReleaseDatabaseError("release_requires_postgresql")


def _database_error(error: DBAPIError) -> ReleaseDatabaseError:
    message = getattr(getattr(error.orig, "diag", None), "message_primary", "")
    reasons = {
        "invalid_request", "context_required", "actor_denied", "course_unavailable",
        "pointer_drift", "binding_drift", "version_not_ready", "hash_mismatch",
        "authorization_conflict", "pair_invalid", "expired", "state_conflict",
        "receipt_mismatch", "target_drift", "armed_binding_mismatch", "no_current_binding",
        "content_pointer_conflict", "request_conflict", "not_found", "not_cancellable",
    }
    allowed = {prefix + reason for prefix in (
        "release_prepare_", "release_execute_", "release_cancel_",
    ) for reason in reasons}
    return ReleaseDatabaseError(message if message in allowed else "release_database_unavailable")


def prepare_transition(
    db: Session, request: TransitionRequest, *, publisher_user_id: str, approved_by: str,
) -> dict[str, Any]:
    _require_postgresql(db)
    parameters = asdict(request)
    try:
        db.execute(text("SELECT set_config('release_api.prepare_context', :context, true)"), {
            "context": json.dumps({
                "publisher_user_id": publisher_user_id, "approved_by": approved_by,
                "authorization_sha256": request.authorization_sha256,
            }),
        })
        row = db.execute(text(
            "SELECT * FROM release_api.prepare_course_current_transition("
            + ",".join(":" + field for field in parameters) + ")"
        ), parameters).mappings().one()
        receipt = db.execute(text(
            "SELECT receipt_json, receipt_sha256 FROM public.release_prepared_authorizations "
            "WHERE id=:id"
        ), {"id": row["prepared_id"]}).mappings().one()
        return dict(row) | dict(receipt)
    except DBAPIError as error:
        raise _database_error(error) from error


def execute_transition(
    db: Session, *, prepared_id: str, receipt_sha256: str, request_id: str,
) -> dict[str, Any]:
    _require_postgresql(db)
    try:
        result = dict(db.execute(text(
            "SELECT * FROM release_api.execute_course_current_transition(:id,:digest,:request)"
        ), {"id": prepared_id, "digest": receipt_sha256, "request": request_id}).mappings().one())
        # The immutable pair digest must come from the database, not another
        # local file claiming to be the armed recovery handle. These columns
        # already have narrow SELECT grants; no mutation privilege is added.
        receipt_json = db.execute(text(
            "SELECT receipt_json FROM public.release_prepared_authorizations "
            "WHERE id=:id AND receipt_sha256=:digest"
        ), {"id": prepared_id, "digest": receipt_sha256}).scalar_one()
        paired_id = json.loads(receipt_json)["paired_prepared_id"]
        paired_digest = None
        paired_state = paired_binding = None
        if paired_id is not None:
            pair = db.execute(text(
                "SELECT receipt_sha256, state, armed_binding_id "
                "FROM public.release_prepared_authorizations WHERE id=:id"
            ), {"id": paired_id}).mappings().one()
            paired_digest = pair["receipt_sha256"]
            paired_state, paired_binding = pair["state"], pair["armed_binding_id"]
        return result | {
            "prepared_id": prepared_id, "prepared_receipt_sha256": receipt_sha256,
            "paired_prepared_id": paired_id, "paired_disable_receipt_sha256": paired_digest,
            "paired_disable_state": paired_state, "paired_disable_binding_id": paired_binding,
        }
    except DBAPIError as error:
        raise _database_error(error) from error


def cancel_transition(db: Session, *, prepared_id: str, request_id: str) -> dict[str, Any]:
    _require_postgresql(db)
    try:
        return dict(db.execute(text(
            "SELECT * FROM release_api.cancel_course_current_transition(:id,:request)"
        ), {"id": prepared_id, "request": request_id}).mappings().one())
    except DBAPIError as error:
        raise _database_error(error) from error
