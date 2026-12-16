from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from os_agent_system.core.rate_limit import enforce_qa_rate_limit
from os_agent_system.core.security import (
    ShortLivedCurrentPrincipal,
    require_production_security_ready,
)
from os_agent_system.modules.content.access import ContentVersionAccessError
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournalError
from os_agent_system.modules.qa.api import _require_prefixed_client_request_id
from os_agent_system.modules.qa.coach import Challenge, coach_events
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_contract import (
    AgentAsk,
    AgentPage,
    ImageAsk,
    StrictModel,
)
from os_agent_system.modules.qa.course_agent_service import CourseAgentService
from os_agent_system.modules.qa.study_tools import StudyProblem
from os_agent_system.modules.qa.vision import MAX_BODY
from os_agent_system.modules.qa.worksheet import Worksheet

router = APIRouter(
    prefix="/learning/global-qa",
    tags=["global-course-agent"],
    dependencies=[
        Depends(require_production_security_ready),
        Depends(enforce_qa_rate_limit),
    ],
)

_MODEL_WORKERS = 32
_MODEL_OUTSTANDING = 64
_MODEL_POOL_INIT_LOCK = threading.Lock()


class MemoryWorkers:
    """Bounded, process-local FIFO per owner, separate from the foreground pool."""

    def __init__(self) -> None:
        self.lanes = [
            (ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-memory"),
             threading.BoundedSemaphore(4))
            for _ in range(4)
        ]

    def submit(self, owner: str, task: Callable[[], None]) -> bool:
        worker, slots = self.lanes[hash(owner) % len(self.lanes)]
        if not slots.acquire(blocking=False):
            return False
        try:
            future = worker.submit(task)
        except RuntimeError:
            slots.release()
            return False
        future.add_done_callback(lambda _: slots.release())
        return True

    def shutdown(self) -> None:
        for worker, _ in self.lanes:
            worker.shutdown(wait=False, cancel_futures=True)
        for worker, _ in self.lanes:
            worker.shutdown(wait=True)


class PageRequest(StrictModel):
    page: AgentPage


class ListRequest(PageRequest):
    offset: int = Field(default=0, ge=0, le=100000)


class WorksheetRequest(PageRequest):
    worksheet: Worksheet
    confirmed: bool = Field(strict=True)


class WorkPlanRequest(PageRequest):
    skill: str = Field(pattern=r"^[A-Za-z]{2,12}$")
    action: Literal["start", "pass", "again", "cancel"]
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    remember: bool = Field(strict=True)


class SolveRequest(PageRequest):
    problem: StudyProblem


class CoachRequest(PageRequest):
    task: Challenge


class PictureConfirmation(PageRequest):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm_once: bool = Field(strict=True)


class PredictionRequest(PageRequest):
    turn_id: str = Field(min_length=1, max_length=36)
    prediction: bool | None = Field(strict=True)


class PracticeRequest(PageRequest):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    choice: int | None = Field(strict=True, ge=0, le=1)
    remember: bool = Field(strict=True)


class RevisitRequest(PredictionRequest):
    remember: bool = Field(strict=True)


class ConsentRequest(PageRequest):
    notice_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    granted: bool


class EditRequest(PageRequest):
    text: str = Field(min_length=1, max_length=240)


def _service(request: Request) -> CourseAgentService:
    return CourseAgentService(
        request.app.state.database.session_factory,
        request.app.state.model_gateway,
        request.app.state.settings,
        getattr(request.app.state, "course_agent_retriever", None),
    )


