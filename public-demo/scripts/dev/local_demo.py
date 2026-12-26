"""Single-process, offline student session. Invoked by start.py."""

import argparse
import hashlib
import os
import secrets
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web/dist-national-candidate"
NOTICE = (
    "本机三课仅供体验。请只使用本次生成的虚构学生，不要填写个人资料。"
    "学习记录保存在本机临时目录，重新启动会新建课程。"
    "助教可核算题目，本次不连接在线模型，不发送邮件。"
)
sys.path[:0] = [str(ROOT / "backend/src"), str(Path(__file__).resolve().parent)]
for name in tuple(os.environ):
    if name.upper().startswith(("OS_AGENT_", "CONTEST_")):
        os.environ.pop(name)

import uvicorn
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from local_course import EMAIL, seed
from os_agent_system.core import config
from os_agent_system.core.database import Base, Database
from os_agent_system.modules import models  # noqa: F401
from os_agent_system.modules.qa import agent_memory_journal, agent_request_lock
from pydantic import SecretStr


def local_state(workspace):
    """Scope locks and forgetting records to the one process and one fresh student."""
    from os_agent_system.modules.learning import api as learning
    from os_agent_system.modules.qa import course_agent_service as agent

    history = [secrets.token_hex(32)]
    forgotten = [set(), set(), set()]
    guard, work, dispatch = Lock(), Lock(), Lock()

    class Journal(agent_memory_journal.MemoryJournal):
        def __init__(self, path, secret):
            if path != workspace / "local-session":
                raise agent_memory_journal.MemoryJournalError("unexpected_local_path")
            super().__init__(path, secret)

        def read(self, user_id):
            with guard:
                return agent_memory_journal.MemoryExclusions(
                    history[-1], frozenset(history), *(frozenset(group) for group in forgotten)
                )

        def forget(self, user_id, *, records=(), sources=(), conversations=()):
            with guard:
                for group, additions in zip(forgotten, (records, sources, conversations)):
                    group.update(additions)
                history.append(secrets.token_hex(32))

    class Locks:
        def __init__(self, root):
            if root != workspace:
                raise agent_request_lock.AgentWorkUnavailable("unexpected_local_path")

        def acquire_dispatch(self, owner, *, existing_only=False):
            if not dispatch.acquire(timeout=10):
                raise agent_request_lock.AgentWorkUnavailable("agent_dispatch_busy")
            return dispatch

        @contextmanager
        def hold(self, owner, purpose):
            if not work.acquire(blocking=False):
                raise agent_request_lock.AgentWorkBusy("agent_work_in_progress")
            try:
                yield
            finally:
                work.release()

    for module in (agent, learning):
        module.MemoryJournal = Journal
        module.AgentRequestLocks = Locks
    agent.NOTICE_TEXT = NOTICE
    agent.NOTICE_SHA256 = hashlib.sha256(NOTICE.encode()).hexdigest()


def create_preview(password):
    workspace = Path(tempfile.mkdtemp(prefix="os-tutor-")).resolve()
    database = Database(f"sqlite+pysqlite:///{workspace / 'course.sqlite3'}")
    Base.metadata.create_all(database.engine)
    with database.session_factory.begin() as session:
        student, stages = seed(session, password)
    notice = workspace / "notice.md"
    notice.write_bytes(NOTICE.encode())
    config.Settings.model_config["env_file"] = None
    settings = config.Settings(
        _env_file=None, environment="test", database_url=str(database.engine.url),
        cors_origins=[], auth_token_pepper=SecretStr(secrets.token_urlsafe(48)),
        pilot_consent_document_file=notice,
        pilot_consent_policy_sha256=hashlib.sha256(notice.read_bytes()).hexdigest(),
        learning_notice_only=True, learning_notice_file=notice,
        self_registration_closed=True, student_roster_required=False,
        beginner_stage_source_ids=stages, final_review_stage_source_ids=stages,
        final_review_anchor_stage_source_ids=stages, model_provider="disabled",
        global_qa_enabled=True, global_qa_allowed_user_ids=[student],
        global_qa_daily_budget_yuan=0, global_qa_memory_journal_file=workspace / "local-session",
        api_rate_limit_per_minute=1000,
    )
    # main constructs a default ASGI app at import time. Bind it to this session first.
    config.get_settings = lambda: settings
    local_state(workspace)
    from os_agent_system.main import create_app

    app = create_app(settings=settings, database=database)
    # This endpoint exists only inside the disposable, single-student process.
    # The standard login path still checks the password, roles and rate limits.
    from os_agent_system.core.dependencies import DbSession
    from os_agent_system.modules.identity.api import LoginRequest, login_account

    @app.post("/api/local/guest", include_in_schema=False)
    def guest(request: Request, db: DbSession):
        if (request.headers.get("origin") != "http://" + request.headers["host"]
                or request.headers.get("x-local-course") != "start"
                or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
            raise HTTPException(403)
        return login_account(LoginRequest(email=EMAIL, password=password), request, db)

    permitted = {
        ("POST", "/api/local/guest"),
        ("GET", "/api/v1/system/capabilities"),
        ("POST", "/api/v1/stages/assemble"), ("POST", "/api/v1/stages/assemble/fence"),
        ("POST", "/api/v1/stages/evaluate"),
        ("GET", "/api/v1/auth/session"), ("GET", "/api/v1/auth/registration-policy"),
        ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/pilot/policy"), ("GET", "/api/v1/pilot/status"),
    }

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "")
        path = request.url.path
        if host.split(":", 1)[0] != "127.0.0.1" or request.headers.get("origin", f"http://{host}") != f"http://{host}":
            return JSONResponse({"detail": "仅限本机同源访问"}, status_code=403)
        if path.startswith("/api/") and not (
            path.startswith("/api/v1/learning/") or (request.method, path) in permitted
        ):
            return JSONResponse({"detail": "本机体验未开放此操作"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/{requested_path:path}", include_in_schema=False)
    def frontend(requested_path: str):
        if requested_path.startswith(("api/", "judge")):
            raise HTTPException(404)
        path = (WEB / requested_path).resolve()
        if WEB.is_symlink() or not path.is_relative_to(WEB.resolve()):
            raise HTTPException(404)
        if path.is_file():
            return FileResponse(path)
        if requested_path.startswith(("assets/", "public-demos/")):
            raise HTTPException(404)
        return FileResponse(WEB / "index.html")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=4401)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    password = secrets.token_hex(8)
    app = create_preview(password)
    if args.check:
        from check_local_demo import check
        check(app, password)
        print("通过。本机登录、三课阅读、助教核算和访问限制均正常。")
        return
    print(f"打开 http://127.0.0.1:{args.port}/learn ，点击「进入示例课」。", flush=True)
    print("本机三课 · 仅供虚构练习。在线模型已关闭。按 Ctrl+C 停止。", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False,
                proxy_headers=False, log_level="warning")


if __name__ == "__main__":
    main()
