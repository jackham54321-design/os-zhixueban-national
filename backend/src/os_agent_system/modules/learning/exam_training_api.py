from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse

from os_agent_system.core.rate_limit import enforce_short_lived_learning_rate_limit
from os_agent_system.core.security import (
    ShortLivedCurrentPrincipal,
    require_production_security_ready,
    require_short_lived_bearer_authentication,
)
from os_agent_system.modules.learning.exam_training import (
    DraftRequest,
    ExamTrainingError,
    ExamTrainingService,
    FeedbackRequest,
    PracticeCreateRequest,
    ReferenceViewRequest,
    SelfReviewRequest,
    SubmitRequest,
)

router = APIRouter(
    prefix="/learning/exam-408",
    tags=["exam-408-training"],
    dependencies=[
        Depends(require_short_lived_bearer_authentication),
        Depends(require_production_security_ready),
        Depends(enforce_short_lived_learning_rate_limit),
    ],
)


def _service(request: Request) -> ExamTrainingService:
    return ExamTrainingService(
        session_factory=request.app.state.database.session_factory,
        settings=request.app.state.settings,
        gateway=request.app.state.model_gateway,
    )


def _error(error: ExamTrainingError) -> HTTPException:
    return HTTPException(status_code=error.status, detail={"code": error.code})


@router.get("/catalog")
def catalog(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    course_id: str,
    content_version_id: str | None = None,
    year: int | None = Query(default=None),
    topic: str | None = Query(default=None),
    question_type: str | None = Query(default=None),
    answer_status: str | None = Query(default=None),
) -> object:
    try:
        return _service(request).catalog(
            principal,
            course_id=course_id,
            content_version_id=content_version_id,
            year=year,
            topic=topic,
            question_type=question_type,
            answer_status=answer_status,
        )
    except ExamTrainingError as error:
        raise _error(error) from None


@router.post("/practice-attempts")
def create_practice_attempt(
    request: Request, principal: ShortLivedCurrentPrincipal, payload: PracticeCreateRequest
) -> object:
    try:
        return _service(request).create_attempt(principal, payload)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.get("/practice-attempts/{attempt_id}")
def get_practice_attempt(
    request: Request, principal: ShortLivedCurrentPrincipal, attempt_id: str
) -> object:
    try:
        return _service(request).get_attempt(principal, attempt_id)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.get("/practice-attempts/{attempt_id}/assets/{asset_source_id}")
def get_practice_asset(
    request: Request, principal: ShortLivedCurrentPrincipal, attempt_id: str, asset_source_id: str
) -> FileResponse:
    from os_agent_system.modules.learning.api import (
        _content_asset_root_for_version,
        _resolve_content_asset_file,
        _sha256_asset_file,
        _verified_asset_media_type,
    )

    try:
        asset, version = _service(request).owned_asset(principal, attempt_id, asset_source_id)
    except ExamTrainingError as error:
        raise _error(error) from None
    path = _resolve_content_asset_file(
        _content_asset_root_for_version(request, version), asset.primary_relative_path
    )
    media_type = _verified_asset_media_type(path) if path else None
    if path is None or media_type is None or _sha256_asset_file(path) != asset.hash_manifest:
        raise HTTPException(404, detail={"code": "practice_asset_not_found"})
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{asset.hash_manifest}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/practice-attempts")
def list_practice_attempts(
    request: Request, principal: ShortLivedCurrentPrincipal, course_id: str
) -> object:
    try:
        return {"items": _service(request).list_attempts(principal, course_id)}
    except ExamTrainingError as error:
        raise _error(error) from None


@router.put("/practice-attempts/{attempt_id}/answers/{source_id}/draft")
def save_draft(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    attempt_id: str,
    source_id: str,
    payload: DraftRequest,
) -> object:
    try:
        return _service(request).save_draft(principal, attempt_id, source_id, payload)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.post("/practice-attempts/{attempt_id}/submit")
def submit_practice(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    attempt_id: str,
    payload: SubmitRequest,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> object:
    try:
        return _service(request).submit(principal, attempt_id, payload, idempotency_key or "")
    except ExamTrainingError as error:
        raise _error(error) from None


@router.post("/submissions/{submission_id}/self-review")
def self_review(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    submission_id: str,
    payload: SelfReviewRequest,
) -> object:
    try:
        return _service(request).self_review(principal, submission_id, payload)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.post("/submissions/{submission_id}/reference-view")
def mark_reference_view(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    submission_id: str,
    payload: ReferenceViewRequest,
) -> object:
    try:
        return _service(request).mark_reference_view(principal, submission_id, payload)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.get("/review-items")
def review_items(request: Request, principal: ShortLivedCurrentPrincipal, course_id: str) -> object:
    try:
        return {"items": _service(request).review_items(principal, course_id)}
    except ExamTrainingError as error:
        raise _error(error) from None


@router.post("/submissions/{submission_id}/feedback")
def feedback(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    submission_id: str,
    payload: FeedbackRequest,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> object:
    try:
        return _service(request).feedback(principal, submission_id, payload, idempotency_key or "")
    except ExamTrainingError as error:
        raise _error(error) from None


@router.get("/submissions/{submission_id}/verification")
def verify_submission(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    submission_id: str,
    question_source_id: Annotated[str, Query(min_length=1, max_length=64)],
) -> object:
    try:
        return _service(request).verification(principal, submission_id, question_source_id)
    except ExamTrainingError as error:
        raise _error(error) from None


@router.get("/feedback/{interaction_id}")
def get_feedback(
    request: Request, principal: ShortLivedCurrentPrincipal, interaction_id: str
) -> object:
    try:
        return _service(request).get_feedback(principal, interaction_id)
    except ExamTrainingError as error:
        raise _error(error) from None