def _call(operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return operation()
    except CourseAgentError as error:
        raise HTTPException(
            error.status,
            detail={"code": error.code},
            headers={"Retry-After": "15"} if error.status == 429 else None,
        ) from None
    except MemoryJournalError:
        raise HTTPException(503, detail={"code": "global_qa_memory_unavailable"}) from None
    except ContentVersionAccessError:
        raise HTTPException(409, detail={"code": "content_generation_changed"}) from None
    except ValueError:
        raise HTTPException(422, detail={"code": "global_qa_context_invalid"}) from None


async def _call_model(
    request: Request, operation: Callable[[], dict[str, Any]]
) -> dict[str, Any]:
    # Waiting for a provider must not occupy the shared FastAPI worker pool
    # needed by learning, authentication and health requests.
    with _MODEL_POOL_INIT_LOCK:
        pool_state = getattr(request.app.state, "global_qa_workers", None)
        if pool_state is None:
            pool_state = (
                ThreadPoolExecutor(max_workers=_MODEL_WORKERS, thread_name_prefix="global-qa"),
                threading.BoundedSemaphore(_MODEL_OUTSTANDING),
            )
            request.app.state.global_qa_workers = pool_state
    executor, admission = pool_state
    if not admission.acquire(blocking=False):
        raise HTTPException(
            503,
            detail={"code": "global_qa_temporarily_unavailable"},
            headers={"Retry-After": "15"},
        )
    try:
        future = executor.submit(copy_context().run, _call, operation)
    except RuntimeError:
        admission.release()
        raise HTTPException(503, detail={"code": "global_qa_temporarily_unavailable"}) from None
    except BaseException:
        admission.release()
        raise
    # A cancelled queued request never runs; a running request retains its
    # slot until the worker really finishes, even if the client disconnects.
    future.add_done_callback(lambda _future: admission.release())
    return await asyncio.wrap_future(future)


@router.post("/context")
def context(
    payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).policy(principal, payload.page))


@router.post("/courses")
def courses(request: Request, principal: ShortLivedCurrentPrincipal) -> dict[str, Any]:
    return _call(lambda: _service(request).courses(principal))


