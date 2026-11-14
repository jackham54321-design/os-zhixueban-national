from __future__ import annotations

from typing import Annotated, Literal
from uuid import RFC_4122, UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from os_agent_system.core.rate_limit import enforce_qa_rate_limit
from os_agent_system.core.security import (
    ShortLivedCurrentPrincipal,
    require_production_security_ready,
)
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.qa.record_course_service import RecordCourseQaService
from os_agent_system.modules.qa.record_service import RecordQaService
from os_agent_system.modules.qa.schemas import (
    QaAnswerRead,
    QaAskRecordRequest,
    QaAskRequest,
    QaCommand,
    QaMemoryListRead,
    QaPreviousTurn,
    RecordQaCommand,
)
from os_agent_system.modules.qa.service import QaService, QaServiceError

router = APIRouter(
    tags=["qa"],
    dependencies=[
        Depends(require_production_security_ready),
        Depends(enforce_qa_rate_limit),
    ],
)


def _invalid_client_request_id() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": "client_request_id_invalid"},
    )


def _require_prefixed_client_request_id(value: str | None, prefix: str) -> str:
    if value is None or not value.startswith(prefix):
        raise _invalid_client_request_id()
    candidate = value.removeprefix(prefix)
    try:
        parsed = UUID(candidate)
    except (ValueError, AttributeError):
        raise _invalid_client_request_id() from None
    if (
        candidate != str(parsed)
        or parsed.variant != RFC_4122
        or parsed.version not in {1, 2, 3, 4, 5}
    ):
        raise _invalid_client_request_id()
    return value


def _require_client_request_id(value: str | None) -> str:
    return _require_prefixed_client_request_id(value, "qa:")


def _service_error(error: QaServiceError) -> HTTPException:
    direct_mappings = {
        "invalid_access_token": (
            status.HTTP_401_UNAUTHORIZED,
            "invalid_access_token",
        ),
        "pilot_consent_withdrawn": (
            status.HTTP_403_FORBIDDEN,
            "pilot_consent_withdrawn",
        ),
        "pilot_consent_required": (
            status.HTTP_403_FORBIDDEN,
            "pilot_consent_required",
        ),
        "active_enrollment_required": (
            status.HTTP_403_FORBIDDEN,
            "active_enrollment_required",
        ),
        "role_scope_required": (
            status.HTTP_403_FORBIDDEN,
            "role_scope_required",
        ),
        "course_not_found": (status.HTTP_404_NOT_FOUND, "course_not_found"),
        "stage_not_found": (status.HTTP_404_NOT_FOUND, "stage_not_found"),
        "point_not_in_stage": (
            status.HTTP_404_NOT_FOUND,
            "point_not_in_stage",
        ),
        "content_version_not_found": (
            status.HTTP_409_CONFLICT,
            "content_version_changed",
        ),
        "content_version_changed": (
            status.HTTP_409_CONFLICT,
            "content_version_changed",
        ),
        "content_generation_changed": (
            status.HTTP_409_CONFLICT,
            "content_generation_changed",
        ),
        "exam_408_scope_incomplete": (
            status.HTTP_409_CONFLICT,
            "exam_408_scope_incomplete",
        ),
        "qa_request_in_progress": (
            status.HTTP_409_CONFLICT,
            "qa_request_in_progress",
        ),
        "client_request_id_conflict": (
            status.HTTP_409_CONFLICT,
            "client_request_id_conflict",
        ),
        "client_request_id_invalid": (
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "client_request_id_invalid",
        ),
        "qa_question_invalid": (
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "qa_question_invalid",
        ),
        "content_version_not_published": (
            status.HTTP_409_CONFLICT,
            "content_version_not_published",
        ),
        "teacher_review_read_only": (
            status.HTTP_409_CONFLICT,
            "teacher_review_read_only",
        ),
        "qa_context_invalid": (
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "qa_context_invalid",
        ),
        "qa_memory_not_found": (
            status.HTTP_404_NOT_FOUND,
            "qa_memory_not_found",
        ),
        "qa_model_response_invalid": (
            status.HTTP_502_BAD_GATEWAY,
            "qa_model_response_invalid",
        ),
        "provider_timeout": (
            status.HTTP_504_GATEWAY_TIMEOUT,
            "qa_service_unavailable",
        ),
    }
    status_code, public_code = direct_mappings.get(
        error.code,
        (status.HTTP_503_SERVICE_UNAVAILABLE, "qa_service_unavailable"),
    )
    headers = None
    if error.retry_after_seconds is not None:
        headers = {"Retry-After": str(error.retry_after_seconds)}
    if status_code == status.HTTP_401_UNAUTHORIZED:
        headers = {**(headers or {}), "WWW-Authenticate": "Bearer"}
    return HTTPException(
        status_code=status_code,
        detail={"code": public_code},
        headers=headers,
    )


