"""Course library mounted on the existing signed-in learning and teaching workspaces."""

from __future__ import annotations

import secrets
import subprocess
import time
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from os_agent_system.core.dependencies import DbSession
from os_agent_system.core.security import (
    CurrentPrincipal,
    require_production_security_ready,
    require_role_scope,
)
from os_agent_system.modules.learning.api import (
    _require_active_course,
    _require_navigation_authority,
)
from os_agent_system.modules.learning.models import StageAttempt

from .author import Unit, extract
from .classroom import Changed, Classroom
from .labs import LABS
from .library import Library, admitted, manifest, read_material, reviewed, search, teach
from .ods_profile import BOOK_HASH

router = APIRouter(
    prefix="/course-library/{scope}", dependencies=[Depends(require_production_security_ready)]
)


def install(app: FastAPI, folder: Path) -> None:
    if app.state.settings.environment not in ("development", "test"):
        raise RuntimeError("Requires local classroom environment")
    app.state.course_library = Library(folder)
    app.state.library_salt = secrets.token_hex(32)
    app.state.review_queue = {}
    app.state.review_lock = Lock()
    app.include_router(router, prefix="/api/v1")


class Ref(BaseModel):
    sha: str = Field(pattern="^[a-f0-9]{64}$")
    kind: Literal["book", "slides", "exercises"]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=60)
    files: list[Ref] = Field(default_factory=list, max_length=120)
    portable: bool = False
    split: bool = False
    revision: str = Field(default="", max_length=64)
    previous: str = Field(default="", max_length=64)
    units: list[Unit] = Field(default_factory=list, max_length=120)
    checked: list[int] = Field(default_factory=list, max_length=120)
    experiments: list[int] = Field(default_factory=list, max_length=120)


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["open", "search", "run", "answer", "read", "ask", "image", "generate"]
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    index: int = Field(default=0, ge=0, le=119)
    value: str = Field(default="", max_length=450)
    file: str = Field(default="", max_length=64)
    page: int = Field(default=0, ge=0)
    ticket: str = Field(default="", max_length=64)
    choice: int | None = Field(default=None, ge=0, le=1)
    approved_material: bool = False
    inspect: bool = False
    preserve: bool = False
    planned: bool = False
    cross_check: bool = False


def permitted(request: Request, sha: str) -> bool:
    return sha == BOOK_HASH or sha in getattr(request.app.state, "library_model_sources", ())


def library(request: Request) -> Library:
    obj = getattr(request.app.state, "course_library", None)
    if not isinstance(obj, Library) or request.app.state.settings.environment == "production":
        raise HTTPException(404)
    return obj


def teacher(scope: str, request: Request, db: DbSession, principal: CurrentPrincipal) -> str:
    library(request)
    require_role_scope(principal, "teacher", "course", scope)
    _require_active_course(db, scope)
    return principal.user_id


def learner(scope: str, request: Request, db: DbSession, principal: CurrentPrincipal) -> str:
    library(request)
    _require_navigation_authority(db, principal=principal, request=request, course_id=scope)
    if db.scalar(
        select(StageAttempt.id)
        .where(
            StageAttempt.user_id == principal.user_id,
            StageAttempt.course_id == scope,
            StageAttempt.completed_at.is_(None),
        )
        .limit(1)
    ):
        raise HTTPException(403, detail={"code": "assessment_in_progress"})
    return principal.user_id


Owner = Annotated[str, Depends(teacher)]
Student = Annotated[str, Depends(learner)]


def invalid() -> HTTPException:
    return HTTPException(422, detail={"code": "invalid_teaching_material"})


@router.post("/file")
async def upload(scope: str, request: Request, owner: Owner, name: str) -> dict[str, Any]:
    from starlette.concurrency import run_in_threadpool

    blob = bytearray()
    async for part in request.stream():
        if len(part) + len(blob) > 26_000_000:
            raise HTTPException(413)
        blob.extend(part)
    try:
        item = await run_in_threadpool(read_material, name, bytes(blob))
        library(request).put(scope, owner, item, bytes(blob))
        return dict(sha=item["sha"], name=name, pages=len(item["pages"]))
    except (
        ValueError,
        subprocess.SubprocessError,
        OSError,
        BadZipFile,
        ParseError,
        KeyError,
        RuntimeError,
    ) as e:
        raise invalid() from e


