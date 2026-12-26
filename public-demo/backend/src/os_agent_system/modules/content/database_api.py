from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ReviewBindingResult:
    binding_id: str
    status: str
    replayed: bool


class ContentDatabaseError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def approve_content_version(
    db: Session,
    *,
    content_version_id: str,
    teacher_user_id: str,
    workbook_sha256: str,
    assets_sha256: str,
    materialization_sha256: str,
    approval_file_sha256: str,
    request_id: str,
    raw_approval: str,
) -> None:
    if db.get_bind().dialect.name != "postgresql":
        raise ContentDatabaseError("content_approval_requires_postgresql")
    try:
        # The frozen SQL signature carries the digest, not the document. Transport
        # exact bytes as transaction-local untrusted input, validated/cleared in SQL.
        db.execute(
            text("SELECT set_config('content_api.approval_json', :raw, true)"),
            {"raw": raw_approval},
        )
        db.execute(
            text(
                "SELECT * FROM content_api.approve_content_version("
                ":version,:teacher,:workbook,:assets,:materialization,:approval,:request)"
            ),
            {
                "version": content_version_id,
                "teacher": teacher_user_id,
                "workbook": workbook_sha256,
                "assets": assets_sha256,
                "materialization": materialization_sha256,
                "approval": approval_file_sha256,
                "request": request_id,
            },
        ).one()
    except DBAPIError as error:
        message = getattr(getattr(error.orig, "diag", None), "message_primary", "")
        allowed = {
            "content_approval_invalid_record",
            "content_approval_teacher_denied",
            "content_approval_binding_missing",
            "content_approval_hash_mismatch",
            "content_approval_version_not_ready",
            "content_approval_record_conflict",
            "content_approval_decisions_incomplete",
            "content_approval_request_conflict",
            "content_approval_runtime_parameters_not_canonical",
        }
        code = message if message in allowed else "content_approval_database_unavailable"
        raise ContentDatabaseError(code) from error


def bind_course_current_review(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
    actor_user_id: str,
    request_id: str,
    exam_408: bool = False,
) -> ReviewBindingResult:
    """Use the PostgreSQL authority boundary; never fall back to ORM writes."""
    if db.get_bind().dialect.name != "postgresql":
        raise ContentDatabaseError("content_review_requires_postgresql")
    try:
        row = db.execute(
            text(
                (
                    "SELECT * FROM content_api.bind_exam_408_review("
                    if exam_408
                    else "SELECT * FROM content_api.bind_course_current_review("
                )
                + ":course_id, :content_version_id, :actor_user_id, :request_id)"
            ),
            {
                "course_id": course_id,
                "content_version_id": content_version_id,
                "actor_user_id": actor_user_id,
                "request_id": request_id,
            },
        ).one()
    except DBAPIError as error:
        code = getattr(error.orig, "sqlstate", None)
        # Do not expose raw SQL, database URLs or server diagnostics to the CLI.
        if code == "P0001":
            message = getattr(getattr(error.orig, "diag", None), "message_primary", "")
            allowed = {
                "content_review_invalid_request",
                "content_review_actor_denied",
                "content_review_course_unavailable",
                "content_review_version_not_ready",
                "content_review_request_conflict",
                "content_review_draft_conflict",
                "content_review_cross_course",
                "content_review_stale_request",
                "content_materialization_mismatch",
            }
            if message in allowed:
                raise ContentDatabaseError(message) from error
        raise ContentDatabaseError("content_review_database_unavailable") from error
    return ReviewBindingResult(row.binding_id, row.status, row.replayed)
