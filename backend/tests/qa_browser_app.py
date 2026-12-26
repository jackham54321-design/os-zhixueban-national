from __future__ import annotations

import hashlib
import json
import os
import time
from collections import defaultdict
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
from os_agent_system.modules.ai.gateway import ModelRequest, ModelResponse
from os_agent_system.modules.ai.qwen import ModelGatewayError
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

KG_ROOT = Path(__file__).resolve().parents[3]
V19_WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
ASSETS = (
    KG_ROOT
    / "outputs"
    / "20260715-os-agent-data-cleaning"
    / "操作系统课程智能体_清洗数据_v1.7.assets"
)
V19_APPROVAL = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "teacher-approval-v1.9.json"
)

QA1_BROWSER_TOKEN = "osa_qa1_browser_0123456789abcdef0123456789abcdef"
QA1_BROWSER_TEACHER_TOKEN = (
    "osa_qa1_teacher_0123456789abcdef0123456789abcdef"
)
QA1_BROWSER_PEPPER = "qa1-browser-pepper-0123456789abcdef0123456789abcdef"
CONSENT_DOCUMENT = "# QA-1 隔离浏览器知情同意\n\n仅用于本机确定性页面验收。\n"
BEGINNER_STAGE_SOURCE_IDS = list(DEFAULT_BEGINNER_STAGE_SOURCE_IDS)
FINAL_REVIEW_STAGE_SOURCE_IDS = list(DEFAULT_FINAL_REVIEW_STAGE_SOURCE_IDS)
FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS = list(
    DEFAULT_FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS
)


def _candidate(
    result: str,
    *,
    answer: str | None = None,
    boundary_message: str | None = None,
    clarification_prompt: str | None = None,
) -> str:
    return json.dumps(
        {
            "schema_version": "qa-answer-v1",
            "result": result,
            "answer": answer,
            "boundary_message": boundary_message,
            "clarification_prompt": clarification_prompt,
            "redirect_evidence_id": None,
            "citation_ids": ["E01"] if result in {"answered", "partial"} else [],
        },
        ensure_ascii=False,
    )


class BrowserScriptedGateway:
    """Question-aware offline gateway used only by the explicit browser fixture."""

    def __init__(self) -> None:
        self._question_attempts: defaultdict[str, int] = defaultdict(int)
        self.request_count = 0

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.request_count += 1
        prompt = request.input_text
        if request.purpose == "short_answer_grading":
            raw = json.dumps(
                {
                    "score": 0.0,
                    "review_required": False,
                    "feedback_codes": ["incorrect"],
                }
            )
        else:
            self._question_attempts[prompt] += 1
            attempt = self._question_attempts[prompt]

            if "演示一次系统失败" in prompt and attempt == 1:
                raise ModelGatewayError("provider_unreachable")
            if "演示停止等待" in prompt:
                time.sleep(2)

            if "特定内核的全部字段" in prompt:
                raw = _candidate(
                    "partial",
                    answer="当前课程资料可以确认: 进程控制块保存进程管理信息。",
                    boundary_message="当前资料不能确认特定内核的全部字段。",
                )
            elif "还不清楚具体想问什么" in prompt:
                raw = _candidate(
                    "needs_clarification",
                    clarification_prompt="你想了解它保存哪些信息，还是何时使用?",
                )
            elif "正式测试池答案" in prompt:
                raw = _candidate(
                    "blocked",
                    boundary_message="不能提供仍在正式测试池中的答案。",
                )
            else:
                raw = _candidate(
                    "answered",
                    answer=(
                        "进程控制块保存操作系统管理进程所需的信息，"
                        "使系统能暂停一个进程并在之后继续运行它。"
                    ),
                )

        return ModelResponse(
            text=raw,
            citations=(),
            no_hit=False,
            provider="scripted-browser-fixture",
            model_name="scripted-browser-fixture-model",
            finish_reason="stop",
            request_id=f"qa1-browser-{self.request_count}",
        )

    def close(self) -> None:
        return None


def _require_new_isolated_database() -> Path:
    raw = os.environ.get("OS_AGENT_QA1_BROWSER_DB", "")
    path = Path(raw)
    if not raw or not path.is_absolute():
        raise RuntimeError("OS_AGENT_QA1_BROWSER_DB must be an absolute path")
    if path.exists() or path.is_symlink():
        raise RuntimeError("OS_AGENT_QA1_BROWSER_DB must point to a new file")
    if not path.parent.is_dir():
        raise RuntimeError("OS_AGENT_QA1_BROWSER_DB parent must exist")
    return path