@router.post("/draft")
def draft(scope: str, request: Request, owner: Owner, form: Form) -> dict[str, Any]:
    lib = library(request)
    if len({f.sha for f in form.files}) != len(form.files):
        raise invalid()
    try:
        data = lib.draft(
            scope,
            owner,
            form.name,
            [r.model_dump() for r in form.files],
            form.portable,
            split=form.split,
        )
        rev = lib.store(scope, owner, data)
        previous = next((s["rev"] for s in lib.list(scope) if s["name"] == form.name), "")
        return dict(
            **manifest(data),
            guarded=bool(getattr(request.app.state, "library_critic", None)),
            verify=bool(form.portable and getattr(request.app.state, "library_author", None))
            and all(permitted(request, f["sha"]) for f in data["files"]),
            revision=rev,
            previous=previous,
            labs=list(LABS),
            generate=bool(getattr(request.app.state, "library_author", None))
            and all(permitted(request, c["book"]) for c in data["cards"]),
        )
    except (ValueError, IndexError) as e:
        raise invalid() from e


@router.post("/generate")
def generate(scope: str, request: Request, owner: Owner, task: Task) -> Unit:
    model = getattr(request.app.state, "library_author", None)
    if not model or task.action != "generate" or not task.approved_material:
        raise HTTPException(403)
    try:
        items = library(request).get(scope, task.revision, owner)["cards"]
        if not all(permitted(request, c["book"]) for c in items):
            raise HTTPException(403)
        if items[task.index].get("portable"):
            from .portable import compose

            return compose(items, task.index, model)
        u = items[task.index]["unit"]
        titles = [f"课程 / {c['unit']['title']}" for c in items]
        row = extract(
            dict(course="课程", title=u["title"], body=u["body"], source="教材"), titles, model
        )
        prerequisites = [items[titles.index(k)]["unit"] for k in row.requires]
        return Unit.model_validate(
            {
                **row.model_dump(),
                "course": u["course"],
                "title": u["title"],
                "source": u["source"],
                "requires": [p["course"] + " / " + p["title"] for p in prerequisites],
            }
        )
    except (IndexError, ValueError, RuntimeError, TimeoutError) as e:
        raise invalid() from e


@router.post("/standard-draft")
def standard_draft(scope: str, request: Request, owner: Owner, task: Task) -> dict[str, Any]:
    """Return the baseline before the optional, slower check. Do not accept user text for egress."""
    from .portable import compose

    model = getattr(request.app.state, "library_author", None)
    if not model or not task.approved_material or task.action != "generate":
        raise HTTPException(403)
    try:
        data = library(request).get(scope, task.revision, owner)
        if not data["cards"][task.index].get("portable") or not all(
            permitted(request, f["sha"]) for f in data["files"]
        ):
            raise HTTPException(403)
        unit = compose(data["cards"], task.index, model)
        ticket = secrets.token_hex(24)
        state = request.app.state
        with state.review_lock:
            pending = state.review_queue
            now = time.monotonic()
            while pending and (len(pending) >= 128 or next(iter(pending.values()))[0] <= now):
                pending.pop(next(iter(pending)))
            pending[(scope, owner, task.revision, task.index, ticket, task.cross_check)] = (
                now + 600,
                unit,
            )
        return dict(unit=unit, ticket=ticket)
    except (ValueError, RuntimeError, TimeoutError, OSError, IndexError, KeyError, TypeError) as e:
        raise invalid() from e


@router.post("/check-standard")
def check_standard(scope: str, request: Request, owner: Owner, task: Task) -> dict[str, Any]:
    from .guarded import enhance

    state = request.app.state
    model = getattr(state, "library_author", None)
    critic = getattr(state, "library_critic", None)
    if not model or not critic or not task.approved_material or task.action != "generate":
        raise HTTPException(403)
    with state.review_lock:
        value = state.review_queue.pop(
            (scope, owner, task.revision, task.index, task.ticket, task.cross_check), None
        )
    if not value or value[0] <= time.monotonic():
        raise HTTPException(409)
    data = library(request).get(scope, task.revision, owner)
    if not all(permitted(request, f["sha"]) for f in data["files"]):
        raise HTTPException(403)
    report = enhance(data, task.index, value[1], critic, model)
    if task.cross_check:
        from .screening import cross_check

        return cross_check(report, model)
    return report