@router.post(
    "/learning/knowledge-points/{point_source_id}/qa",
    response_model=QaAnswerRead,
)
def answer_current_knowledge_point(
    point_source_id: str,
    payload: QaAskRequest,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    client_request_id: Annotated[
        str | None,
        Header(alias="Idempotency-Key"),
    ] = None,
) -> QaAnswerRead:
    resolved_request_id = _require_client_request_id(client_request_id)
    gateway = request.app.state.model_gateway
    if isinstance(gateway, DisabledModelGateway):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "qa_service_unavailable"},
        )
    service = QaService(
        session_factory=request.app.state.database.session_factory,
        gateway=gateway,
        settings=request.app.state.settings,
    )
    try:
        return service.answer(
            QaCommand(
                user_id=principal.user_id,
                access_token_id=principal.access_token_id,
                client_request_id=resolved_request_id,
                course_id=payload.course_id,
                content_version_id=payload.content_version_id,
                course_path_binding_id=payload.course_path_binding_id,
                stage_source_id=payload.stage_source_id,
                point_source_id=point_source_id,
                question=payload.question,
                path_type=payload.path_type,
                previous_turns=tuple(
                    QaPreviousTurn(
                        client_request_id=turn.client_request_id,
                        question=turn.question,
                    )
                    for turn in payload.previous_turns
                ),
            )
        )
    except QaServiceError as error:
        raise _service_error(error) from None


@router.get("/learning/qa/memory", response_model=QaMemoryListRead)
def list_knowledge_point_qa_memory(
    course_id: str,
    content_version_id: str,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
    chapter: Annotated[str | None, Query(max_length=120)] = None,
    point_source_id: Annotated[str | None, Query(max_length=64)] = None,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    offset: Annotated[int, Query(ge=0, le=5000)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
) -> QaMemoryListRead:
    service = QaService(
        session_factory=request.app.state.database.session_factory,
        gateway=request.app.state.model_gateway,
        settings=request.app.state.settings,
    )
    try:
        return service.list_memory(
            user_id=principal.user_id,
            access_token_id=principal.access_token_id,
            course_id=course_id,
            content_version_id=content_version_id,
            path_type=path_type,
            chapter=chapter,
            point_source_id=point_source_id,
            keyword=keyword,
            offset=offset,
            limit=limit,
        )
    except QaServiceError as error:
        raise _service_error(error) from None


@router.get("/learning/qa/memory/{interaction_id}", response_model=QaAnswerRead)
def read_knowledge_point_qa_memory(
    interaction_id: str,
    course_id: str,
    content_version_id: str,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
) -> QaAnswerRead:
    service = QaService(
        session_factory=request.app.state.database.session_factory,
        gateway=request.app.state.model_gateway,
        settings=request.app.state.settings,
    )
    try:
        return service.read_memory(
            user_id=principal.user_id, access_token_id=principal.access_token_id,
            course_id=course_id, content_version_id=content_version_id,
            path_type=path_type, interaction_id=interaction_id,
        )
    except QaServiceError as error:
        raise _service_error(error) from None


@router.delete(
    "/learning/qa/memory/{interaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def forget_knowledge_point_qa_memory(
    interaction_id: str,
    course_id: str,
    content_version_id: str,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
) -> None:
    service = QaService(
        session_factory=request.app.state.database.session_factory,
        gateway=request.app.state.model_gateway,
        settings=request.app.state.settings,
    )
    try:
        service.forget_memory(
            user_id=principal.user_id,
            access_token_id=principal.access_token_id,
            course_id=course_id,
            content_version_id=content_version_id,
            path_type=path_type,
            interaction_id=interaction_id,
        )
    except QaServiceError as error:
        raise _service_error(error) from None


@router.post("/learning/record/qa", response_model=QaAnswerRead)
def answer_learning_record_question(
    payload: QaAskRecordRequest,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    client_request_id: Annotated[
        str | None,
        Header(alias="Idempotency-Key"),
    ] = None,
) -> QaAnswerRead:
    resolved_request_id = _require_prefixed_client_request_id(
        client_request_id,
        "record-qa:",
    )
    gateway = request.app.state.model_gateway
    if isinstance(gateway, DisabledModelGateway):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "qa_service_unavailable"},
        )
    service = RecordQaService(
        session_factory=request.app.state.database.session_factory,
        gateway=gateway,
        settings=request.app.state.settings,
    )
    try:
        return service.answer(
            RecordQaCommand(
                user_id=principal.user_id,
                access_token_id=principal.access_token_id,
                client_request_id=resolved_request_id,
                course_id=payload.course_id,
                question=payload.question,
            )
        )
    except QaServiceError as error:
        raise _service_error(error) from None


@router.post("/learning/record/course-qa", response_model=QaAnswerRead)
def answer_learning_record_course_question(
    payload: QaAskRecordRequest,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    client_request_id: Annotated[
        str | None,
        Header(alias="Idempotency-Key"),
    ] = None,
) -> QaAnswerRead:
    resolved_request_id = _require_prefixed_client_request_id(
        client_request_id,
        "record-course-qa:",
    )
    gateway = request.app.state.model_gateway
    if isinstance(gateway, DisabledModelGateway):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "qa_service_unavailable"},
        )
    service = RecordCourseQaService(
        session_factory=request.app.state.database.session_factory,
        gateway=gateway,
        settings=request.app.state.settings,
    )
    try:
        return service.answer(
            RecordQaCommand(
                user_id=principal.user_id,
                access_token_id=principal.access_token_id,
                client_request_id=resolved_request_id,
                course_id=payload.course_id,
                question=payload.question,
            )
        )
    except QaServiceError as error:
        raise _service_error(error) from None