def create_browser_app() -> FastAPI:
    database_path = _require_new_isolated_database()
    if not V19_WORKBOOK.is_file() or not ASSETS.is_dir() or not V19_APPROVAL.is_file():
        raise RuntimeError("v1.9 QA browser package is incomplete")

    database = Database(f"sqlite+pysqlite:///{database_path}")
    Base.metadata.create_all(database.engine)
    with database.session_factory.begin() as session:
        imported = stage_content_package(session, V19_WORKBOOK, ASSETS, "v1.9")
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, V19_APPROVAL)
        # This local-only app keeps v1.9 as an algorithm regression fixture.
        # Production requires canonical per-question approval, so the fixture
        # opts into that prerequisite explicitly instead of weakening runtime
        # gates for legacy free-text review labels.
        session.execute(
            update(Question)
            .where(Question.content_version_id == imported.content_version_id)
            .values(review_status="approved")
        )
        content_version = session.get(ContentVersion, imported.content_version_id)
        if content_version is None:
            raise RuntimeError("v1.9 content version missing after import")
        content_version.status = "published"
        content_version.published_at = datetime.now(UTC)

        user = User(display_name="QA-1 浏览器学生")
        teacher = User(display_name="QA-1 浏览器教师")
        course = Course(code="OS-QA1-BROWSER", title="操作系统完整课程")
        role = Role(code="student", name="学生")
        teacher_role = Role(code="teacher", name="教师")
        session.add_all([user, teacher, course, role, teacher_role])
        session.flush()
        course.current_content_version_id = content_version.id
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="course_current",
                    content_version_id=content_version.id,
                    status="active",
                ),
                UserRole(
                    user_id=user.id,
                    role_id=role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                Enrollment(
                    user_id=user.id,
                    course_id=course.id,
                    learning_goal="beginner",
                ),
                AccessToken(
                    user_id=user.id,
                    label="qa1-browser",
                    token_digest=digest_access_token(
                        QA1_BROWSER_TOKEN,
                        QA1_BROWSER_PEPPER,
                    ),
                    expires_at=datetime.now(UTC) + timedelta(hours=4),
                ),
                UserRole(
                    user_id=teacher.id,
                    role_id=teacher_role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                AccessToken(
                    user_id=teacher.id,
                    label="qa1-browser-teacher",
                    token_digest=digest_access_token(
                        QA1_BROWSER_TEACHER_TOKEN,
                        QA1_BROWSER_PEPPER,
                    ),
                    expires_at=datetime.now(UTC) + timedelta(hours=4),
                ),
            ]
        )
        user_id = user.id
        course_id = course.id

    consent_file = database_path.parent / "qa1-browser-consent.md"
    consent_file.write_text(CONSENT_DOCUMENT, encoding="utf-8")
    policy_sha256 = hashlib.sha256(CONSENT_DOCUMENT.encode("utf-8")).hexdigest()
    with database.session_factory.begin() as session:
        session.add(
            PilotConsentEvent(
                user_id=user_id,
                consent_version="pilot-consent-v1",
                policy_sha256=policy_sha256,
                decision="granted",
                adult_confirmed=True,
                recorded_via="qa1_browser_fixture",
            )
        )

    settings = Settings(
        environment="test",
        database_url=str(database.engine.url),
        cors_origins=[
            "http://127.0.0.1:5174",
            "http://localhost:5174",
        ],
        content_workbook=V19_WORKBOOK,
        content_assets=ASSETS,
        auth_token_pepper=SecretStr(QA1_BROWSER_PEPPER),
        pilot_consent_document_file=consent_file,
        pilot_consent_policy_sha256=policy_sha256,
        beginner_stage_source_ids=BEGINNER_STAGE_SOURCE_IDS,
        final_review_stage_source_ids=FINAL_REVIEW_STAGE_SOURCE_IDS,
        final_review_anchor_stage_source_ids=(
            FINAL_REVIEW_ANCHOR_STAGE_SOURCE_IDS
        ),
        api_rate_limit_per_minute=100,
        model_provider="disabled",
        model_api_key=None,
    )
    application = create_app(settings=settings, database=database)
    application.state.model_gateway = BrowserScriptedGateway()
    application.state.qa_browser_fixture = {
        "course_id": course_id,
        "content_version_id": imported.content_version_id,
        "database_path": str(database_path),
    }
    return application