@router.post("/consent")
def consent(
    payload: ConsentRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(
        lambda: _service(request).consent(
            principal, payload.page, payload.notice_sha256, payload.granted
        )
    )


@router.post("/ask")
async def ask(
    payload: AgentAsk,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    identifier = _require_prefixed_client_request_id(idempotency_key, "gqa:")
    service = _service(request)
    if request.app.state.settings.global_qa_background_memory:
        with _MODEL_POOL_INIT_LOCK:
            workers = getattr(request.app.state, "global_qa_memory_workers", None)
            if workers is None:
                workers = request.app.state.global_qa_memory_workers = MemoryWorkers()
        service.submit_memory = workers.submit
    return await _call_model(
        request, lambda: service.answer(principal, payload, identifier)
    )


@router.post("/confirm-image")
def confirm_image(
    payload: PictureConfirmation,
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    identifier = _require_prefixed_client_request_id(idempotency_key, "gqa:")
    if not payload.confirm_once:
        raise HTTPException(422, detail={"code": "global_qa_image_confirmation_required"})
    return _call(lambda: _service(request).confirm_image(
        principal, payload.page, identifier, payload.digest
    ))


@router.post("/ask-image")
async def ask_image(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    identifier = _require_prefixed_client_request_id(idempotency_key, "gqa:")
    # Validate privately: a normal FastAPI validation error can echo file contents.
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > MAX_BODY:
            raise HTTPException(413, detail={"code": "global_qa_image_too_large"})
        body.extend(part)
    try:
        payload = ImageAsk.model_validate_json(body)
    except ValueError:
        raise HTTPException(422, detail={"code": "global_qa_image_invalid"}) from None
    ticket = request.headers.get("X-Image-Confirmation", "")
    result = await _call_model(
        request, lambda: _service(request).answer(
            principal, payload, identifier, image_ticket=ticket
        )
    )
    # Old tabs cannot render a new sheet shape. Keep their original three types intact.
    sheet = result.get("worksheet")
    if (isinstance(sheet, dict) and sheet.get("kind") in ("cpu", "disk", "sync")
            and "worksheets=2" not in request.headers.get("accept", "")):
        result = {**result, "paragraphs": [{
            "kind": "clarification", "text": "当前页面不支持这类步骤，请更新页面后手动核对。",
            "evidence_ids": [],
        }]}
        result.pop("worksheet", None)
    return result


@router.post("/tools/check-worksheet")
async def check_worksheet(
    request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    # As with image submission, never reflect the student's input in validation errors.
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > MAX_BODY:
            raise HTTPException(413, detail={"code": "global_qa_image_too_large"})
        body.extend(part)
    try:
        payload = WorksheetRequest.model_validate_json(body)
        if not payload.confirmed:
            raise ValueError("please_confirm")
    except ValueError:
        raise HTTPException(422, detail={"code": "global_qa_worksheet_invalid"}) from None
    return await _call_model(request, lambda: _service(request).check_worksheet(
        principal, payload.page, payload.worksheet
    ))


@router.post("/tools/check-lesson")
def check_lesson(
    payload: PredictionRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).check_prediction(
        principal, payload.page, payload.turn_id, payload.prediction
    ))


@router.post("/memories/work-review")
def work_review(
    payload: WorkPlanRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    if not payload.remember:
        raise HTTPException(422, detail={"code": "global_qa_revisit_consent_required"})
    return _call(lambda: _service(request).update_work(
        principal, payload.page, payload.skill, payload.action, payload.key
    ))


@router.post("/memories/practice")
def practice(
    payload: PracticeRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    if not payload.remember:
        raise HTTPException(422, detail={"code": "global_qa_revisit_consent_required"})
    return _call(lambda: _service(request).practice_answer(
        principal, payload.page, payload.key, payload.choice
    ))


@router.post("/memories/revisit")
def revisit(
    payload: RevisitRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    if not payload.remember:
        raise HTTPException(422, detail={"code": "global_qa_revisit_consent_required"})
    return _call(lambda: _service(request).schedule_revisit(
        principal, payload.page, payload.turn_id, payload.prediction
    ))


@router.post("/tools/solve")
def solve(
    payload: SolveRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).solve_problem(principal, payload.page, payload.problem))


@router.post("/tools/coach")
def coach(
    payload: CoachRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> StreamingResponse:
    # Resolve scope and assessment restrictions before the first response byte.
    if payload.page.path_type != "beginner" or payload.page.formal_assessment:
        raise HTTPException(403, detail={"code": "global_qa_assessment_hints_only"})
    result = _call(
        lambda: _service(request).solve_problem(principal, payload.page, payload.task.problem)
    )
    events = coach_events(payload.task, result)
    return StreamingResponse(
        (json.dumps(event, ensure_ascii=False) + "\n" for event in events),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/conversations/list")
def conversations(
    payload: ListRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).conversations(principal, payload.page, payload.offset))


@router.post("/requests/{request_id}/read")
def request_status(
    request_id: str, payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    identifier = _require_prefixed_client_request_id("gqa:" + request_id, "gqa:")
    return _call(lambda: _service(request).request_status(principal, payload.page, identifier))


@router.post("/conversations/{identifier}/read")
def conversation(
    identifier: str, payload: ListRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(
        lambda: _service(request).conversation(principal, payload.page, identifier, payload.offset)
    )


@router.post("/conversations/{identifier}/forget")
def forget_conversation(
    identifier: str, payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).forget_conversation(principal, payload.page, identifier))


@router.post("/memories/list")
def memories(
    payload: ListRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).memories(principal, payload.page, payload.offset))


@router.patch("/memories/{identifier}")
def edit_memory(
    identifier: str, payload: EditRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    if not payload.text.strip():
        raise HTTPException(422, detail={"code": "global_qa_memory_text_empty"})
    return _call(
        lambda: _service(request).change_memory(principal, payload.page, identifier, payload.text)
    )


@router.post("/memories/{identifier}/forget")
def forget_memory(
    identifier: str, payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).change_memory(principal, payload.page, identifier, None))


@router.post("/turns/{identifier}/remember")
async def remember(
    identifier: str, payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return await _call_model(
        request, lambda: _service(request).summarize_memory(principal, payload.page, identifier)
    )


@router.post("/answer-history")
def answer_history(
    payload: PageRequest, request: Request, principal: ShortLivedCurrentPrincipal
) -> dict[str, Any]:
    return _call(lambda: _service(request).answer_history(principal, payload.page))
