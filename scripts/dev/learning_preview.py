"""Run the normal learning application on loopback with existing synthetic data.

No judge entry, access-code login, production database, mail or paid model calls.
The same application and frontend components are used by student/teacher pages.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import uvicorn
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select

PROJECT = Path(__file__).resolve().parents[2]
FIXTURE = PROJECT / "competition-demo"
RUNTIME = FIXTURE / "runtime"
sys.path[:0] = [
    str(PROJECT / "backend/src"),
    str(FIXTURE),
    str(FIXTURE / "course-candidate"),
]

from fixture_files import (
    clone_private_file_once,
    database_identity,
    owned_regular,
    read_fixture_json,
)
from os_agent_system.core import config as configuration
from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import Course, LearningStage, User
from os_agent_system.modules.identity import api as identity_api
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal
from prepare_course_candidate import candidate_receipt


def learning_static_response(web: Path, requested_path: str):
    if requested_path.startswith("api/"):
        raise HTTPException(404)
    path = (web / requested_path).resolve()
    if not path.is_relative_to(web.resolve()):
        raise HTTPException(404)
    if path.is_file():
        cache = "public, max-age=31536000, immutable" if requested_path.startswith("assets/") else "no-store"
        return FileResponse(path, headers={"Cache-Control": cache})
    if requested_path.startswith(("assets/", "public-demos/")) or requested_path == "build-version.json":
        raise HTTPException(404)
    return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})


def _cpu_snapshot(source: Path, variant: str) -> Path:
    """Keep A/B clicks out of the original offline fixture and out of each other."""
    if variant not in ("before", "after"):
        raise ValueError("Unknown local preview")
    target = RUNTIME / f"cpu-scheduling-{variant}.sqlite3"
    # SQLite takes its own locks on the source; an exclusive flock on that
    # file would block the snapshot's reader on macOS.
    lock_path = RUNTIME / ".cpu-fork.lock"
    lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "r+b") as lock:
        owned_regular(lock_path)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not target.exists() and not target.is_symlink():
            # Take one SQLite-consistent snapshot, publish only after the copy is closed.
            with tempfile.NamedTemporaryFile(
                dir=RUNTIME, prefix=".cpu-snapshot-", delete=False
            ) as staging:
                copy = Path(staging.name)
            with (
                closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader,
                closing(sqlite3.connect(copy)) as writer,
            ):
                reader.backup(writer)
            copy.rename(target)
    database_identity(target, (source,))
    return target


def _fresh_student(with_teacher: bool = False) -> Path:
    """Fresh portable preview, without the original author's runtime or any external service."""
    import secrets

    from init_fixture import extract_verified_seed
    from os_agent_system.modules.content.materialization import content_materialization_sha256
    from os_agent_system.modules.content.models import ContentVersion, Enrollment, Role, UserRole
    from os_agent_system.modules.identity.auth import hash_password

    workspace = Path(tempfile.mkdtemp(prefix="student-", dir=RUNTIME))
    db_path = workspace / "course.sqlite3"
    extract_verified_seed(db_path)
    database = Database(f"sqlite+pysqlite:///{db_path}")
    try:
        with database.session_factory.begin() as session:
            for version in session.scalars(select(ContentVersion)):
                if version.materialization_sha256 != content_materialization_sha256(session, version.id):
                    raise RuntimeError("Synthetic course content checksum does not match")
            course = session.get(Course, "308cfdbc-785b-426a-bd04-e14fb70bface")
            role = session.scalar(select(Role).where(Role.code == "student"))
            if not course or not role or not course.current_content_version_id:
                raise RuntimeError("Synthetic course or student role unavailable")
            student = User(email="student@learning.invalid", display_name="体验学生",
                           password_hash=hash_password("LOCAL-ONLY-2026"))
            session.add(student)
            session.flush()
            session.add_all([
                UserRole(user_id=student.id, role_id=role.id, scope_type="course", scope_id=course.id),
                Enrollment(user_id=student.id, course_id=course.id, cohort_code="本机体验"),
            ])
            if with_teacher:
                teacher_role = session.scalar(select(Role).where(Role.code=="teacher"))
                if not teacher_role:
                    raise RuntimeError("Missing teacher role")
                teacher=User(email="teacher@learning.invalid",display_name="课程教师",
                             password_hash=hash_password("LOCAL-ONLY-2026"))
                session.add(teacher)
                session.flush()
                session.add(UserRole(user_id=teacher.id,role_id=teacher_role.id,
                                     scope_type="course",scope_id=course.id))
    finally:
        database.engine.dispose()
    pepper = secrets.token_urlsafe(48)
    fd = os.open(workspace / "preview-pepper.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(pepper)
    MemoryJournal(workspace / "study-tool-memory.jsonl", pepper).initialize()
    return workspace


def build_preview(*, before: bool = False, cpu_ui: str | None = None, for_tutor_copy: bool = False,
                  fresh: bool = False, library: bool = False):
    if library and not fresh:
        raise RuntimeError("Library preview requires an isolated fresh course")
    if fresh and (before or cpu_ui or for_tutor_copy):
        raise ValueError("Fresh previews are separate from existing workspaces")
    if for_tutor_copy and (before or cpu_ui):
        raise ValueError("Tutor copies use the current course only")
    if cpu_ui is not None and (before or cpu_ui not in ("before", "after")):
        raise ValueError("Choose one local comparison")
    if os.environ.get("CONTEST_LOCAL_UI_TEST") != "1" or any(
        os.environ.get(name) == "1"
        for name in (
            "CONTEST_DEMO_ENABLE_MODEL",
            "CONTEST_DEMO_ONLINE_COPY",
            "CONTEST_DEMO_SEPARATE_SESSIONS",
        )
    ):
        raise RuntimeError("Use only the existing offline synthetic learning fixture")
    for key in tuple(os.environ):
        if key.startswith("OS_AGENT_"):
            os.environ.pop(key)
    # main.py creates its ASGI default at import time. Disable dotenv defaults
    # here, then pin that bootstrap to verified synthetic settings before import.
    Settings.model_config["env_file"] = None
    if fresh:
        RUNTIME.mkdir(mode=0o700, exist_ok=True)
    meta = RUNTIME.lstat()
    if (
        not stat.S_ISDIR(meta.st_mode)
        or meta.st_uid != os.getuid()
        or stat.S_IMODE(meta.st_mode) != 0o700
    ):
        raise RuntimeError("Expected a private, owned fixture directory")
    workspace = _fresh_student(library) if fresh else RUNTIME
    db_path = workspace / (
        "course.sqlite3" if fresh else "judge-ui-test.sqlite3" if before else "judge-national-candidate.sqlite3"
    )
    aliases = (
        ()
        if before
        else (RUNTIME / "judge-ui-test.sqlite3", RUNTIME / "judge-demo.sqlite3")
    )
    database_identity(db_path, aliases)
    database = Database(f"sqlite+pysqlite:///{db_path}")
    course_id = "308cfdbc-785b-426a-bd04-e14fb70bface"
    assets = None
    with database.session_factory() as session:
        users = list(session.scalars(select(User)))
        if not users or any(
            not (user.email or "").endswith(".invalid") for user in users
        ):
            raise RuntimeError("Only existing synthetic users are accepted")
        user_ids = [user.id for user in users if user.status == "active"]
        course = session.get(Course, course_id)
        if not course:
            raise RuntimeError("Expected course missing")
        stages = list(
            session.scalars(
                select(LearningStage.source_id)
                .where(
                    LearningStage.content_version_id
                    == course.current_content_version_id
                )
                .order_by(LearningStage.stage_order)
            )
        )
        if not before and not fresh:
            receipt = read_fixture_json(RUNTIME / "national-course-candidate.json")
            if receipt != candidate_receipt(session, mounted_preview=receipt if for_tutor_copy else None):
                raise RuntimeError("Candidate receipt and actual course disagree")
            assets = RUNTIME / receipt["assets"]
    if cpu_ui:
        # Source is accepted only after all existing synthetic-data and receipt checks.
        database.engine.dispose()
        db_path = _cpu_snapshot(db_path, cpu_ui)
        database = Database(f"sqlite+pysqlite:///{db_path}")
        with database.session_factory() as session:
            if candidate_receipt(session) != receipt or any(
                not (user.email or "").endswith(".invalid")
                for user in session.scalars(select(User))
            ):
                raise RuntimeError("Unexpected CPU fixture")
    pepper = workspace / "preview-pepper.txt"
    owned_regular(pepper)
    notice = PROJECT / "config/privacy-notice.production.md"
    existing_policy = FIXTURE / "privacy-notice.md"
    policy_sha = hashlib.sha256(existing_policy.read_bytes()).hexdigest()
    journal_path = workspace / (
        "study-tool-memory.jsonl" if before or fresh else "national-study-tool-memory.jsonl"
    )
    if not before and not fresh:
        clone_private_file_once(RUNTIME / "study-tool-memory.jsonl", journal_path)
    if cpu_ui:
        snapshot_journal = RUNTIME / f"cpu-scheduling-{cpu_ui}.jsonl"
        clone_private_file_once(journal_path, snapshot_journal)
        journal_path = snapshot_journal
    owned_regular(journal_path)
    settings = Settings(
        _env_file=None,
        environment="test",
        course_library_dir=workspace/"library" if library else None,
        database_url=str(database.engine.url),
        cors_origins=[],
        content_assets=FIXTURE / "assets/beginner",
        content_asset_roots=[
            FIXTURE / "assets/exam408",
            FIXTURE / "assets/source",
            *([assets] if assets else []),
        ],
        auth_token_pepper_file=pepper,
        pilot_consent_version="privacy-notice-v2",
        pilot_consent_document_file=existing_policy,
        pilot_consent_policy_sha256=policy_sha,
        learning_notice_only=True,
        learning_notice_file=notice,
        self_registration_closed=True,
        student_roster_required=False,
        beginner_stage_source_ids=stages,
        final_review_stage_source_ids=stages,
        school_final_local_bank_enabled=True,
        school_final_course_id=course_id,
        school_final_topic_progress_enabled=True,
        teacher_final_progress_enabled=True,
        model_provider="disabled",
        model_api_key=None,
        model_api_key_file=None,
        auth_smtp_host="smtp.invalid",
        auth_smtp_user="",
        auth_smtp_auth_file=None,
        global_qa_enabled=True,
        global_qa_allowed_user_ids=user_ids,
        global_qa_daily_budget_yuan=0,
        global_qa_memory_journal_file=journal_path,
        api_rate_limit_per_minute=1000,
    )
    MemoryJournal(journal_path, settings.resolved_auth_token_pepper).read(
        "synthetic-startup-check"
    )

    def no_mail(*_args, **_kwargs):
        raise OSError("Outbound mail disabled in local learning fixture")

    identity_api._send_verification_email = no_mail

    def offline_settings() -> Settings:
        return settings

    configuration.get_settings = offline_settings
    from os_agent_system.main import create_app

    app = create_app(settings=settings, database=database)
    web = (
        (
            PROJECT.parent
            / ".planning/2026-12-02-national-upgrade/baseline-source/os-agent-system/web/dist"
        )
        if before
        else PROJECT / "web/dist-national-candidate"
    )
    if cpu_ui:
        web = PROJECT / "web" / f"dist-cpu-{cpu_ui}"
    if library:
        web = PROJECT / "web/dist-library"
    if web.is_symlink() or not (web / "index.html").is_file():
        raise RuntimeError("Build the normal application frontend first")

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.headers.get("host", "").split(":", 1)[0] not in {
            "127.0.0.1",
            "localhost",
        }:
            return JSONResponse(
                {"detail": {"code": "local_preview_only"}}, status_code=403
            )
        # No retired judge route or account/permission maintenance in this local
        # learning run. Authenticated normal course operations remain unchanged.
        if request.url.path.startswith("/judge"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        permitted_auth = {
            ("GET", "/api/v1/auth/session"),
            ("GET", "/api/v1/auth/registration-policy"),
            ("POST", "/api/v1/auth/login"),
            ("POST", "/api/v1/auth/logout"),
        }
        if request.url.path.startswith(("/api/v1/admin", "/api/v1/pilot/withdraw")) or (
            request.url.path.startswith("/api/v1/auth/")
            and (request.method, request.url.path) not in permitted_auth
        ):
            return JSONResponse(
                {"detail": {"code": "local_account_maintenance_disabled"}},
                status_code=403,
            )
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/{requested_path:path}", include_in_schema=False)
    def frontend(requested_path: str):
        return learning_static_response(web, requested_path)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--fresh", action="store_true", help="New isolated student with the bundled course seed")
    comparison.add_argument("--library",action="store_true",help="Fresh teacher and student course library")
    parser.add_argument("--library-live-calls",type=int,default=0)
    parser.add_argument("--library-model-source",type=Path,action="append",default=[],
                        help="Additional non-private material explicitly approved for model use")
    comparison.add_argument("--before-ui", action="store_true")
    comparison.add_argument("--cpu-ui", choices=("before", "after"))
    args = parser.parse_args()
    generate = None
    if args.library_live_calls:
        if not args.library or not 1<=args.library_live_calls<=100:
            parser.error("Use --library with 1 to 100 requests")
        from course_studio import provider
        generate,critic=provider(args.library_live_calls,with_critic=True)
    app=build_preview(before=args.before_ui, cpu_ui=args.cpu_ui, fresh=args.fresh or args.library,library=args.library)
    if generate:
        app.state.library_model_sources={hashlib.sha256(p.read_bytes()).hexdigest()
                                         for p in args.library_model_source}
        app.state.library_generate=generate
        app.state.library_author=generate
        app.state.library_critic=critic
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=4436 if args.library else 4401 if args.fresh else {"before": 4382, "after": 4383}.get(args.cpu_ui, 4380 if args.before_ui else 4381),
        access_log=False,
        log_level="warning",
    )