@router.post("/verify")
def verify_draft(scope: str, request: Request, owner: Owner, task: Task) -> dict[str, Any]:
    from .verification import verified

    model = getattr(request.app.state, "library_author", None)
    if not model or task.action != "generate" or not task.approved_material:
        raise HTTPException(403)
    try:
        data = library(request).get(scope, task.revision, owner)
        if not data["cards"][task.index].get("portable") or not all(
            permitted(request, f["sha"]) for f in data["files"]
        ):
            raise HTTPException(403)
        if task.planned:
            from .blueprint import planned

            return planned(data, task.index, model)
        return verified(data, task.index, model, inspect=task.inspect, preserve=task.preserve)
    except (ValueError, RuntimeError, TimeoutError, IndexError, KeyError) as e:
        raise invalid() from e


@router.post("/approve")
def approve(scope: str, request: Request, owner: Owner, form: Form) -> dict[str, str]:
    lib = library(request)
    if not form.units or sorted(form.checked) != list(range(len(form.units))):
        raise invalid()
    try:
        approved = set(form.experiments)
        if any(i < 0 or i >= len(form.units) or not form.units[i].contrast for i in approved):
            raise invalid()
        units = [
            u if i in approved else u.model_copy(update={"contrast": None})
            for i, u in enumerate(form.units)
        ]
        data = reviewed(lib.get(scope, form.revision, owner), units)
        rev = lib.store(scope, owner, data)
        lib.release(scope, owner, rev, form.previous)
        return dict(revision=rev)
    except ValueError as e:
        raise invalid() from e


@router.get("/courses")
def courses(scope: str, request: Request, student: Student) -> list[dict[str, Any]]:
    return library(request).list(scope)


@router.post("/lesson")
def lesson(scope: str, request: Request, student: Student, task: Task) -> dict[str, Any]:
    lib = library(request)
    try:
        data = lib.get(scope, task.revision)
        card = data["cards"][task.index]
        if task.action in ("read", "image"):
            item = next(f for f in data["files"] if f["sha"] == task.file)
            if not admitted(card, item, task.page):
                raise HTTPException(403)
            if task.action == "image":
                return dict(image=lib.image(scope, task.revision, task.file, task.page))
            return dict(text=item["pages"][task.page])
        if task.action == "generate":
            raise HTTPException(403)
        units = [Unit.model_validate(c["unit"]) for c in data["cards"]]
        u = units[task.index]
        lab = LABS.get(u.lab)
        if task.action == "run":
            if not lab:
                raise invalid()
            return dict(frames=lab.run(task.value))
        if task.action in ("search", "ask"):
            if not task.value.strip():
                raise invalid()
            hits = search(data, task.index, task.value)
            result: dict[str, Any] = dict(hits=hits, mode="资料检索", text="")
            if task.action == "ask":
                model = getattr(request.app.state, "library_generate", None)
                if not model or not hits:
                    return result
                if not permitted(request, card["book"]) or hits[0]["kind"] != "book":
                    return result
                try:
                    result.update(teach(hits, task.value, model))
                except (ValueError, RuntimeError, TimeoutError):
                    result["mode"] = "讲解未通过校验，请核对原文"
            return result
        room = Classroom(units, lib.db)
        room.salt = request.app.state.library_salt
        subject = scope + "/" + student
        feedback = None
        if task.action == "answer":
            feedback = room.answer(subject, u.key, task.ticket, task.choice, int(time.time()))
        view = room.view(subject, u.key, True)
        return dict(
            view=view,
            feedback=feedback,
            files=[
                f
                for f, raw in zip(manifest(data)["files"], data["files"], strict=True)
                if admitted(card, raw, card["start"] if f["kind"] == "book" else 0)
            ],
            book=card["book"],
            start=card["start"],
            end=card["end"],
            slides=card["slides"],
            exercises=card["exercises"],
            ai=bool(getattr(request.app.state, "library_generate", None))
            and permitted(request, card["book"]),
        )
    except Changed as e:
        raise HTTPException(409) from e
    except (ValueError, IndexError, StopIteration, subprocess.SubprocessError, OSError) as e:
        raise invalid() from e
