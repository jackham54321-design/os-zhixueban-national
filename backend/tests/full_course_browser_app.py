from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import update

from os_agent_system.core.config import (
    DEFAULT_BEGINNER_STAGE_SOURCE_IDS,
    DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS,
    DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS,
    Settings,
)
from os_agent_system.core.database import Base, Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.main import create_app
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.access import bind_course_path_teacher_review
from os_agent_system.modules.content.approval import apply_teacher_approval
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    Question,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.pilot.models import PilotConsentEvent

PROJECT_ROOT = Path(__file__).resolve().parents[2]
KG_ROOT = PROJECT_ROOT.parent
PACKAGE_ROOT = PROJECT_ROOT / "outputs/20260830-original-408-full-course"
FULL_WORKBOOK = PACKAGE_ROOT / "original-408-operating-system-full-v1.xlsx"
FULL_ASSETS = PACKAGE_ROOT / "assets"
BASELINE_WORKBOOK = (
    KG_ROOT
    / "outputs/20260730-os-agent-retest-policy"
    / "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
BASELINE_ASSETS = (
    KG_ROOT / "outputs/20260715-os-agent-data-cleaning" / "操作系统课程智能体_清洗数据_v1.7.assets"
)
BASELINE_APPROVAL = (
    KG_ROOT / "outputs/20260730-os-agent-retest-policy" / "teacher-approval-v1.9.json"
)

FULL_COURSE_BROWSER_TOKEN = "osa_full408_browser_0123456789abcdef0123456789abcdef"
FULL_COURSE_BROWSER_PEPPER = "full408-browser-pepper-0123456789abcdef0123456789abcdef"
CONSENT_DOCUMENT = "# 原创 408 全课程浏览器验收\n\n仅用于本机确定性页面验收。\n"


def _require_new_isolated_database() -> Path:
    raw = os.environ.get("OS_AGENT_FULL408_BROWSER_DB", "")
    path = Path(raw)
    if not raw or not path.is_absolute():
        raise RuntimeError("OS_AGENT_FULL408_BROWSER_DB must be an absolute path")
    if path.exists() or path.is_symlink():
        raise RuntimeError("OS_AGENT_FULL408_BROWSER_DB must point to a new file")
    if not path.parent.is_dir():
        raise RuntimeError("OS_AGENT_FULL408_BROWSER_DB parent must exist")
    return path


def _require_browser_packages() -> None:
    required_files = (FULL_WORKBOOK, BASELINE_WORKBOOK, BASELINE_APPROVAL)
    required_directories = (FULL_ASSETS, BASELINE_ASSETS)
    if any(not path.is_file() for path in required_files) or any(
        not path.is_dir() for path in required_directories
    ):
        raise RuntimeError("full-course browser QA package is incomplete")


def create_browser_app() -> FastAPI:
    database_path = _require_new_isolated_database()
    _require_browser_packages()

    database = Database(f"sqlite+pysqlite:///{database_path}")
    Base.metadata.create_all(database.engine)

    with database.session_factory.begin() as session:
        baseline = stage_content_package(
            session,
            BASELINE_WORKBOOK,
            BASELINE_ASSETS,
            "v1.9",
        )
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, BASELINE_APPROVAL)
        session.execute(
            update(Question)
            .where(Question.content_version_id == baseline.content_version_id)
            .values(review_status="approved")
        )
        baseline_version = session.get(ContentVersion, baseline.content_version_id)
        if baseline_version is None:
            raise RuntimeError("browser navigation baseline is missing")
        baseline_version.status = "published"
        baseline_version.published_at = datetime.now(UTC)

    with database.session_factory.begin() as session:
        full_course = stage_content_package(
            session,
            FULL_WORKBOOK,
            FULL_ASSETS,
            "原创 408 操作系统全课程 · 本机页面验收",
        )

        student = User(display_name="原创 408 页面验收学生")
        binder = User(display_name="原创 408 页面验收管理员")
        course = Course(code="OS-FULL408-BROWSER", title="操作系统完整课程")
        student_role = Role(code="student", name="学生")
        admin_role = Role(code="admin", name="管理员")
        previewer_role = Role(code="content_previewer", name="内容预览者")
        session.add_all([student, binder, course, student_role, admin_role, previewer_role])
        session.flush()
        course.current_content_version_id = baseline.content_version_id
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=baseline.content_version_id,
                    status="active",
                ),
                UserRole(
                    user_id=student.id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                UserRole(
                    user_id=student.id,
                    role_id=previewer_role.id,
                    scope_type="content_version",
                    scope_id=full_course.content_version_id,
                ),
                UserRole(
                    user_id=binder.id,
                    role_id=admin_role.id,
                    scope_type="system",
                    scope_id=None,
                ),
                Enrollment(
                    user_id=student.id,
                    course_id=course.id,
                    learning_goal="exam_408",
                ),
                AccessToken(
                    user_id=student.id,
                    label="full408-browser",
                    token_digest=digest_access_token(
                        FULL_COURSE_BROWSER_TOKEN,
                        FULL_COURSE_BROWSER_PEPPER,
                    ),
                    expires_at=datetime.now(UTC) + timedelta(hours=4),
                ),
            ]
        )
        session.flush()
        binding = bind_course_path_teacher_review(
            session,
            course_id=course.id,
            content_version_id=full_course.content_version_id,
            actor_user_id=binder.id,
        )
        if binding.status != "draft":
            raise RuntimeError("full-course browser review binding is not a draft")
        student_id = student.id
        course_id = course.id

    consent_file = database_path.parent / "full408-browser-consent.md"
    consent_file.write_text(CONSENT_DOCUMENT, encoding="utf-8")
    policy_sha256 = hashlib.sha256(CONSENT_DOCUMENT.encode("utf-8")).hexdigest()
    with database.session_factory.begin() as session:
        session.add(
            PilotConsentEvent(
                user_id=student_id,
                consent_version="pilot-consent-v1",
                policy_sha256=policy_sha256,
                decision="granted",
                adult_confirmed=True,
                recorded_via="full408_browser_fixture",
            )
        )

    settings = Settings(
        environment="test",
        database_url=str(database.engine.url),
        cors_origins=[
            "http://127.0.0.1:5174",
            "http://localhost:5174",
        ],
        content_workbook=FULL_WORKBOOK,
        content_assets=FULL_ASSETS,
        auth_token_pepper=SecretStr(FULL_COURSE_BROWSER_PEPPER),
        pilot_consent_document_file=consent_file,
        pilot_consent_policy_sha256=policy_sha256,
        beginner_stage_source_ids=list(DEFAULT_BEGINNER_STAGE_SOURCE_IDS),
        final_review_stage_source_ids=list(DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS),
        final_review_anchor_stage_source_ids=list(DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS),
        exam_408_stage_source_ids=[],
        api_rate_limit_per_minute=5000,
        model_provider="disabled",
        model_api_key=None,
    )
    application = create_app(settings=settings, database=database)
    application.state.full408_browser_fixture = {
        "course_id": course_id,
        "content_version_id": full_course.content_version_id,
        "database_path": str(database_path),
    }
    return application
