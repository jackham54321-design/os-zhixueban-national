"""Local, single-operator student application. The authoring CLI is a separate process."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .classroom import Changed, Classroom
from .labs import LABS

ROOT = Path(__file__).parent


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["open", "ask", "run", "answer"]
    lesson: str = Field(default="", max_length=1100)
    cross: bool = False
    live: bool = False
    value: str = Field(default="", max_length=600)
    ticket: str = Field(default="", max_length=64)
    choice: int | None = Field(default=None, ge=0, le=1)


def application(room: Classroom, secret: bytes) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    cookie = "cs_learner_" + hashlib.sha256(secret).hexdigest()[:12]

    def signed(uid: str) -> str:
        return hmac.new(secret, uid.encode(), hashlib.sha256).hexdigest()

    def identity(request: Request) -> str:
        uid, _, tag = request.cookies.get(cookie, "").partition(".")
        if len(uid) == 32 and tag.isascii() and hmac.compare_digest(tag, signed(uid)):
            return uid
        return ""

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'; object-src 'none'"
        )
        return response

    @app.get("/")
    def home(request: Request) -> FileResponse:
        response = FileResponse(ROOT / "classroom.html")
        if not identity(request):
            uid = secrets.token_hex(16)
            response.set_cookie(
                cookie, uid + "." + signed(uid), httponly=True, samesite="strict", max_age=2592000
            )
        return response

    @app.get("/classroom.js")
    def script() -> FileResponse:
        return FileResponse(ROOT / "classroom.js", media_type="application/javascript")

    @app.get("/classroom.css")
    def styles() -> FileResponse:
        return FileResponse(ROOT / "classroom.css", media_type="text/css")

    @app.post("/lesson")
    def lesson(request: Request, payload: Action) -> dict[str, Any]:
        uid = identity(request)
        if not uid or request.headers.get("origin") != str(request.base_url).rstrip("/"):
            raise HTTPException(403)
        key = payload.lesson or next(iter(room.units))
        if key not in room.units:
            raise HTTPException(404)
        try:
            if payload.action == "ask":
                if not payload.value.strip():
                    raise ValueError("请先写下想问的问题")
                return room.ask(uid, key, payload.value, payload.live)
            if payload.action == "run":
                lab = LABS.get(room.units[key].lab)
                if not lab:
                    raise ValueError("本节无实验")
                return dict(frames=lab.run(payload.value))
            if payload.action == "answer":
                import time

                feedback = room.answer(uid, key, payload.ticket, payload.choice, int(time.time()))
                return dict(**room.view(uid, key, payload.cross), feedback=feedback)
            return room.view(uid, key, payload.cross)
        except Changed as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app
