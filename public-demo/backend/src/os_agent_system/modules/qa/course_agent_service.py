# Chinese punctuation is intentional in user-facing context descriptions.
# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from os_agent_system.core.config import Settings
from os_agent_system.core.security import Principal
from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.ai.gateway import DisabledModelGateway, ModelGateway, ModelRequest
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayConfigurationError, ModelGatewayError
from os_agent_system.modules.content.models import (
    Course,
    Enrollment,
    KnowledgePoint,
    Role,
    UserRole,
)
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.learning.exam_training_models import ExamPracticeAttempt
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    QuestionAttempt,
    StageAttempt,
)
from os_agent_system.modules.pilot.models import DataDeletionRequest
from os_agent_system.modules.qa import (
    daily,
    intent,
    question_conditions,
    tutor_constraints,
    tutor_practice,
    work_plan,
)
from os_agent_system.modules.qa.agent_memory_journal import MemoryExclusions, MemoryJournal
from os_agent_system.modules.qa.agent_request_lock import (
    AgentDispatchLease,
    AgentRequestLocks,
    AgentWorkBusy,
    AgentWorkUnavailable,
)
from os_agent_system.modules.qa.course_agent_authority import (
    AgentAuthority,
    CourseAgentError,
    require_agent_authority,
)
from os_agent_system.modules.qa.course_agent_budget import reserve_site_budget
from os_agent_system.modules.qa.course_agent_context import (
    LEGACY_STATIC_CONTENT_SHA256,
    STATIC_CONTENT_SHA256,
    AgentContext,
    add_exam_question_context,
    collect_course_context,
    collect_school_context,
    course_search_candidates,
    legacy_school_revision_available,
    school_search_candidates,
    school_static_revision,
)
from os_agent_system.modules.qa.course_agent_contract import (
    AgentAsk,
    AgentPage,
    AgentParagraph,
    ImageAsk,
    MemoryCandidate,
    answer_purpose,
    prepare_agent_answer,
    prepare_optional_problem_answer,
)
from os_agent_system.modules.qa.course_agent_graph import (
    KnowledgeGraph,
    add_relation_evidence,
    load_course_graph,
    load_school_graph,
    prepare_relation_selection,
    relation_query_kind,
    relation_snapshot,
    resolve_relation_resource_labels,
    restore_graph_selection,
    restore_relation_selection,
    verify_graph_selection,
    verify_relation_selection,
)
from os_agent_system.modules.qa.course_agent_hybrid import RetrievalBackend
from os_agent_system.modules.qa.course_agent_notice import (
    NOTICE_SHA256,
    NOTICE_TEXT,
    NOTICE_VERSION,
)
from os_agent_system.modules.qa.course_agent_prompt import (
    answer_conditions_enabled,
    build_agent_prompt,
    build_memory_prompt,
)
from os_agent_system.modules.qa.course_agent_retrieval import (
    PreparedSelection,
    RetrievalDocument,
    text_sha256,
    verify_prepared_selection,
)
from os_agent_system.modules.qa.lesson_checks import catalog, lesson_check
from os_agent_system.modules.qa.study_tools import StudyProblem, solve_study_problem
from os_agent_system.modules.qa.tutor_evidence import QuestionCoverage
from os_agent_system.modules.qa.tutor_policy import lesson_decision
from os_agent_system.modules.qa.tutor_reasoning import contrast
from os_agent_system.modules.qa.vision import VISION_ALLOWANCE
from os_agent_system.modules.qa.worksheet import Worksheet, diagnose, unpack_scan

STATE = "global_agent_state"
CONVERSATION = "global_agent_conversation"
TURN = "global_agent_turn"
MEMORY = "global_agent_memory"
MEMORY_JOB = "global_agent_memory_job"

PROMPT_VERSION = "global-agent-v3.1-evidence"
MEMORY_PROMPT_VERSION = "global-agent-memory-v1"
# Written by the designated course editor for an unresolved short follow-up.
FOLLOWUP_CLARIFICATION = "能说说你指的那一步涉及什么，或提几个关键词吗？"
MAX_HISTORY_DEPENDENCIES = 12
logger = logging.getLogger(__name__)


def _data(row: AiInteraction) -> dict[str, Any]:
    return dict(row.structured_output) if isinstance(row.structured_output, dict) else {}


def _storage_request(message: str) -> str | None:
    text = re.sub(r"[\s，。！？、,.!?]", "", message)
    if re.search(r"(?:不要|别|不许|无需|请勿|禁止)(?:再|帮我|给我)?(?:保存|记录|留存|存储)"
                 r"(?:这次|这条|本次|本轮|此次|我的)?"
                 r"(?:聊天|对话|提问|消息|问题|问答|内容|记录)", text):
        return "global_qa_no_storage_unavailable"
    if re.search(r"(?:忘掉|忘记|遗忘|删除|清除)(?:我之前|我的记忆|之前的|已保存|这条记忆)", text):
        return "global_qa_manage_memory"
    return None


def _declines_memory(message: str) -> bool:
    """Only skip this turn. Forgetting a stored record requires its separate action."""
    compact = re.sub(r"[\s，。！？、,.!?]", "", message)
    return bool(re.search(
        r"(?:别|不要|不用|请勿|不许|禁止|无需|停止|拒绝)(?:再|帮我|给我|把这条消息)?"
        r"(?:记住|记录|记下|存入|保存|添加记忆|记忆)|"
        r"(?:忘掉|忘记|遗忘|删除|清除)(?:这条|本条|本次|刚才|我之前|我的记忆|此条)",
        compact,
    ))


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _is_anaphoric_followup(message: str) -> bool:
    query = re.sub(r"[\s，。！？、,.!?]", "", message)
    return bool(re.fullmatch(
        r"(?:(?:那|那么|所以)?(?:这一步|那一步|这一点|这部分|那部分|这个|那个|它|这里)"
        r"(?:为什么(?:要)?(?:这样|这么|先)(?:判断|做|算|处理)|为什么(?:不能|不可以)(?:跳过|省略)"
        r"|为什么(?:是这样|这样|不对|不行|不一样|不同)?"
        r"|怎么(?:理解|做|算|判断|来的)|是什么意思|有什么用)"
        r"|为什么(?:要)?(?:这样|这么)(?:判断|做|算|处理)?"
        r"|能(?:再)?解释(?:一下|一遍)?(?:吗)?)",
        query,
    ))


def _refers_to_multiple_steps(message: str, previous_answer: str) -> bool:
    """Conservatively avoid guessing which explicitly sequenced step was meant."""
    query = re.sub(r"[\s，。！？、,.!?]", "", message)
    return bool(
        re.match(r"(?:那|那么|所以)?(?:这一步|那一步)", query)
        and re.search(r"先[^。！？\n]{1,160}(?:再|然后|接着|随后|之后|先)", previous_answer)
    )


def _history_for_retrieval_allowed(request: AgentAsk) -> bool:
    """Use history only for short, explicitly anaphoric follow-ups."""
    page = request.page
    return (
        bool(request.conversation_id)
        and request.tool_problem is None
        and not request.prepare_problem
        and page.school_question_id is None
        and page.exam_question_id is None
        and not request.use_my_answer
        and _is_anaphoric_followup(request.message)
    )


def _short_followup_keyword(text: str) -> bool:
    keyword = text.strip()
    return (
        2 <= len(keyword) <= 24
        and re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9_+\-]+", keyword) is not None
        and not _is_anaphoric_followup(keyword)
    )


def _clarification_keyword_allowed(request: AgentAsk) -> bool:
    """A short keyword can answer our immediately preceding clarification."""
    page = request.page
    return (
        bool(request.conversation_id)
        and request.tool_problem is None
        and not request.prepare_problem
        and page.school_question_id is None
        and page.exam_question_id is None
        and not request.use_my_answer
        and _short_followup_keyword(request.message)
    )


def _history_retrieval_query(question: str, followup: str) -> str:
    return question.strip()[:300] + "\n" + followup


@dataclass(frozen=True)
class AgentLease:
    turn_id: str
    conversation_id: str
    attempt: int
    version_id: str
    binding_id: str
    generation: int
    journal_head: str
    prompt: str
    context: AgentContext
    retrieval_snapshot: dict[str, Any] | None
    has_followup_source: bool
    followup_answer: str
    assessment_limited: bool
    assessment_marker: str
    purpose: str
    skip_auto_memory: bool
    reading_topics: dict[str, str] | None = None


class _DeferredDispatch:
    """Obtain the checked send gate only after the transport is connected."""

    def __init__(self, acquire: Callable[[], AgentDispatchLease]) -> None:
        self.acquire = acquire
        self.gate: AgentDispatchLease | None = None
        self.started = False

    def begin(self) -> None:
        if self.started:
            raise CourseAgentError("global_qa_request_changed", 409)
        self.gate = self.acquire()
        self.started = True

    def release(self) -> None:
        if self.gate is not None:
            self.gate.release()
            self.gate = None


class CourseAgentService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        gateway: ModelGateway,
        settings: Settings,
        retriever: RetrievalBackend | None = None,
    ):
        self.sessions, self.gateway, self.settings = session_factory, gateway, settings
        self.retriever = retriever
        self.submit_memory: Callable[[str, Callable[[], None]], bool] | None = None
        self.notice = NOTICE_TEXT
        self.notice_version = NOTICE_VERSION
        self.recipient_summary = ""
        self.notice_hash = NOTICE_SHA256
        self.auto_clarify = (
            settings.global_qa_auto_clarify and settings.global_qa_official_reading != "disabled"
        )
        if settings.global_qa_fast_model in {"qwen4-max","deepseek-v4.1-flash-1017"}:
            self.notice = NOTICE_TEXT.replace("Qwen3.8-Flash 或 DeepSeek-V4.1-Flash-1017",
                f"{settings.global_qa_fast_model}（普通文字）、DeepSeek-V4.1-Flash-1017（复杂题）、"
                "Qwen3.8-Flash（图片和记忆整理）")
            self.notice_hash = hashlib.sha256(self.notice.encode()).hexdigest()
        if settings.direct_tutor_enabled:
            actions = []
            if settings.global_qa_official_reading != "disabled":
                actions.append("理清题意（含自动识别的条件缺失或表述不清的首问）"
                               if self.auto_clarify else "理清题意")
            if settings.global_qa_official_complex != "disabled":
                actions.append("复杂文字问题（含完整解析、读题后确认的问题和工具推演）")
            self.notice_version = "global-course-agent-direct-v1"
            self.recipient_summary = (
                "、".join(actions) + "由 DeepSeek 官方 API（deepseek-flash）处理。"
                "理清题意只发送问题与本路线的概念目录和判断条件。复杂文字问题可包括课内依据、"
                "相关对话、学习摘要和你主动分享的答案。其余任务由阿里云百炼处理，包括看图和记忆整理。"
                "系统保存问答和学习记忆，可随时关闭助教或遗忘记忆。"
            )
            self.notice = self.notice.replace(
                "答疑通过阿里云百炼调用",
                self.recipient_summary + "百炼使用",
            ).replace("仅向百炼发送本次问题", "仅向相应服务商发送本次问题")
            self.notice_hash = hashlib.sha256(self.notice.encode()).hexdigest()

    @contextmanager
    def _work_scope(
        self, actor: Principal, page: AgentPage, purpose: Literal["answer", "memory"]
    ) -> Iterator[None]:
        # Reject unauthorized work before creating even an empty owner lock file.
        # The normal registration repeats these guards after lock acquisition.
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            self._context_guard(self._state(session, actor, authority), actor)
        journal = self._journal()
        try:
            with AgentRequestLocks(journal.path.parent).hold(
                journal.owner_key(actor.user_id), purpose
            ):
                yield
        except AgentWorkBusy:
            raise CourseAgentError("global_qa_request_in_progress", 409) from None
        except AgentWorkUnavailable:
            raise CourseAgentError("global_qa_temporarily_unavailable", 503) from None

    def _acquire_dispatch(self, actor: Principal) -> AgentDispatchLease:
        journal = self._journal()
        try:
            return AgentRequestLocks(journal.path.parent).acquire_dispatch(
                journal.owner_key(actor.user_id)
            )
        except AgentWorkUnavailable:
            raise CourseAgentError("global_qa_temporarily_unavailable", 503) from None

    @contextmanager
    def _dispatch_mutation_scope(self, actor: Principal) -> Iterator[None]:
        lease = self._acquire_dispatch(actor)
        try:
            yield
        finally:
            lease.release()

    def courses(self, actor: Principal) -> dict[str, Any]:
        if not self.settings.global_qa_may_dispatch(actor.user_id):
            raise CourseAgentError("global_qa_not_enabled", 404)
        with self.sessions.begin() as session:
            if not IdentityDatabaseApi(session).lock_and_validate_token_subject(
                access_token_id=actor.access_token_id,
                user_id=actor.user_id,
            ):
                raise CourseAgentError("invalid_access_token", 401)
            if session.scalar(
                select(DataDeletionRequest.id)
                .where(
                    DataDeletionRequest.user_id == actor.user_id,
                    DataDeletionRequest.status.in_(("pending", "in_progress")),
                )
                .limit(1)
            ):
                raise CourseAgentError("pilot_consent_withdrawn", 403)
            assignments = session.execute(
                select(Role.code, UserRole.scope_type, UserRole.scope_id)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == actor.user_id, Role.code.in_(("student", "teacher")))
            ).all()
            if actor.user_id not in self.settings.global_qa_allowed_user_ids:
                assignments = [row for row in assignments if row[0] == "student"]
            teacher_all = any(
                code == "teacher" and scope == "system" and target is None
                for code, scope, target in assignments
            )
            teacher_courses = {
                target
                for code, scope, target in assignments
                if code == "teacher" and scope == "course"
            }
            enrolled = set(
                session.scalars(
                    select(Enrollment.course_id).where(
                        Enrollment.user_id == actor.user_id, Enrollment.status == "active"
                    )
                )
            )
            student_all = any(
                code == "student" and scope == "system" and target is None
                for code, scope, target in assignments
            )
            student_courses = {
                target
                for code, scope, target in assignments
                if code == "student" and scope == "course"
            }
            allowed = teacher_courses | (enrolled if student_all else enrolled & student_courses)
            query = select(Course).where(Course.status == "active")
            if not teacher_all:
                query = query.where(Course.id.in_(allowed))
            return {
                "items": [
                    {"id": c.id, "title": c.title}
                    for c in session.scalars(query.order_by(Course.title).limit(100))
                ]
            }

    def _digest(self, value: Any) -> str:
        secret = self.settings.resolved_auth_token_pepper
        if not secret:
            raise CourseAgentError("global_qa_not_configured")
        return hmac.new(
            secret.encode(),
            json.dumps(value, ensure_ascii=False, sort_keys=True).encode(),
            hashlib.sha256,
        ).hexdigest()

    def _journal(self) -> MemoryJournal:
        path = self.settings.global_qa_memory_journal_file
        if path is None:
            raise CourseAgentError("global_qa_memory_not_configured")
        return MemoryJournal(path, self.settings.resolved_auth_token_pepper)

    def _new_row(
        self,
        actor: Principal,
        authority: AgentAuthority,
        purpose: str,
        request_id: str,
        data: dict[str, Any],
        path_type: str,
        *,
        status: str = "completed",
    ) -> AiInteraction:
        return AiInteraction(
            id=new_id(),
            user_id=actor.user_id,
            course_id=authority.course.id,
            content_version_id=authority.version.id,
            course_path_binding_id=authority.binding_id,
            path_type=path_type,
            purpose=purpose,
            provider="internal",
            model_name="none",
            prompt_version=(
                PROMPT_VERSION if purpose == TURN else
                MEMORY_PROMPT_VERSION
                if purpose == MEMORY_JOB or (purpose == MEMORY and not data.get("manual"))
                else "not-applicable"
            ),
            input_hash=self._digest([purpose, request_id]),
            client_request_id=request_id,
            request_fingerprint=self._digest(data),
            structured_output=data,
            processing_status=status,
            review_status="not_required",
        )

    def _state(
        self, session: Session, actor: Principal, authority: AgentAuthority, *, create: bool = False
    ) -> AiInteraction:
        # require_actor holds the shared per-user identity lock on PostgreSQL.
        row = session.scalar(
            select(AiInteraction)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.client_request_id == "gqa:state:v1",
                AiInteraction.purpose == STATE,
            )
            .with_for_update()
        )
        if row is None:
            if not create:
                raise CourseAgentError("global_qa_consent_required", 403)
            exclusions = self._journal().read(actor.user_id)
            row = self._new_row(
                actor,
                authority,
                STATE,
                "gqa:state:v1",
                {
                    "consent": False,
                    "generation": 0,
                    "journal_checkpoint": exclusions.head,
                },
                "beginner",
            )
            session.add(row)
            session.flush()
        return row

    def _context_guard(
        self, state: AiInteraction, actor: Principal, *, consent: bool = True,
        update_state: bool = True,
    ) -> MemoryExclusions:
        data = _data(state)
        if consent and (not data.get("consent") or data.get("notice_sha256") != self.notice_hash):
            raise CourseAgentError("global_qa_consent_required", 403)
        exclusions = self._journal().read(actor.user_id)
        if data.get("journal_checkpoint") not in exclusions.checkpoints:
            raise CourseAgentError("global_qa_memory_journal_changed")
        if update_state and data.get("journal_checkpoint") != exclusions.head:
            # Old snapshots can contain later replies echoing a now-forgotten note.
            # Invalidate their whole context epoch, not only the original source turns.
            state.structured_output = {
                **data,
                "generation": int(data.get("generation", 0)) + 1,
                "journal_checkpoint": exclusions.head,
            }
        return exclusions

    def _owned(
        self, session: Session, actor: Principal, identifier: str, purpose: str, course_id: str
    ) -> AiInteraction:
        row = session.scalar(
            select(AiInteraction)
            .where(
                AiInteraction.id == identifier,
                AiInteraction.user_id == actor.user_id,
                AiInteraction.purpose == purpose,
                AiInteraction.course_id == course_id,
            )
            .with_for_update()
        )
        if row is None or row.processing_status == "forgotten":
            raise CourseAgentError("global_qa_item_not_found", 404)
        return row

    def check_worksheet(
        self, actor: Principal, page: AgentPage, draft: Worksheet
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            if self._assessment_limited(session, actor, authority, page):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            return diagnose(draft)

    def solve_problem(
        self, actor: Principal, page: AgentPage, problem: StudyProblem
    ) -> dict[str, Any]:
        """Stateless course tool; no personal AI context, model call or score write."""
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            if self._assessment_limited(session, actor, authority, page):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            return solve_study_problem(problem)

    @staticmethod
    def _followups(
        session: Session, actor: Principal, authority: AgentAuthority, exclusions: MemoryExclusions,
        path_type: str,
    ) -> list[AiInteraction]:
        candidates = session.scalars(
            select(AiInteraction).where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == authority.course.id,
                AiInteraction.content_version_id == authority.version.id,
                AiInteraction.course_path_binding_id == authority.binding_id,
                AiInteraction.purpose == MEMORY,
                AiInteraction.processing_status == "completed",
                AiInteraction.path_type == path_type,
                AiInteraction.structured_output["revisit_id"].as_string().is_not(None),
                AiInteraction.created_at >= utc_now() - timedelta(days=10),
            ).order_by(AiInteraction.created_at, AiInteraction.id)
        )
        now = int(utc_now().timestamp())
        return [
            row for row in candidates
            if row.id not in exclusions.record_ids
            and _data(row).get("conversation_id") not in exclusions.conversation_ids
            and not set(_data(row).get("origin_turn_ids", [])) & exclusions.source_turn_ids
            and _data(row).get("due", 0) > now - 7 * 86400
        ]

    @staticmethod
    def _pending_recall(
        session: Session, actor: Principal, authority: AgentAuthority, path_type: str,
        rows: list[AiInteraction],
    ) -> list[AiInteraction]:
        """Retire nudges after independent delayed evidence, never erase the underlying note."""
        if not rows:
            return []
        data = LearningEvent.payload
        observed = session.execute(
            select(data["knowledge_point_source_id"].as_string(), LearningEvent.occurred_at)
            .where(
                LearningEvent.event_type == "checkpoint_attempted",
                LearningEvent.user_id == actor.user_id,
                LearningEvent.occurred_at >= min(r.created_at for r in rows),
                data["course_id"].as_string() == authority.course.id,
                data["content_version_id"].as_string() == authority.version.id,
                data["course_path_binding_id"].as_string() == authority.binding_id,
                data["path_type"].as_string() == path_type,
                data["result"]["delayed_review_passed"].as_boolean().is_(True),
            )
        )
        anchors = catalog()["anchors"]
        passed: dict[str, float] = {}
        for point, at in observed:
            code = anchors.get(point)
            if code:
                passed[code] = max(passed.get(code, 0.0), _as_utc(at).timestamp())
        return [row for row in rows if passed.get(_data(row)["revisit_id"], 0)
                < _as_utc(row.created_at).timestamp()]

    def _owned_check(
        self, session: Session, actor: Principal, page: AgentPage, authority: AgentAuthority,
        turn_id: str, exclusions: MemoryExclusions,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if self._assessment_limited(session, actor, authority, page):
            raise CourseAgentError("global_qa_assessment_hints_only", 403)
        turn = self._owned(session, actor, turn_id, TURN, page.course_id)
        data = _data(turn)
        ref = (data.get("response") or {}).get("lesson_check") or {}
        check = catalog()["rules"].get(ref.get("id"))
        if (
            not check or ref.get("claim") != check["claim"]
            or turn.processing_status != "completed"
            or turn.content_version_id != authority.version.id
            or turn.course_path_binding_id != authority.binding_id
            or turn.path_type != page.path_type
            or turn_id in exclusions.source_turn_ids or turn_id in exclusions.record_ids
            or data.get("conversation_id") in exclusions.conversation_ids
            or data.get("has_image") or data.get("assessment_limited")
        ):
            raise CourseAgentError("global_qa_item_not_found", 404)
        return data, {"id": ref["id"], **check}

    def check_prediction(
        self, actor: Principal, page: AgentPage, turn_id: str, prediction: bool | None
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            exclusions = self._context_guard(self._state(session, actor, authority), actor)
            _, check = self._owned_check(session, actor, page, authority, turn_id, exclusions)
            return {
                "matched": prediction is check["correct"], "correct": check["correct"],
                "reason": check["reason"], "prior": check["prior"],
            }

    def schedule_revisit(
        self, actor: Principal, page: AgentPage, turn_id: str, prediction: bool | None
    ) -> dict[str, Any]:
        """A requested reminder, never a grade. Derive its content from the owned reply."""
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            data, check = self._owned_check(session, actor, page, authority, turn_id, exclusions)
            for previous in self._followups(session, actor, authority, exclusions, page.path_type):
                if _data(previous)["revisit_id"] == check["id"]:
                    return {"due": _data(previous)["due"], "id": previous.id}
            days = 3 if prediction is check["correct"] else 1
            due = int(utc_now().timestamp()) + days * 86400
            detail = {
                "kind": "learning_goal", "manual": True,
                "text": f"独立复习「{check['concept']}」，先回想{check['prior']}。",
                "source_turn_ids": [], "origin_turn_ids": [turn_id],
                "conversation_id": data["conversation_id"], "due": due,
                "revisit_id": check["id"], "transfer": check["transfer"],
            }
            with self._dispatch_mutation_scope(actor):
                row = self._new_row(actor, authority, MEMORY, "gqa:memory:" + new_id(),
                                    detail, page.path_type)
                session.add(row)
                current = _data(state)
                state.structured_output = {
                    **current, "generation": int(current.get("generation", 0)) + 1
                }
                return {"due": due, "id": row.id}

    def _work_rows(
        self, session: Session, actor: Principal, page: AgentPage, authority: AgentAuthority,
        exclusions: MemoryExclusions, skills: list[str],
    ) -> dict[str, AiInteraction]:
        if not skills:
            return {}
        rows = session.scalars(select(AiInteraction).where(
            AiInteraction.user_id == actor.user_id,
            AiInteraction.course_id == authority.course.id,
            AiInteraction.content_version_id == authority.version.id,
            AiInteraction.course_path_binding_id == authority.binding_id,
            AiInteraction.path_type == page.path_type,
            AiInteraction.purpose == MEMORY,
            AiInteraction.processing_status == "completed",
            AiInteraction.structured_output["kind"].as_string() == "work_review",
        ))
        return {_data(r)["skill"]: r for r in rows
                if r.id not in exclusions.record_ids and _data(r).get("skill") in skills}

    def _work_key(
        self, actor: Principal, page: AgentPage, authority: AgentAuthority,
        exclusions: MemoryExclusions, skill: str, row: AiInteraction | None,
    ) -> str:
        return self._digest(["work-review-1", actor.user_id, authority.course.id,
            authority.version.id, authority.binding_id, page.path_type, exclusions.head,
            skill, _data(row)["revision"] if row else None])

    def update_work(
        self, actor: Principal, page: AgentPage, skill: str, action: str, key: str
    ) -> dict[str, Any]:
        with self._dispatch_mutation_scope(actor), self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            if self._assessment_limited(session, actor, authority, page):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            skills = work_plan.skills(tutor_practice.scope(session, authority, page))
            if skill not in skills:
                raise CourseAgentError("global_qa_item_not_found", 404)
            row = self._work_rows(session, actor, page, authority, exclusions, skills).get(skill)
            if key != self._work_key(actor, page, authority, exclusions, skill, row):
                raise CourseAgentError("global_qa_practice_changed", 409)
            try:
                note = work_plan.advance(skill, _data(row) if row else {}, action,
                                         int(utc_now().timestamp()))
            except ValueError:
                raise CourseAgentError("global_qa_practice_changed", 409) from None
            note["revision"] = new_id()
            if row:
                row.structured_output = note
            else:
                session.add(self._new_row(actor, authority, MEMORY, "gqa:memory:" + new_id(),
                                          note, page.path_type))
        return self.policy(actor, page)

    def _practice(
        self, session: Session, actor: Principal, page: AgentPage, authority: AgentAuthority,
        exclusions: MemoryExclusions, now: int, *, agenda: dict[str,Any] | None = None,
        work: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], str, str, AiInteraction | None] | None:
        allowed = tutor_practice.scope(session, authority, page)
        if not allowed:
            return None
        point = tutor_practice.lesson(page, allowed)
        rows = session.scalars(
            select(AiInteraction).where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == authority.course.id,
                AiInteraction.content_version_id == authority.version.id,
                AiInteraction.course_path_binding_id == authority.binding_id,
                AiInteraction.purpose == MEMORY,
                AiInteraction.processing_status == "completed",
                AiInteraction.path_type == page.path_type,
                AiInteraction.structured_output["kind"].as_string() == "tutor_practice",
            ).order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
        )
        tracks: dict[str,AiInteraction] = {}
        for row in rows:
            if row.id not in exclusions.record_ids:
                track = _data(row)["track"]
                if track["point"] in allowed:
                    tracks.setdefault(track["point"], row)
        if agenda is not None:
            plan=daily.plan(session,actor.user_id,authority,page,allowed,
                {k:_data(r)["track"] for k,r in tracks.items()},now)
            if plan:
                agenda.update(plan)
            if work is not None:
                skills = work_plan.skills(allowed)
                appointments = self._work_rows(session, actor, page, authority, exclusions, skills)
                notes = [_data(r) for r in appointments.values()]
                work.update(keys={
                    s: self._work_key(actor, page, authority, exclusions, s, appointments.get(s))
                    for s in skills
                }, items=[{"skill": n["skill"], "due": n["due"] * 1000,
                           "stage": n["stage"], "ready": n["due"] <= now}
                          for n in notes if n["due"]])
                if not page.point_source_id and not page.school_topic:
                    work_plan.combine(agenda, notes, authority.course.id, page.path_type, now)
        if not point and not page.point_source_id and not page.school_topic:
            ready = [(t["due"], p) for p, r in tracks.items()
                     if (t := _data(r)["track"])["phase"] in ("transfer", "recall", "retry")
                     and t["due"] <= now]
            if ready:
                point = min(ready)[1]
        if not point:
            return None
        current = tracks.get(point)
        state = _data(current)["track"] if current else {}
        salt = self._digest(["practice-1", actor.user_id, authority.course.id,
                             authority.version.id, authority.binding_id,
                             page.path_type, point, exclusions.head])
        return tutor_practice.project(point, state, now, salt), point, salt, current

    def practice_answer(
        self, actor: Principal, page: AgentPage, key: str, choice: int | None
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            if self._assessment_limited(session, actor, authority, page):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            now = int(utc_now().timestamp())
            active = self._practice(session, actor, page, authority, exclusions, now)
            if (not active or active[0].get("key") != key or
                    (choice is not None and (type(choice) is not int or choice not in (0,1)))):
                raise CourseAgentError("global_qa_practice_changed", 409)
            view, point, salt, row = active
            track, reply = tutor_practice.advance(
                point, _data(row)["track"] if row else {}, now, salt, choice
            )
            track["last"]=now
            reply["next"]=tutor_practice.project(point,track,now,salt)
            note = {"kind": "tutor_practice", "manual": True, "source_turn_ids": [],
                    "text": f"「{view['concept']}」自测 · 已完成 {view['step'] + 1} 次判断",
                    "track": track}
            with self._dispatch_mutation_scope(actor):
                if row is None:
                    session.add(self._new_row(actor, authority, MEMORY, "gqa:memory:" + new_id(),
                                              note, page.path_type))
                else:
                    row.structured_output = note
                # Practice is excluded from chat memory. Forget and access mutations
                # still rotate visibility; submitting a quiz must not clear a live draft.
                session.flush()
            return reply

    def policy(self, actor: Principal, page: AgentPage) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = session.scalar(
                select(AiInteraction).where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.purpose == STATE,
                    AiInteraction.client_request_id == "gqa:state:v1",
                )
            )
            if state:
                # A policy check is a read, and must never overwrite a concurrent
                # consent or forget mutation with an older state snapshot.
                exclusions = self._context_guard(state, actor, consent=False, update_state=False)
                data = _data(state)
            else:
                exclusions = self._journal().read(actor.user_id)
                data = {}
            # A conversation can include turns from another binding of this
            # same course. Any active source scope can change which of those
            # turns is visible, even when the current page is not being tested.
            active_scopes = sorted(
                {
                    (version_id, binding_id)
                    for version_id, binding_id in session.execute(
                        select(StageAttempt.content_version_id, StageAttempt.course_path_binding_id)
                        .where(
                            StageAttempt.user_id == actor.user_id,
                            StageAttempt.course_id == page.course_id,
                            StageAttempt.completed_at.is_(None),
                        )
                        .distinct()
                    )
                },
                key=lambda scope: (scope[0], scope[1] or ""),
            )
            limited = page.formal_assessment or bool(active_scopes)
            visibility_revision = self._digest({
                "purpose": "global-qa-visible-state-v1",
                "user": actor.user_id,
                "generation": int(data.get("generation", 0)),
                "journal_head": exclusions.head,
                "consent": bool(data.get("consent")),
                "notice": data.get("notice_sha256"),
                "version": authority.version.id,
                "binding": authority.binding_id,
                "assessment": limited,
                "course_assessment_scopes": active_scopes,
            })
            due = None
            tutoring = None
            practice = None
            agenda: dict[str, Any] = {}
            work: dict[str, Any] = {}
            if (not limited and data.get("consent")
                and data.get("notice_sha256") == self.notice_hash):
                tutoring = lesson_decision(
                    session, actor.user_id, authority, page,
                    graph_enabled=self.settings.global_qa_graph_enabled,
                )
                now = int(utc_now().timestamp())
                practice = self._practice(
                    session, actor, page, authority, exclusions, now, agenda=agenda, work=work
                )
                rows = self._followups(session, actor, authority, exclusions, page.path_type)
                ready = [row for row in rows if _data(row)["due"] <= now]
                ready = self._pending_recall(session, actor, authority, page.path_type, ready)
                if ready:
                    first = min(ready, key=lambda row: _data(row)["due"])
                    due = {"id": first.id, "question": _data(first)["transfer"]}
            return {
                "enabled": True,
                "revisit": due,
                "tutoring": tutoring,
                "practice": practice[0] if practice else None,
                "daily_plan": agenda or None,
                "work_plan": work or None,
                "interpret_available": (
                    not limited and self.retriever is not None and not authority.teacher
                ),
                "tools_available": not limited,
                "vision_available": not limited,
                "coach_available": not limited and page.path_type == "beginner",
                "consented": bool(
                    data.get("consent") and data.get("notice_sha256") == self.notice_hash
                ),
                "notice": self.notice,
                "recipient_summary": self.recipient_summary,
                "notice_version": self.notice_version,
                "notice_sha256": self.notice_hash,
                "content_version_id": authority.version.id,
                "binding_id": authority.binding_id,
                "version_label": authority.version.label,
                "visibility_revision": visibility_revision,
            }

    def consent(
        self, actor: Principal, page: AgentPage, notice_sha256: str, granted: bool
    ) -> dict[str, Any]:
        if notice_sha256 != self.notice_hash:
            raise CourseAgentError("global_qa_notice_changed", 409)
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority, create=True)
            exclusions = self._context_guard(state, actor, consent=False)
            with self._dispatch_mutation_scope(actor):
                data = _data(state)
                state.structured_output = {
                    **data,
                    "consent": granted,
                    "notice_sha256": self.notice_hash,
                    "notice_version": self.notice_version,
                    "generation": int(data.get("generation", 0)) + 1,
                    "journal_checkpoint": exclusions.head,
                }
        return {"consented": granted}

    def _reserve(self, session: Session, state: AiInteraction, prompt: str, purpose: str) -> None:
        if isinstance(self.gateway, DisabledModelGateway):
            raise CourseAgentError("global_qa_provider_not_configured")
        if len(prompt.encode()) > 160000:
            raise CourseAgentError("global_qa_context_too_large", 422)
        data = _data(state)
        now = utc_now()
        today = now.date().isoformat()
        calls = int(data.get("calls", 0)) if data.get("budget_day") == today else 0
        reserved = int(data.get("reserved_micro_yuan", 0)) if data.get("budget_day") == today else 0
        strong = purpose == "global_course_qa_complex"
        text_model = self.settings.global_qa_fast_model if purpose=="global_course_qa" else ""
        rate_in,rate_out = (2.0,8.0) if strong or text_model.startswith("deepseek-") else (0.8,2.7)
        if text_model=="qwen4-max":
            rate_in,rate_out = 10.0,30.0
        output = (
            min(self.settings.global_qa_max_output_tokens, 2048)
            if purpose == "global_course_memory"
            else self.settings.global_qa_max_output_tokens
        )
        # Conservative reservation at documented peak rates, including reasoning output.
        estimate = math.ceil(
            (len(prompt.encode()) + 1024) * rate_in + output * rate_out
        )
        if (
            calls >= self.settings.global_qa_daily_request_limit
            or reserved + estimate > self.settings.global_qa_daily_budget_yuan * 1_000_000
        ):
            raise CourseAgentError("global_qa_budget_exhausted", 429)
        # Continue accounting for allowlisted users while general access is off.
        reserve_site_budget(
            session, now, estimate, self.settings.global_qa_student_site_budget_yuan, STATE
        )
        state.structured_output = {
            **data,
            "budget_day": today,
            "calls": calls + 1,
            "reserved_micro_yuan": reserved + estimate,
        }

    def _memory_rows(
        self, session: Session, actor: Principal, course_id: str, exclusions: MemoryExclusions
    ) -> list[AiInteraction]:
        rows = session.scalars(
            select(AiInteraction)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == course_id,
                AiInteraction.purpose == MEMORY,
                AiInteraction.processing_status == "completed",
            )
            .order_by(AiInteraction.created_at.desc())
            .limit(200)
        ).all()
        # Keep explicit preferences and corrections available beyond the recent-discussion window.
        durable = session.scalars(
            select(AiInteraction)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == course_id,
                AiInteraction.purpose == MEMORY,
                AiInteraction.processing_status == "completed",
                AiInteraction.structured_output["kind"]
                .as_string()
                .in_(("preference", "learning_goal")),
            )
            .order_by(AiInteraction.created_at.desc())
            .limit(50)
        ).all()
        rows = list({row.id: row for row in [*rows, *durable]}.values())
        return [
            row
            for row in rows
            if row.id not in exclusions.record_ids
            and _data(row).get("kind") not in ("tutor_practice", "work_review")
            and not set(_data(row).get("source_turn_ids", [])) & exclusions.source_turn_ids
            and _data(row).get("conversation_id") not in exclusions.conversation_ids
        ]

    def _summary(
        self, session: Session, actor: Principal, authority: AgentAuthority, page: AgentPage
    ) -> dict[str, Any]:
        completed = (
            session.scalar(
                select(func.count(StageAttempt.id)).where(
                    StageAttempt.user_id == actor.user_id,
                    StageAttempt.course_id == page.course_id,
                    StageAttempt.content_version_id == authority.version.id,
                    StageAttempt.course_path_binding_id == authority.binding_id,
                    StageAttempt.path_type == page.path_type,
                    StageAttempt.completed_at.is_not(None),
                )
            )
            or 0
        )
        position = session.execute(
            select(
                LearningPath.current_stage_source_id, LearningPath.current_knowledge_point_source_id
            )
            .where(
                LearningPath.user_id == actor.user_id,
                LearningPath.course_id == page.course_id,
                LearningPath.course_path_binding_id == authority.binding_id,
                LearningPath.path_type == page.path_type,
            )
            .order_by(LearningPath.updated_at.desc())
            .limit(1)
        ).first()
        position_title = (
            session.scalar(
                select(KnowledgePoint.name).where(
                    KnowledgePoint.content_version_id == authority.version.id,
                    KnowledgePoint.source_id == position[1],
                )
            )
            if position and position[1]
            else None
        )
        own_practice = (
            session.execute(
                select(ExamPracticeAttempt.status, func.count(ExamPracticeAttempt.id))
                .where(
                    ExamPracticeAttempt.user_id == actor.user_id,
                    ExamPracticeAttempt.course_id == page.course_id,
                    ExamPracticeAttempt.content_version_id == authority.version.id,
                    ExamPracticeAttempt.binding_id == authority.binding_id,
                )
                .group_by(ExamPracticeAttempt.status)
            ).all()
            if page.path_type == "exam_408"
            else []
        )
        final_save_count = (
            session.scalar(
                select(func.count(LearningEvent.id)).where(
                    LearningEvent.user_id == actor.user_id,
                    LearningEvent.payload["course_id"].as_string() == page.course_id,
                    LearningEvent.event_type == "school_final_practice_saved",
                )
            )
            if page.path_type == "final_review"
            else None
        )
        return {
            "completed_stage_attempts": completed,
            "has_saved_learning_position": position is not None,
            "last_read_concept": position_title,
            "own_408_workspace_counts": {status: count for status, count in own_practice},
            "school_final_saved_progress_events": final_save_count,
            "scope": "当前账号、课程路线与版本；不包含作答正文，也不代表真实掌握程度",
        }

    def _shared_answers(
        self, session: Session, actor: Principal, request: AgentAsk
    ) -> list[dict[str, Any]]:
        if not request.use_my_answer:
            return []
        result = []
        if request.shared_answer:
            result.append({"source": "学生主动共享的当前草稿", "answer": request.shared_answer})
        for identifier in request.history_attempt_ids:
            row = session.execute(
                select(
                    QuestionAttempt.response,
                    QuestionAttempt.question_source_id,
                    QuestionAttempt.content_version_id,
                )
                .join(LearningSession, LearningSession.id == QuestionAttempt.session_id)
                .where(
                    QuestionAttempt.id == identifier,
                    QuestionAttempt.user_id == actor.user_id,
                    LearningSession.user_id == actor.user_id,
                    LearningSession.course_id == request.page.course_id,
                )
            ).first()
            if row is None:
                raise CourseAgentError("global_qa_answer_not_found", 404)
            result.append(
                {
                    "source": "学生主动共享的历史作答（不作为当前教材依据）",
                    "question": row[1],
                    "answer": row[0],
                }
            )
        return result

    def _assessment_limited(
        self, session: Session, actor: Principal, authority: AgentAuthority, page: AgentPage
    ) -> bool:
        active = session.scalar(
            select(StageAttempt.id)
            .where(
                StageAttempt.user_id == actor.user_id,
                StageAttempt.course_id == page.course_id,
                StageAttempt.completed_at.is_(None),
            )
            .limit(1)
        )
        # An open assessment constrains the whole course. A client can
        # omit or forge page fields, and can ask its question from another page.
        return page.formal_assessment or active is not None

    def _assessment_marker(
        self, session: Session, actor: Principal, authority: AgentAuthority, page: AgentPage
    ) -> str:
        """Detect attempt creation or deletion even if an attempt has already ended."""
        identifiers = session.scalars(
            select(StageAttempt.id)
            .where(
                StageAttempt.user_id == actor.user_id,
                StageAttempt.course_id == page.course_id,
            )
            .order_by(StageAttempt.id)
        )
        digest = hashlib.sha256()
        for identifier in identifiers:
            digest.update(identifier.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()

    @staticmethod
    def _historical_response_restricted(turn: AiInteraction, limited: bool) -> bool:
        """The caller has scoped the turn to this user's course. Only hints remain."""
        return limited and _data(turn).get("assessment_limited") is not True

    def _check_assessment_transition(
        self,
        session: Session,
        actor: Principal,
        authority: AgentAuthority,
        request: AgentAsk,
        lease: AgentLease,
    ) -> None:
        limited = self._assessment_limited(session, actor, authority, request.page)
        if limited and (
            request.explanation == "full"
            or request.use_my_answer or isinstance(request, ImageAsk)
            or request.tool_problem is not None
            or request.prepare_problem
        ):
            raise CourseAgentError("global_qa_assessment_hints_only", 403)
        if (
            self._assessment_marker(session, actor, authority, request.page)
            != lease.assessment_marker
            or (limited and not lease.assessment_limited)
        ):
            # A hint prepared before an assessment may contain a different
            # context and must be regenerated under the restricted rules.
            raise CourseAgentError("global_qa_request_changed", 409)

    def _retrieval_inputs(
        self, session: Session, authority: AgentAuthority, request: AgentAsk
    ) -> tuple[
        list[RetrievalDocument],
        tuple[str, ...],
        str | None,
        int,
        list[tuple[KnowledgePoint, str, RetrievalDocument]] | None,
    ]:
        page = request.page
        scope = [
            authority.version.id,
            authority.binding_id,
            json.dumps(page.model_dump(), ensure_ascii=False, sort_keys=True),
            *authority.stage_ids,
        ]
        if authority.bank:
            documents = school_search_candidates()
            scope.append(authority.bank.bank_id)
            current, limit, candidates = page.school_topic, 2, None
        else:
            candidates = course_search_candidates(
                session,
                version=authority.version,
                stage_ids=authority.stage_ids,
                include_structured=True,
            )
            documents = [document for _, _, document in candidates]
            scope.extend(sorted(point.source_id + ":" + stage for point, stage, _ in candidates))
            current, limit = page.point_source_id, 3
            if current is not None and not any(
                point.source_id == current
                and (not page.stage_source_id or stage == page.stage_source_id)
                for point, stage, _ in candidates
            ):
                raise ValueError("point_not_in_current_scope")
        if current is not None and not any(document.key == current for document in documents):
            raise ValueError("point_not_in_current_scope")
        return documents, tuple(scope), current, limit, candidates

    def _retrieval_graph(
        self,
        session: Session,
        authority: AgentAuthority,
        candidates: list[tuple[KnowledgePoint, str, RetrievalDocument]] | None,
    ) -> KnowledgeGraph:
        if authority.bank:
            return load_school_graph(school_search_candidates())
        if candidates is None:
            raise ValueError("retrieval_graph_scope_invalid")
        return load_course_graph(session, authority.version, candidates)

    def _verify_prepared_graph(
        self,
        session: Session,
        authority: AgentAuthority,
        request: AgentAsk,
        candidates: list[tuple[KnowledgePoint, str, RetrievalDocument]] | None,
        prepared: PreparedSelection,
        *,
        relation_evidence: bool = False,
    ) -> None:
        if prepared.graph_fingerprint is not None:
            graph = self._retrieval_graph(session, authority, candidates)
            if relation_evidence:
                verify_relation_selection(
                    prepared,
                    graph,
                    request.message,
                    current=request.page.school_topic or request.page.point_source_id,
                    path_type=request.page.path_type,
                )
            else:
                verify_graph_selection(prepared, graph, request.message)
        elif prepared.graph_paths:
            raise ValueError("retrieval_graph_path_invalid")

    def _prepare_retrieval(self, actor: Principal, request: AgentAsk) -> PreparedSelection | None:
        if self.retriever is None:
            if (
                self.settings.global_qa_graph_enabled
                and relation_query_kind(request.message, request.page.path_type) is not None
            ):
                raise CourseAgentError("global_qa_temporarily_unavailable", 503)
            return None
        # Resolve the allowed corpus inside a short transaction. Model inference happens
        # after it closes; _register repeats authority and checks the exact snapshot.
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, request.page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            limited = self._assessment_limited(session, actor, authority, request.page)
            if limited and (
                request.explanation == "full"
                or request.use_my_answer or isinstance(request, ImageAsk)
                or request.tool_problem is not None
                or request.prepare_problem
            ):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            documents, scope, current, limit, candidates = self._retrieval_inputs(
                session, authority, request
            )
            retrieval_query = request.message
            history_ref = None
            regular_history = (
                self.settings.global_qa_contextual_followup_enabled
                and _history_for_retrieval_allowed(request)
            )
            keyword_history = _clarification_keyword_allowed(request)
            if not limited and (regular_history or keyword_history):
                assert request.conversation_id is not None
                conversation = self._owned(
                    session, actor, request.conversation_id, CONVERSATION, request.page.course_id
                )
                if conversation.id in exclusions.conversation_ids:
                    raise CourseAgentError("global_qa_item_not_found", 404)
                history, dependencies, latest_id = self._eligible_history(
                    session, actor, authority, request, state, exclusions, conversation.id,
                    hybrid=True,
                )
                source = (
                    self._history_retrieval_source(
                        session, actor, request, history, dependencies, latest_id
                    )
                    if regular_history else self._clarified_keyword_source(
                        session, actor, request, history, dependencies, latest_id,
                        documents, current,
                    )
                )
                if source is not None:
                    retrieval_query = (
                        _history_retrieval_query(source[0], request.message)
                        if regular_history
                        else _history_retrieval_query(request.message, source[0].strip()[:300])
                    )
                    history_ref = source[1]
            try:
                graph = (
                    self._retrieval_graph(session, authority, candidates)
                    if self.settings.global_qa_graph_enabled
                    and current is not None
                    and relation_query_kind(request.message, request.page.path_type) is not None
                    else None
                )
            except ValueError:
                raise CourseAgentError("global_qa_temporarily_unavailable", 503) from None
        try:
            engine = self.retriever
            if (
                self.settings.global_qa_retrieval_mode == "hybrid"
                and not limited and history_ref is None
                and not isinstance(request, ImageAsk) and not request.use_my_answer
                and not request.prepare_problem and request.tool_problem is None
                and not request.page.exam_question_id and not request.page.school_question_id
            ):
                engine = QuestionCoverage(engine)
            prepared = engine.prepare(
                retrieval_query, documents, scope=scope, current=current, limit=limit
            )
            if history_ref is not None:
                prepared = replace(prepared, query_history_ref=history_ref)
            return (
                prepare_relation_selection(
                    prepared,
                    graph,
                    request.message,
                    current=current,
                    path_type=request.page.path_type,
                )
                if graph is not None
                else prepared
            )
        except Exception as error:
            # Only log the failure type; model errors may contain input or paths.
            logger.warning("Local course retrieval failed: %s", type(error).__name__)
            raise CourseAgentError("global_qa_temporarily_unavailable", 503) from None

    def _course_context(
        self,
        session: Session,
        actor: Principal,
        authority: AgentAuthority,
        request: AgentAsk,
        selected_keys: tuple[str, ...] | None,
        candidates: list[tuple[KnowledgePoint, str, RetrievalDocument]] | None,
        *,
        prepared: PreparedSelection | None = None,
        relation_evidence: bool = False,
    ) -> AgentContext:
        if authority.bank:
            context = collect_school_context(
                request, bank=authority.bank, selected_keys=selected_keys
            )
        else:
            initial = AgentContext()
            if request.page.path_type == "exam_408":
                add_exam_question_context(initial, session, request, authority.version)
            context = collect_course_context(
                session,
                user_id=actor.user_id,
                request=request,
                version=authority.version,
                stage_ids=authority.stage_ids,
                binding_id=authority.binding_id,
                initial=initial,
                selected_keys=selected_keys,
                search_candidates=candidates,
            )
        if relation_evidence and prepared is not None and prepared.graph_fingerprint is not None:
            try:
                add_relation_evidence(
                    context,
                    prepared,
                    self._retrieval_graph(session, authority, candidates),
                    page=request.page,
                    candidates=candidates,
                    version_label=authority.version.label,
                )
            except ValueError:
                raise CourseAgentError("content_generation_changed", 409) from None
        return context

    def _context_digest(self, context: AgentContext) -> str:
        return self._digest(
            {
                "evidence": [item.model_dump() for item in context.evidence],
                "resources": [item.model_dump() for item in context.resources],
                "topics": context.topics,
                "omitted": context.omitted,
            }
        )

    def _history_payload(self, data: dict[str, Any]) -> dict[str, str]:
        response = data.get("response")
        if not isinstance(data.get("question"), str) or not isinstance(response, dict):
            raise ValueError("retrieval_history_invalid")
        paragraphs = response.get("paragraphs")
        if not isinstance(paragraphs, list) or any(
            not isinstance(part, dict) or not isinstance(part.get("text"), str)
            for part in paragraphs
        ):
            raise ValueError("retrieval_history_invalid")
        return {
            "question": data["question"],
            "answer": "\n".join(part["text"] for part in paragraphs)[:1500],
        }

    def _eligible_history(
        self,
        session: Session,
        actor: Principal,
        authority: AgentAuthority,
        request: AgentAsk,
        state: AiInteraction,
        exclusions: MemoryExclusions,
        conversation_id: str,
        *,
        hybrid: bool,
    ) -> tuple[list[dict[str, str]], list[dict[str, str]], str | None]:
        prior = session.scalars(
            select(AiInteraction)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.purpose == TURN,
                AiInteraction.structured_output["conversation_id"].as_string() == conversation_id,
                AiInteraction.processing_status == "completed",
                AiInteraction.path_type == request.page.path_type,
                AiInteraction.content_version_id == authority.version.id,
                AiInteraction.course_path_binding_id == authority.binding_id,
            )
            .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
            .limit(6)
        ).all()
        latest_id = prior[0].id if prior else None
        history: list[dict[str, str]] = []
        dependencies: list[dict[str, str]] = []
        visited: set[str] = {"__current_turn__"}
        for old in prior:
            data = _data(old)
            if old.id in exclusions.source_turn_ids or old.id in exclusions.record_ids:
                continue
            if data.get("has_image") or data.get("declined_memory"):
                continue
            if data.get("personal_answer_used") and not request.use_my_answer:
                continue
            if data.get("memory_generation") != int(_data(state).get("generation", 0)):
                continue
            if data.get("memory_journal_head") != exclusions.head:
                continue
            if hybrid != ("retrieval_snapshot" in data):
                continue
            candidate_visited = set(visited)
            try:
                self._verify_turn_snapshot(session, actor, old, visited=candidate_visited)
                payload = self._history_payload(data)
            except CourseAgentError as error:
                if error.status != 409:
                    raise
                continue
            except ValueError:
                continue
            visited = candidate_visited
            history.append(payload)
            if hybrid:
                dependencies.append({"turn_id": old.id, "digest": self._digest(payload)})
            if len(history) == 3:
                break
        history.reverse()
        dependencies.reverse()
        return history, dependencies, latest_id

    def _history_retrieval_source(
        self,
        session: Session,
        actor: Principal,
        request: AgentAsk,
        history: list[dict[str, str]],
        dependencies: list[dict[str, str]],
        latest_id: str | None,
    ) -> tuple[str, tuple[str, str]] | None:
        # Never fall back to an older topic if the latest turn was excluded or
        # already contains only another ambiguous follow-up.
        if not history or not dependencies or dependencies[-1]["turn_id"] != latest_id:
            return None
        latest_in_conversation = session.scalar(
            select(AiInteraction.id)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == request.page.course_id,
                AiInteraction.purpose == TURN,
                AiInteraction.structured_output["conversation_id"].as_string()
                == request.conversation_id,
                AiInteraction.processing_status == "completed",
            )
            .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
            .limit(1)
        )
        if latest_in_conversation != latest_id:
            return None
        page = request.page
        anchor_field = "school_topic" if page.path_type == "final_review" else "point_source_id"
        current_anchor = getattr(page, anchor_field)
        row = session.get(AiInteraction, latest_id)
        snapshot = _data(row).get("retrieval_snapshot") if row is not None else None
        old_page = snapshot.get("page") if isinstance(snapshot, dict) else None
        if not isinstance(old_page, dict):
            return None
        # Treat a missing anchor as unknown, including when the previous page had one.
        if old_page.get(anchor_field) != current_anchor:
            return None
        # An omitted stage is unknown, not evidence that it matches the old stage.
        if old_page.get("stage_source_id") != page.stage_source_id:
            return None
        question = history[-1]["question"].strip()
        if not question or _is_anaphoric_followup(question):
            return None
        reference = dependencies[-1]
        return question, (reference["turn_id"], reference["digest"])

    def _clarified_keyword_source(
        self,
        session: Session,
        actor: Principal,
        request: AgentAsk,
        history: list[dict[str, str]],
        dependencies: list[dict[str, str]],
        latest_id: str | None,
        documents: list[RetrievalDocument],
        current: str | None,
    ) -> tuple[str, tuple[str, str]] | None:
        # Only recover the immediately preceding topic after our own neutral
        # clarification. Never infer a topic from an unrelated later question.
        if (
            not _clarification_keyword_allowed(request)
            or len(history) < 2
            or len(dependencies) < 2
            or dependencies[-1]["turn_id"] != latest_id
            or current is None
        ):
            return None
        latest_in_conversation = session.scalar(
            select(AiInteraction.id)
            .where(
                AiInteraction.user_id == actor.user_id,
                AiInteraction.course_id == request.page.course_id,
                AiInteraction.purpose == TURN,
                AiInteraction.structured_output["conversation_id"].as_string()
                == request.conversation_id,
                AiInteraction.processing_status == "completed",
            )
            .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
            .limit(1)
        )
        if latest_in_conversation != latest_id:
            return None
        guard_row = session.get(AiInteraction, latest_id)
        prior_row = session.get(AiInteraction, dependencies[-2]["turn_id"])
        if guard_row is None or prior_row is None:
            return None
        guard_data, prior_data = _data(guard_row), _data(prior_row)
        guard_snapshot = guard_data.get("retrieval_snapshot")
        prior_snapshot = prior_data.get("retrieval_snapshot")
        if not isinstance(guard_snapshot, dict) or not isinstance(prior_snapshot, dict):
            return None
        guard_dependencies = guard_snapshot.get("history_dependencies")
        if not isinstance(guard_dependencies, list) or not guard_dependencies:
            return None
        if guard_dependencies[-1] != dependencies[-2]:
            return None
        response = guard_data.get("response")
        parts = response.get("paragraphs") if isinstance(response, dict) else None
        repairs = guard_data.get("answer_presentation_repairs")
        if (
            not isinstance(repairs, list)
            or "anaphoric_clarification_neutralized" not in repairs
            or not isinstance(parts, list)
            or len(parts) != 1
            or not isinstance(parts[0], dict)
            or parts[0].get("text") != FOLLOWUP_CLARIFICATION
        ):
            return None
        page = request.page
        anchor_field = "school_topic" if page.path_type == "final_review" else "point_source_id"
        for snapshot in (guard_snapshot, prior_snapshot):
            old_page = snapshot.get("page")
            if (
                not isinstance(old_page, dict)
                or old_page.get(anchor_field) != getattr(page, anchor_field)
                or old_page.get("stage_source_id") != page.stage_source_id
            ):
                return None
        keyword = request.message.strip().casefold()
        current_doc = next((item for item in documents if item.key == current), None)
        prior_question = history[-2]["question"].strip()
        if (
            current_doc is None
            or keyword in current_doc.text.casefold()
            or keyword not in history[-2]["answer"].casefold()
            or not prior_question
            or _is_anaphoric_followup(prior_question)
        ):
            return None
        reference = dependencies[-2]
        return prior_question, (reference["turn_id"], reference["digest"])

    def _verify_content_snapshot(
        self,
        session: Session,
        actor: Principal,
        authority: AgentAuthority,
        request: AgentAsk,
        snapshot: Any,
    ) -> AgentContext:
        if (
            not isinstance(snapshot, dict)
            or snapshot.get("version") not in (2, 3, 4)
            or (snapshot.get("version") in (3, 4)) != ("graph" in snapshot)
            or not isinstance(snapshot.get("scope_fingerprint"), str)
            or not isinstance(snapshot.get("context_digest"), str)
            or re.fullmatch(r"[0-9a-f]{64}", snapshot["scope_fingerprint"]) is None
            or re.fullmatch(r"[0-9a-f]{64}", snapshot["context_digest"]) is None
            or (
                "answer_evidence_digest" in snapshot
                and (
                    not isinstance(snapshot["answer_evidence_digest"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", snapshot["answer_evidence_digest"]) is None
                )
            )
            or not isinstance(snapshot.get("keys"), list)
            or any(not isinstance(key, str) for key in snapshot["keys"])
            or not isinstance(snapshot.get("history_dependencies"), list)
            or len(snapshot["history_dependencies"]) > 3
            or not isinstance(snapshot.get("seal"), str)
            or re.fullmatch(r"[0-9a-f]{64}", snapshot["seal"]) is None
        ):
            raise CourseAgentError("content_generation_changed", 409)
        try:
            unsigned = {key: value for key, value in snapshot.items() if key != "seal"}
            if not hmac.compare_digest(snapshot["seal"], self._digest(unsigned)):
                raise ValueError("retrieval_snapshot_invalid")
            documents, scope, current, limit, candidates = self._retrieval_inputs(
                session, authority, request
            )
            prepared = PreparedSelection(
                snapshot["scope_fingerprint"], text_sha256(request.message), tuple(snapshot["keys"])
            )
            if "graph" in snapshot:
                restore = (
                    restore_relation_selection
                    if snapshot["version"] == 4
                    else restore_graph_selection
                )
                prepared = restore(prepared, snapshot["graph"])
            keys = verify_prepared_selection(
                prepared,
                documents,
                scope=scope,
                query=request.message,
                current=current,
                limit=limit,
            )
            self._verify_prepared_graph(
                session,
                authority,
                request,
                candidates,
                prepared,
                relation_evidence=snapshot["version"] == 4,
            )
            context = self._course_context(
                session,
                actor,
                authority,
                request,
                keys,
                candidates,
                prepared=prepared,
                relation_evidence=snapshot["version"] == 4,
            )
            digest = self._context_digest(context)
            if not hmac.compare_digest(snapshot["context_digest"], digest):
                raise ValueError("retrieval_context_changed")
            if "answer_evidence_digest" in snapshot:
                answer_ids = [item.id for item in context.for_new_answer().evidence]
                if not hmac.compare_digest(
                    snapshot["answer_evidence_digest"], self._digest(answer_ids)
                ):
                    raise ValueError("retrieval_answer_evidence_changed")
        except (LookupError, ValueError):
            raise CourseAgentError("content_generation_changed", 409) from None
        return context

    def _verify_history_dependencies(
        self,
        session: Session,
        actor: Principal,
        snapshot: dict[str, Any],
        course_id: str,
        visited: set[str],
        active: set[str],
    ) -> None:
        references = snapshot.get("history_dependencies")
        if not isinstance(references, list) or len(references) > 3:
            raise CourseAgentError("content_generation_changed", 409)
        ids = set()
        for reference in references:
            if (
                not isinstance(reference, dict)
                or not isinstance(reference.get("turn_id"), str)
                or not isinstance(reference.get("digest"), str)
                or re.fullmatch(r"[0-9a-f]{64}", reference["digest"]) is None
                or reference["turn_id"] in ids
            ):
                raise CourseAgentError("content_generation_changed", 409)
            identifier = reference["turn_id"]
            ids.add(identifier)
            row = session.scalar(
                select(AiInteraction).where(
                    AiInteraction.id == identifier,
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.course_id == course_id,
                    AiInteraction.purpose == TURN,
                    AiInteraction.processing_status == "completed",
                )
            )
            if row is None or "retrieval_snapshot" not in _data(row):
                raise CourseAgentError("content_generation_changed", 409)
            try:
                digest = self._digest(self._history_payload(_data(row)))
                if not hmac.compare_digest(reference["digest"], digest):
                    raise ValueError("retrieval_history_changed")
            except ValueError:
                raise CourseAgentError("content_generation_changed", 409) from None
            self._verify_turn_snapshot(session, actor, row, visited=visited, active=active)

    def _verify_turn_snapshot(
        self,
        session: Session,
        actor: Principal,
        turn: AiInteraction,
        *,
        visited: set[str] | None = None,
        active: set[str] | None = None,
    ) -> AgentContext | None:
        data = _data(turn)
        if "retrieval_snapshot" not in data:
            return None  # Older answers retain their existing semantics, without new raw excerpts.
        visited = visited if visited is not None else set()
        active = active if active is not None else set()
        if turn.id in active or (
            turn.id not in visited and len(visited) >= MAX_HISTORY_DEPENDENCIES
        ):
            raise CourseAgentError("content_generation_changed", 409)
        if turn.id in visited:
            return None
        visited.add(turn.id)
        active.add(turn.id)
        snapshot = data["retrieval_snapshot"]
        try:
            if not isinstance(snapshot, dict) or not isinstance(data.get("question"), str):
                raise ValueError("retrieval_snapshot_invalid")
            page = AgentPage.model_validate(snapshot.get("page"))
            request = AgentAsk.model_validate(
                {
                    "page": page,
                    "message": data["question"],
                    "explanation": snapshot.get("explanation"),
                }
            )
        except ValueError:
            raise CourseAgentError("content_generation_changed", 409) from None
        authority = require_agent_authority(session, actor, self.settings, page)
        if (turn.content_version_id, turn.course_path_binding_id) != (
            authority.version.id,
            authority.binding_id,
        ):
            raise CourseAgentError("content_generation_changed", 409)
        # Only an already completed, owned school turn may use the exact approved
        # previous corpus. New dispatch and publish checks always use current data.
        with school_static_revision(STATIC_CONTENT_SHA256):
            try:
                context = self._verify_content_snapshot(
                    session, actor, authority, request, snapshot
                )
            except CourseAgentError as error:
                if (
                    error.code != "content_generation_changed"
                    or authority.bank is None
                    or turn.user_id != actor.user_id
                    or turn.purpose != TURN
                    or turn.processing_status != "completed"
                    or not legacy_school_revision_available()
                ):
                    raise
                with school_static_revision(LEGACY_STATIC_CONTENT_SHA256):
                    context = self._verify_content_snapshot(
                        session, actor, authority, request, snapshot
                    )
            self._verify_history_dependencies(
                session, actor, snapshot, page.course_id, visited, active
            )
        active.remove(turn.id)
        return context

    def _response_with_source_excerpts(
        self,
        session: Session,
        actor: Principal,
        turn: AiInteraction,
        *,
        verified_context: AgentContext | None = None,
    ) -> dict[str, Any] | None:
        data = _data(turn)
        response = deepcopy(data.get("response"))
        if not isinstance(response, dict):
            return None
        # A process restart may drop optional work. Do not leave a stale pending
        # indication on history reads or turn replay, or automatically re-dispatch it.
        if response.get("memory_status") == "pending" and self._memory_expired(data):
            response["memory_status"] = "skipped"
        citations = response.get("citations")
        if not isinstance(citations, list):
            return response
        for citation in citations:
            if isinstance(citation, dict):
                citation.pop("excerpt", None)
        snapshot = data.get("retrieval_snapshot")
        if data.get("citation_excerpt_version") != 1 or not isinstance(snapshot, dict):
            return response
        try:
            context = verified_context
            if context is None:
                context = self._verify_turn_snapshot(session, actor, turn)
            if context is None:
                return response
            source_page = AgentPage.model_validate(snapshot["page"])
            authority = require_agent_authority(session, actor, self.settings, source_page)
            if self._assessment_limited(session, actor, authority, source_page):
                return response
        except CourseAgentError:
            # Keep the existing historical answer readable, but never widen raw
            # source access after withdrawal, version changes or assessment limits.
            return response
        evidence = {item.id: item for item in context.evidence}
        for citation in citations:
            if not isinstance(citation, dict):
                continue
            identifier = citation.get("id")
            source = evidence.get(identifier) if isinstance(identifier, str) else None
            if source is not None and all(
                citation.get(name) == getattr(source, name)
                for name in ("label", "source", "url", "version")
            ):
                citation["excerpt"] = source.text
        return response

    def _register(
        self,
        actor: Principal,
        request: AgentAsk,
        request_id: str,
        prepared: PreparedSelection | None = None,
        *,
        replay_only: bool = False,
    ) -> AgentLease | dict[str, Any] | None:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, request.page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            limited = self._assessment_limited(session, actor, authority, request.page)
            if limited and (
                request.explanation == "full"
                or request.use_my_answer or isinstance(request, ImageAsk)
                or request.tool_problem is not None
                or request.prepare_problem
            ):
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            if request.interpret_only and (limited or self.retriever is None or authority.teacher):
                raise CourseAgentError("global_qa_assessment_hints_only",403)
            if replay_only:
                completed = session.scalar(
                    select(AiInteraction.id).where(
                        AiInteraction.user_id == actor.user_id,
                        AiInteraction.client_request_id == request_id,
                        AiInteraction.processing_status == "completed",
                    )
                )
                if completed is None:
                    return None
            selected_keys = None
            search_candidates = None
            documents: list[RetrievalDocument] = []
            current: str | None = None
            if prepared is not None:
                documents, scope, current, limit, search_candidates = self._retrieval_inputs(
                    session, authority, request
                )
                try:
                    retrieval_query = request.message
                    if prepared.query_history_ref is not None:
                        regular_history = (
                            self.settings.global_qa_contextual_followup_enabled
                            and _history_for_retrieval_allowed(request)
                        )
                        keyword_history = _clarification_keyword_allowed(request)
                        if limited or not (regular_history or keyword_history):
                            raise ValueError("retrieval_history_changed")
                        assert request.conversation_id is not None
                        previous_conversation = self._owned(
                            session, actor, request.conversation_id, CONVERSATION,
                            request.page.course_id,
                        )
                        if previous_conversation.id in exclusions.conversation_ids:
                            raise ValueError("retrieval_history_changed")
                        history, dependencies, latest_id = self._eligible_history(
                            session, actor, authority, request, state, exclusions,
                            previous_conversation.id, hybrid=True,
                        )
                        source = (
                            self._history_retrieval_source(
                                session, actor, request, history, dependencies, latest_id
                            )
                            if regular_history else self._clarified_keyword_source(
                                session, actor, request, history, dependencies, latest_id,
                                documents, current,
                            )
                        )
                        if source is None or source[1] != prepared.query_history_ref:
                            raise ValueError("retrieval_history_changed")
                        retrieval_query = (
                            _history_retrieval_query(source[0], request.message)
                            if regular_history
                            else _history_retrieval_query(request.message, source[0].strip()[:300])
                        )
                    selected_keys = verify_prepared_selection(
                        prepared,
                        documents,
                        scope=scope,
                        query=retrieval_query,
                        current=current,
                        limit=limit,
                    )
                    self._verify_prepared_graph(
                        session,
                        authority,
                        request,
                        search_candidates,
                        prepared,
                        relation_evidence=True,
                    )
                except ValueError:
                    raise CourseAgentError("content_generation_changed", 409) from None
            if request.conversation_id:
                conversation = self._owned(
                    session, actor, request.conversation_id, CONVERSATION, request.page.course_id
                )
            else:
                conversation_key = "gqa:conversation:" + request_id.removeprefix("gqa:")
                existing_conversation = session.scalar(
                    select(AiInteraction)
                    .where(
                        AiInteraction.user_id == actor.user_id,
                        AiInteraction.purpose == CONVERSATION,
                        AiInteraction.client_request_id == conversation_key,
                    )
                    .with_for_update()
                )
                if existing_conversation is None:
                    if replay_only:
                        return None
                    conversation = self._new_row(
                        actor,
                        authority,
                        CONVERSATION,
                        conversation_key,
                        {"title": request.message.strip()[:60]},
                        request.page.path_type,
                    )
                    session.add(conversation)
                    session.flush()
                else:
                    conversation = existing_conversation
                if conversation.course_id != request.page.course_id:
                    raise CourseAgentError("client_request_id_conflict", 409)
            if (
                conversation.id in exclusions.conversation_ids
                or conversation.processing_status == "forgotten"
            ):
                raise CourseAgentError("global_qa_item_not_found", 404)
            request_data = request.model_dump()
            if isinstance(request, ImageAsk):
                request_data["image_digest"] = self._digest({"pixels": request.picture.url})
            # Preserve keys issued before the optional tool field existed.
            if request.tool_problem is None:
                request_data.pop("tool_problem", None)
            if not request.prepare_problem:
                request_data.pop("prepare_problem", None)
            fingerprint = self._digest(request_data)
            turn = session.scalar(
                select(AiInteraction)
                .where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.client_request_id == request_id,
                )
                .with_for_update()
            )
            if turn:
                if turn.purpose != TURN or turn.request_fingerprint != fingerprint:
                    raise CourseAgentError("client_request_id_conflict", 409)
                if (
                    turn.id in exclusions.source_turn_ids
                    or turn.id in exclusions.record_ids
                    or turn.processing_status == "forgotten"
                ):
                    raise CourseAgentError("global_qa_item_not_found", 404)
                if (
                    turn.content_version_id != authority.version.id
                    or turn.course_path_binding_id != authority.binding_id
                ):
                    raise CourseAgentError("content_generation_changed", 409)
                if turn.processing_status == "completed":
                    if self._historical_response_restricted(turn, limited):
                        raise CourseAgentError("global_qa_assessment_hints_only", 403)
                    if (
                        _data(turn).get("memory_generation")
                        != int(_data(state).get("generation", 0))
                        or _data(turn).get("memory_journal_head") != exclusions.head
                    ):
                        raise CourseAgentError("global_qa_memory_changed", 409)
                    cached = _data(turn).get("response")
                    if not isinstance(cached, dict):
                        raise CourseAgentError("global_qa_saved_response_invalid")
                    verified_context = None
                    if "retrieval_snapshot" in _data(turn):
                        verified_context = self._verify_turn_snapshot(session, actor, turn)
                    return self._response_with_source_excerpts(
                        session, actor, turn, verified_context=verified_context
                    )
                if (
                    turn.processing_status in {"processing", "answer_ready"}
                    and turn.processing_started_at
                    and (utc_now() - _as_utc(turn.processing_started_at))
                    < timedelta(seconds=2 * self.settings.model_timeout_seconds + 30)
                ):
                    raise CourseAgentError("global_qa_request_in_progress", 409)
                if isinstance(request, ImageAsk) or turn.attempt_count >= 3:
                    raise CourseAgentError("global_qa_retry_limit", 409)
            else:
                turn = self._new_row(
                    actor,
                    authority,
                    TURN,
                    request_id,
                    {
                        "conversation_id": conversation.id,
                        "question": request.message,
                        "personal_answer_used": (
                            request.use_my_answer or isinstance(request, ImageAsk)
                        ),
                        "has_image": isinstance(request, ImageAsk),
                        "declined_memory": _declines_memory(request.message),
                    },
                    request.page.path_type,
                    status="processing",
                )
                turn.request_fingerprint = fingerprint
                session.add(turn)
            # A conversation has one in-flight answer; two different submissions cannot race it.
            other = session.scalar(
                select(AiInteraction.id)
                .where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.purpose == TURN,
                    AiInteraction.structured_output["conversation_id"].as_string()
                    == conversation.id,
                    AiInteraction.processing_status.in_(("processing", "answer_ready")),
                    AiInteraction.id != turn.id,
                    AiInteraction.processing_started_at
                    > utc_now() - timedelta(seconds=2 * self.settings.model_timeout_seconds + 30),
                )
                .limit(1)
            )
            if other:
                raise CourseAgentError("global_qa_request_in_progress", 409)
            context = self._course_context(
                session,
                actor,
                authority,
                request,
                selected_keys,
                search_candidates,
                prepared=prepared,
                relation_evidence=True,
            )
            # Keep this same restricted view for the prompt and output validator.
            answer_context = context.for_new_answer()
            retrieval_snapshot = None
            # Do not reintroduce pre-assessment answers through free-form
            # memories while only general hints are allowed.
            memory_rows = (
                [] if limited or isinstance(request, ImageAsk)
                else self._memory_rows(session, actor, request.page.course_id, exclusions)
            )
            # A timed follow-up is not a permanent or unrelated learner trait.
            check = lesson_check(request, context, limited)
            memory_rows = [
                row for row in memory_rows
                if not _data(row).get("revisit_id") or (
                    check and row.path_type == request.page.path_type
                    and _data(row)["revisit_id"] == check["id"]
                    and row.content_version_id == authority.version.id
                    and row.course_path_binding_id == authority.binding_id
                    and _data(row)["due"] > int(utc_now().timestamp()) - 7 * 86400
                    and not set(_data(row).get("origin_turn_ids", [])) & exclusions.source_turn_ids
                )
            ]
            terms = set(
                re.findall(
                    r"[a-zA-Z0-9]{2,}|[\u4e00-\u9fff]{2}",
                    request.message + " ".join(context.topics),
                )
            )

            def relevance(row: AiInteraction) -> tuple[int, int, int]:
                data = _data(row)
                return (
                    int(bool(data.get("manual"))),
                    int(data.get("kind") in {"preference", "learning_goal"}),
                    sum(term.lower() in str(data.get("text", "")).lower() for term in terms),
                )

            memory_rows.sort(key=relevance, reverse=True)
            memories = [
                {
                    "kind": _data(row).get("kind"),
                    "text": _data(row).get("text"),
                    "user_corrected": bool(_data(row).get("manual")),
                }
                for row in memory_rows[:12]
            ]
            history_dependencies: list[dict[str, str]] = []
            if limited:
                history, latest_id = [], None
            else:
                history, history_dependencies, latest_id = self._eligible_history(
                    session, actor, authority, request, state, exclusions, conversation.id,
                    hybrid=prepared is not None,
                )
            source = None
            if prepared is not None and not limited and _history_for_retrieval_allowed(request):
                source = self._history_retrieval_source(
                    session, actor, request, history, history_dependencies, latest_id
                )
            elif prepared is not None and not limited and _clarification_keyword_allowed(request):
                source = self._clarified_keyword_source(
                    session, actor, request, history, history_dependencies, latest_id,
                    documents, current,
                )
            if (
                prepared is not None
                and prepared.query_history_ref is not None
                and (source is None or source[1] != prepared.query_history_ref)
            ):
                raise CourseAgentError("content_generation_changed", 409)
            turn_data = _data(turn)
            if prepared is not None:
                retrieval_snapshot = {
                    "version": 4 if prepared.graph_fingerprint is not None else 2,
                    "scope_fingerprint": prepared.scope_fingerprint,
                    "keys": list(prepared.keys),
                    "context_digest": self._context_digest(context),
                    "answer_evidence_digest": self._digest(
                        [item.id for item in answer_context.evidence]
                    ),
                    "page": request.page.model_dump(),
                    "explanation": request.explanation,
                    "history_dependencies": history_dependencies,
                }
                graph_proof = relation_snapshot(prepared)
                if graph_proof is not None:
                    retrieval_snapshot["graph"] = graph_proof
                retrieval_snapshot["seal"] = self._digest(retrieval_snapshot)
                turn_data["retrieval_snapshot"] = retrieval_snapshot
                turn.structured_output = turn_data
            elif "retrieval_snapshot" in turn_data:
                turn.structured_output = {
                    key: value for key, value in turn_data.items() if key != "retrieval_snapshot"
                }
            # Preserve the full canonical context in the sealed snapshot. New
            # answers may cite substantive excerpts, not standalone headings.
            summary = (
                {} if isinstance(request, ImageAsk)
                else self._summary(session, actor, authority, request.page)
            )
            if check and request.page.point_source_id and not authority.bank:
                move = lesson_decision(
                    session, actor.user_id, authority, request.page,
                    graph_enabled=self.settings.global_qa_graph_enabled,
                )
                if move:
                    # Only the instructional move reaches the model. Keep personal
                    # record counts, source attempts and navigation targets local.
                    summary["teaching_suggestion"] = move["prompt"]
            prompt = build_agent_prompt(
                request,
                answer_context,
                summary=summary,
                shared_answers=self._shared_answers(session, actor, request),
                history=history,
                memories=memories,
                assessment_limited=limited,
            )
            reading_topics = None
            if request.interpret_only or (
                self.auto_clarify and not limited and not authority.teacher
                and self.retriever is not None and documents and intent.needs_clarification(request)
            ):
                reading_topics = intent.options(sorted(d.key for d in documents)) or None
                if request.interpret_only and not reading_topics:
                    raise CourseAgentError("course_scope_unavailable",409)
                if reading_topics:
                    prompt = intent.prompt(request.message, reading_topics, enhanced=True)
            completing = (
                self.auto_clarify and not limited and not authority.teacher and history
                and history_dependencies and history_dependencies[-1]["turn_id"] == latest_id
                and not isinstance(request, ImageAsk)
                and history[-1]["answer"].startswith(("还差一个条件。", "有两处条件需要先核对。"))
                and (question_conditions.missing(history[-1]["question"])
                     or question_conditions.conflict(history[-1]["question"]))
                and intent.parameter_reply(request.message)
            )
            purpose = (
                "global_course_qa_complex" if reading_topics or completing
                else answer_purpose(request)
            )
            if completing:
                prompt = (
                    "本轮是对上一轮追问的参数确认。使用刚补充的值替代有冲突的同一参数，"
                    "沿用没有变化的条件。若仍有歧义，只问最关键的一点；否则继续讲下一步。"
                    "仍遵守下方讲解方式和证据约束。\n" + prompt
                )
            elif (purpose == "global_course_qa" and not isinstance(request, ImageAsk)
                  and not limited and request.explanation == "hint"):
                prompt = (
                    "普通答疑先说结论，再给关键理由。简单问题用一两段讲清，不复述题干，"
                    "不为凑段落编例子。只使用本轮提供的证据编号，补充说明的 evidence_ids 留空数组。"
                    "不需要推荐时 resource_ids 和 suggestions 都留空数组。\n" + prompt
                )
            budget_prompt = prompt
            if isinstance(request, ImageAsk):
                budget_prompt += " " * VISION_ALLOWANCE
            self._reserve(session, state, budget_prompt, purpose)
            # A retry after a code upgrade uses the current prompt, even when the
            # failed turn was created under an older version.
            turn.prompt_version = PROMPT_VERSION
            turn.attempt_count = (turn.attempt_count or 0) + 1
            turn.processing_status = "processing"
            turn.processing_started_at = utc_now()
            turn.error_code = None
            session.flush()
            return AgentLease(
                turn.id,
                conversation.id,
                turn.attempt_count,
                authority.version.id,
                authority.binding_id,
                int(_data(state).get("generation", 0)),
                exclusions.head,
                prompt,
                answer_context,
                retrieval_snapshot,
                source is not None and current is not None,
                history[-1]["answer"]
                if source is not None and history and _history_for_retrieval_allowed(request)
                else "",
                limited,
                self._assessment_marker(session, actor, authority, request.page),
                purpose,
                bool(completing or (
                    self.auto_clarify and intent.numeric_task_only(request.message)
                )),
                reading_topics,
            )

    def _image_signature(
        self, actor: Principal, page: AgentPage, identifier: str, digest: str, expires: int,
        policy: dict[str, Any],
    ) -> str:
        return self._digest([
            "bailian-image-once-v1", actor.user_id, actor.access_token_id, page.model_dump(),
            identifier, digest, expires, policy["visibility_revision"],
        ])

    def confirm_image(
        self, actor: Principal, page: AgentPage, identifier: str, digest: str
    ) -> dict[str, Any]:
        policy = self.policy(actor, page)
        if not policy["vision_available"] or not policy["consented"]:
            raise CourseAgentError("global_qa_image_confirmation_required", 403)
        expires = int(utc_now().timestamp()) + 120
        signature = self._image_signature(actor, page, identifier, digest, expires, policy)
        return {"ticket": f"{expires}.{signature}"}

    def answer(
        self, actor: Principal, request: AgentAsk, request_id: str, *, image_ticket: str = ""
    ) -> dict[str, Any]:
        if reason := _storage_request(request.message):
            raise CourseAgentError(reason, 422)
        if isinstance(request, ImageAsk):
            policy = self.policy(actor, request.page)
            if not policy["vision_available"]:
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            stamp, _, signature = image_ticket.partition(".")
            expires = int(stamp) if re.fullmatch("[0-9]{10}", stamp) else 0
            expected = self._image_signature(
                actor, request.page, request_id, request.confirmation_digest(),
                expires, policy,
            )
            if (
                not policy["consented"] or expires <= int(utc_now().timestamp())
                or not signature.isascii() or not hmac.compare_digest(signature, expected)
            ):
                raise CourseAgentError("global_qa_image_confirmation_required", 403)
        with self._work_scope(actor, request.page, "answer"):
            return self._answer(actor, request, request_id)

    def _check_before_dispatch(
        self, actor: Principal, request: AgentAsk, lease: AgentLease
    ) -> AgentDispatchLease:
        """Check current authority, then hold the owner's short dispatch gate."""
        gate: AgentDispatchLease | None = None
        try:
            with self.sessions.begin() as session:
                authority = require_agent_authority(session, actor, self.settings, request.page)
                state = self._state(session, actor, authority)
                exclusions = self._context_guard(state, actor)
                if (authority.version.id, authority.binding_id) != (
                    lease.version_id, lease.binding_id
                ):
                    raise CourseAgentError("content_generation_changed", 409)
                if (
                    int(_data(state).get("generation", 0)) != lease.generation
                    or exclusions.head != lease.journal_head
                ):
                    raise CourseAgentError("global_qa_memory_changed", 409)
                if (
                    lease.conversation_id in exclusions.conversation_ids
                    or lease.turn_id in exclusions.source_turn_ids
                ):
                    raise CourseAgentError("global_qa_item_not_found", 404)
                turn = self._owned(session, actor, lease.turn_id, TURN, request.page.course_id)
                if turn.attempt_count != lease.attempt or turn.processing_status != "processing":
                    raise CourseAgentError("global_qa_request_changed", 409)
                self._check_assessment_transition(session, actor, authority, request, lease)
                if lease.retrieval_snapshot is not None:
                    self._verify_content_snapshot(
                        session, actor, authority, request, lease.retrieval_snapshot
                    )
                    self._verify_history_dependencies(
                        session, actor, lease.retrieval_snapshot, request.page.course_id,
                        {"__current_turn__"}, set(),
                    )
                gate = self._acquire_dispatch(actor)
            return gate
        except BaseException:
            if gate is not None:
                gate.release()
            raise

    def _answer(self, actor: Principal, request: AgentAsk, request_id: str) -> dict[str, Any]:
        if self.retriever is not None:
            replay = self._register(actor, request, request_id, replay_only=True)
            if isinstance(replay, dict):
                return replay
        prepared = self._prepare_retrieval(actor, request)
        registration = self._register(actor, request, request_id, prepared)
        if isinstance(registration, dict):
            return registration
        assert registration is not None
        lease = registration
        try:
            dispatch = _DeferredDispatch(lambda: self._check_before_dispatch(actor, request, lease))
            try:
                generated = self.gateway.generate(
                    ModelRequest(
                        lease.purpose, PROMPT_VERSION, lease.prompt,
                        reading=lease.reading_topics is not None,
                        image=request.picture.url if isinstance(request, ImageAsk) else None,
                        on_dispatch=dispatch.release, before_dispatch=dispatch.begin,
                    )
                )
            finally:
                dispatch.release()
            if not dispatch.started:
                raise CourseAgentError("global_qa_temporarily_unavailable", 503)
            conditions_enabled = lease.reading_topics is None and answer_conditions_enabled(
                request, assessment_limited=lease.assessment_limited
            )
            prepare = (
                prepare_optional_problem_answer if conditions_enabled else prepare_agent_answer
            )
            text, worksheet = (
                unpack_scan(generated.text) if isinstance(request, ImageAsk) and request.scan_steps
                else (generated.text, None)
            )
            if lease.reading_topics is not None:
                text=intent.clarification(text,lease.reading_topics,request.message)
            candidate, presentation_repairs = prepare(
                text, lease.context.evidence, lease.context.resources
            )
            if (
                lease.has_followup_source
                and lease.reading_topics is None
                and _history_for_retrieval_allowed(request)
                and (
                    candidate.paragraphs[0].kind == "clarification"
                    or _refers_to_multiple_steps(request.message, lease.followup_answer)
                )
            ):
                # Never put guessed alternatives in the question itself. Keep
                # only short model suggestions literally present in the eligible
                # preceding answer, so the learner can choose or type a keyword.
                suggestions = [
                    item.strip() for item in candidate.suggestions
                    if _short_followup_keyword(item)
                    and item.strip().casefold() in lease.followup_answer.casefold()
                ]
                candidate = candidate.model_copy(update={
                    "paragraphs": [
                        AgentParagraph(kind="clarification", text=FOLLOWUP_CLARIFICATION)
                    ],
                    "resource_ids": [],
                    "suggestions": suggestions,
                })
                presentation_repairs += ("anaphoric_clarification_neutralized",)
            elif (
                prepared is not None
                and prepared.query_history_ref is not None
                and candidate.paragraphs[0].kind == "clarification"
                and len(candidate.paragraphs) > 1
            ):
                # A leading question means the target is unresolved. Do not show
                # guessed explanations after asking the learner to identify it.
                candidate = candidate.model_copy(update={
                    "paragraphs": [candidate.paragraphs[0]],
                    "resource_ids": [],
                    "suggestions": [],
                })
                presentation_repairs += ("ambiguous_followup_clarification_only",)
            if (not lease.assessment_limited and not isinstance(request,ImageAsk)
                and not request.tool_problem and not request.prepare_problem
                and not request.use_my_answer and any(
                    tutor_constraints.contradicts(p.text) for p in candidate.paragraphs
                    if p.kind in ("course","supplement")
                )):
                candidate = candidate.model_copy(update={
                    "paragraphs":[AgentParagraph(kind="clarification",
                        text="这里有一个条件和课程规则不一致。能把题目中的前提和要判断的结论分开写一下吗？")],
                    "resource_ids":[],"suggestions":[],"problem_suggestion":None,
                })
            if lease.retrieval_snapshot and lease.retrieval_snapshot["version"] == 4:
                candidate, labels_resolved = resolve_relation_resource_labels(
                    candidate, lease.context.resources, lease.context.evidence
                )
                if labels_resolved:
                    presentation_repairs += ("graph_resource_titles",)
            with self.sessions.begin() as session:
                authority = require_agent_authority(session, actor, self.settings, request.page)
                state = self._state(session, actor, authority)
                exclusions = self._context_guard(state, actor)
                if (authority.version.id, authority.binding_id) != (
                    lease.version_id,
                    lease.binding_id,
                ):
                    raise CourseAgentError("content_generation_changed", 409)
                if lease.retrieval_snapshot is not None:
                    self._verify_content_snapshot(
                        session, actor, authority, request, lease.retrieval_snapshot
                    )
                    self._verify_history_dependencies(
                        session,
                        actor,
                        lease.retrieval_snapshot,
                        request.page.course_id,
                        {"__current_turn__"},
                        set(),
                    )
                self._check_assessment_transition(session, actor, authority, request, lease)
                if (
                    int(_data(state).get("generation", 0)) != lease.generation
                    or exclusions.head != lease.journal_head
                ):
                    raise CourseAgentError("global_qa_memory_changed", 409)
                turn = self._owned(session, actor, lease.turn_id, TURN, request.page.course_id)
                if turn.attempt_count != lease.attempt or turn.processing_status != "processing":
                    raise CourseAgentError("global_qa_request_changed", 409)
                if (
                    lease.conversation_id in exclusions.conversation_ids
                    or lease.turn_id in exclusions.source_turn_ids
                ):
                    raise CourseAgentError("global_qa_item_not_found", 404)
                used = {eid for part in candidate.paragraphs for eid in part.evidence_ids}
                response: dict[str, Any] = {
                    "conversation_id": lease.conversation_id,
                    "turn_id": lease.turn_id,
                    "paragraphs": [p.model_dump() for p in candidate.paragraphs],
                    "citations": [
                        {
                            "id": e.id,
                            "label": e.label,
                            "source": e.source,
                            "url": e.url,
                            "version": e.version,
                        }
                        for e in lease.context.evidence
                        if e.id in used
                    ],
                    "resources": [
                        r.model_dump()
                        for r in lease.context.resources
                        if r.id in candidate.resource_ids
                    ],
                    "suggestions": candidate.suggestions,
                    "path_type": request.page.path_type,
                    "content_version_id": authority.version.id,
                    "binding_id": authority.binding_id,
                    "memory_status": "not_requested",
                }
                check = lesson_check(
                    request, lease.context.for_new_answer(), lease.assessment_limited
                )
                comparison = contrast(request, lease.context, lease.assessment_limited, check)
                if (request.explanation == "full" and not lease.assessment_limited
                    and not isinstance(request, ImageAsk) and not request.tool_problem
                    and not request.prepare_problem and not request.use_my_answer
                    and not request.page.exam_question_id and not request.page.school_question_id):
                    for finding in tutor_constraints.inspect(request.message,lease.context):
                        proof = finding.get("conditional_steps", [])
                        if (len(proof)>=2 and used.intersection(finding["candidates"])
                            and finding["status"] in {"partial","supported"}):
                            response["conditional_steps"] = proof
                            break
                on_lesson = bool(check and used.intersection(check["evidence_ids"]))
                if comparison and (
                    used.intersection(comparison["evidence_ids"])
                    or (on_lesson and check and check["id"] == comparison["anchor"])
                ):
                    response["contrast"] = {k:v for k,v in comparison.items()
                                            if k not in {"anchor","evidence_ids"}}
                if check and on_lesson:
                    response["lesson_check"] = {k: check[k] for k in ("id", "concept", "claim")}
                if request.tool_problem is not None:
                    response["tool_result"] = solve_study_problem(request.tool_problem)
                if (
                    (request.prepare_problem or conditions_enabled)
                    and candidate.problem_suggestion is not None
                ):
                    response["problem_suggestion"] = candidate.problem_suggestion.model_dump(
                        mode="json"
                    )
                turn.structured_output = {
                    **_data(turn),
                    "response": response,
                    "topics": lease.context.topics,
                    "usage": generated.usage,
                    "answer_presentation_repairs": list(presentation_repairs),
                    "memory_generation": lease.generation,
                    "memory_journal_head": lease.journal_head,
                    "assessment_limited": lease.assessment_limited,
                    "assessment_marker": lease.assessment_marker,
                }
                if lease.retrieval_snapshot is not None:
                    # Only a capability marker is persisted. Older program versions
                    # can still read responses without exposing new raw source bytes.
                    turn.structured_output = {**_data(turn), "citation_excerpt_version": 1}
                turn.output_text = "\n".join(p.text for p in candidate.paragraphs)
                turn.processing_status = "answer_ready"
                turn.provider, turn.model_name = generated.provider, generated.model_name
                turn.provider_request_ids = [generated.request_id] if generated.request_id else []
            # Queue only after the answer and the final access check have committed.
            defer_memory = False
            if (
                not request.use_my_answer
                and not isinstance(request, ImageAsk)
                and request.tool_problem is None
                and not request.prepare_problem
                and not lease.assessment_limited
                and lease.reading_topics is None
                and not lease.skip_auto_memory
                and not _declines_memory(request.message)
            ):
                if self.submit_memory is not None:
                    defer_memory = True
                    response["memory_status"] = "pending"
                else:
                    try:
                        memory_result = self.summarize_memory(actor, request.page, lease.turn_id)
                    except Exception:
                        response["memory_status"] = "pending"
                    else:
                        response["memory_status"] = memory_result["status"]
            # Memory work may take another provider round-trip; check access again before return.
            with self.sessions.begin() as session:
                authority = require_agent_authority(session, actor, self.settings, request.page)
                state = self._state(session, actor, authority)
                exclusions = self._context_guard(state, actor)
                if (authority.version.id, authority.binding_id) != (
                    lease.version_id,
                    lease.binding_id,
                ):
                    raise CourseAgentError("content_generation_changed", 409)
                if lease.retrieval_snapshot is not None:
                    self._verify_content_snapshot(
                        session, actor, authority, request, lease.retrieval_snapshot
                    )
                    self._verify_history_dependencies(
                        session,
                        actor,
                        lease.retrieval_snapshot,
                        request.page.course_id,
                        {"__current_turn__"},
                        set(),
                    )
                self._check_assessment_transition(session, actor, authority, request, lease)
                if (
                    exclusions.head != lease.journal_head
                    or int(_data(state).get("generation", 0)) != lease.generation
                ):
                    raise CourseAgentError("global_qa_memory_changed", 409)
                turn = self._owned(session, actor, lease.turn_id, TURN, request.page.course_id)
                turn.structured_output = {**_data(turn), "response": response}
                if defer_memory:
                    turn.structured_output = {
                        **_data(turn),
                        "memory_deadline": int(
                            utc_now().timestamp() + 5 * self.settings.model_timeout_seconds + 60
                        ),
                    }
                if turn.attempt_count != lease.attempt or turn.processing_status != "answer_ready":
                    raise CourseAgentError("global_qa_request_changed", 409)
                turn.processing_status = "completed"
                turn.result_type = "answered"
                visible_response = self._response_with_source_excerpts(
                    session,
                    actor,
                    turn,
                    verified_context=(
                        lease.context if lease.retrieval_snapshot is not None else None
                    ),
                )
                assert visible_response is not None
            if defer_memory and self.submit_memory is not None:
                try:
                    accepted = self.submit_memory(actor.user_id, partial(
                        self._background_memory, actor, request.page.model_copy(), lease.turn_id
                    ))
                except Exception:
                    accepted = False
                if not accepted:
                    visible_response["memory_status"] = "skipped"
                    self._skip_pending_memory(actor, lease.turn_id)
            # Never replay the extracted handwritten attempts into history, memory or logs.
            if worksheet is not None:
                visible_response["worksheet"] = worksheet.model_dump()
            return visible_response
        except Exception as error:
            self._fail(actor, lease, error)
            if isinstance(error, CourseAgentError):
                raise
            if isinstance(error, ModelGatewayError):
                raise CourseAgentError("global_qa_temporarily_unavailable", 503) from None
            if isinstance(error, (ValueError, ModelGatewayConfigurationError)):
                raise CourseAgentError("global_qa_response_invalid", 502) from None
            raise

    def _fail(self, actor: Principal, lease: AgentLease, error: Exception) -> None:
        with self.sessions.begin() as session:
            row = session.scalar(
                select(AiInteraction)
                .where(
                    AiInteraction.id == lease.turn_id,
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.purpose == TURN,
                )
                .with_for_update()
            )
            if (
                row
                and row.attempt_count == lease.attempt
                and row.processing_status in {"processing", "answer_ready"}
            ):
                row.processing_status = "failed"
                row.error_code = getattr(error, "code", "global_qa_failed")
                row.output_text = None
                row.structured_output = {k: v for k, v in _data(row).items() if k != "response"}

    def conversations(self, actor: Principal, page: AgentPage, offset: int = 0) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            exclusions = self._context_guard(
                self._state(session, actor, authority), actor, consent=False
            )
            rows = session.scalars(
                select(AiInteraction)
                .where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.course_id == page.course_id,
                    AiInteraction.purpose == CONVERSATION,
                    AiInteraction.processing_status == "completed",
                )
                .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
                .offset(offset)
                .limit(51)
            ).all()
            return {
                "items": [
                    {
                        "id": r.id,
                        "title": _data(r).get("title", "课程对话"),
                        "created_at": r.created_at.isoformat(),
                    }
                    for r in rows[:50]
                    if r.id not in exclusions.conversation_ids
                ],
                "next_offset": offset + 50 if len(rows) > 50 else None,
            }

    def request_status(self, actor: Principal, page: AgentPage, request_id: str) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            exclusions = self._context_guard(self._state(session, actor, authority), actor)
            row = session.scalar(
                select(AiInteraction).where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.course_id == page.course_id,
                    AiInteraction.purpose == TURN,
                    AiInteraction.client_request_id == request_id,
                )
            )
            if row is None:
                return {"status": "not_found"}
            data = _data(row)
            if (
                row.processing_status == "forgotten"
                or row.id in exclusions.record_ids
                or data.get("conversation_id") in exclusions.conversation_ids
            ):
                return {"status": "not_found"}
            response = data.get("response") if row.processing_status == "completed" else None
            status = (
                "processing" if row.processing_status == "answer_ready" else row.processing_status
            )
            limited = self._assessment_limited(session, actor, authority, page)
            if response is not None and self._historical_response_restricted(row, limited):
                response = None
                status = "assessment_restricted"
            if response is not None:
                verified_context = self._verify_turn_snapshot(session, actor, row)
                snapshot = data.get("retrieval_snapshot")
                if isinstance(snapshot, dict):
                    source_page = AgentPage.model_validate(snapshot["page"])
                    source_authority = require_agent_authority(
                        session, actor, self.settings, source_page
                    )
                    if (
                        snapshot.get("explanation") == "full" or data.get("personal_answer_used")
                    ) and self._assessment_limited(session, actor, source_authority, source_page):
                        raise CourseAgentError("global_qa_assessment_hints_only", 403)
                response = self._response_with_source_excerpts(
                    session, actor, row, verified_context=verified_context
                )
            return {
                "status": status,
                "conversation_id": data.get("conversation_id"),
                "turn": {
                    "id": row.id,
                    "question": data.get("question", ""),
                    "status": status,
                    "response": response,
                    "excluded_from_memory": (row.id in exclusions.source_turn_ids
                                                 or bool(_data(row).get("declined_memory"))),
                },
            }

    def conversation(
        self, actor: Principal, page: AgentPage, identifier: str, offset: int = 0
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            exclusions = self._context_guard(
                self._state(session, actor, authority), actor, consent=False
            )
            conversation = self._owned(session, actor, identifier, CONVERSATION, page.course_id)
            if identifier in exclusions.conversation_ids:
                raise CourseAgentError("global_qa_item_not_found", 404)
            turns = session.scalars(
                select(AiInteraction)
                .where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.course_id == page.course_id,
                    AiInteraction.purpose == TURN,
                    AiInteraction.structured_output["conversation_id"].as_string() == identifier,
                    AiInteraction.processing_status != "forgotten",
                )
                .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
                .offset(offset)
                .limit(101)
            ).all()
            limited = self._assessment_limited(session, actor, authority, page)

            def visible_turn(row: AiInteraction) -> dict[str, Any]:
                restricted = row.processing_status == "completed" and (
                    self._historical_response_restricted(row, limited)
                )
                return {
                    "id": row.id,
                    "question": _data(row).get("question", ""),
                    "status": "assessment_restricted" if restricted else (
                        "processing" if row.processing_status == "answer_ready"
                        else row.processing_status
                    ),
                    "response": self._response_with_source_excerpts(session, actor, row)
                    if row.processing_status == "completed" and not restricted else None,
                    "excluded_from_memory": (row.id in exclusions.source_turn_ids
                                                 or bool(_data(row).get("declined_memory"))),
                }

            return {
                "id": identifier,
                "title": _data(conversation).get("title"),
                "turns": [
                    visible_turn(row)
                    for row in reversed(turns[:100])
                    if row.id not in exclusions.record_ids
                ],
                "next_offset": offset + 100 if len(turns) > 100 else None,
            }

    def memories(self, actor: Principal, page: AgentPage, offset: int = 0) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            exclusions = self._context_guard(
                self._state(session, actor, authority), actor, consent=False
            )
            rows = session.scalars(
                select(AiInteraction)
                .where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.course_id == page.course_id,
                    AiInteraction.purpose == MEMORY,
                    AiInteraction.processing_status == "completed",
                )
                .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
                .offset(offset)
                .limit(51)
            ).all()
            return {
                "items": [
                    {
                        "id": r.id,
                        "kind": _data(r).get("kind"),
                        "text": _data(r).get("text"),
                        "manual": bool(_data(r).get("manual")),
                        **({"due": _data(r)["due"]} if _data(r).get("revisit_id") else {}),
                        "created_at": r.created_at.isoformat(),
                    }
                    for r in rows[:50]
                    if r.id not in exclusions.record_ids
                    and not set(_data(r).get("source_turn_ids", [])) & exclusions.source_turn_ids
                    and _data(r).get("conversation_id") not in exclusions.conversation_ids
                ],
                "next_offset": offset + 50 if len(rows) > 50 else None,
            }

    def change_memory(
        self, actor: Principal, page: AgentPage, identifier: str, text: str | None
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            self._context_guard(state, actor, consent=False)
            memory = self._owned(session, actor, identifier, MEMORY, page.course_id)
            data = _data(memory)
            if data.get("kind") in ("tutor_practice", "work_review") and text is not None:
                raise CourseAgentError("global_qa_item_not_found", 404)
            sources = tuple(data.get("source_turn_ids", []))
            with self._dispatch_mutation_scope(actor):
                self._journal().forget(actor.user_id, records=(memory.id,), sources=sources)
                memory.output_text = None
                memory.structured_output = {"forgotten": True}
                memory.processing_status = "forgotten"
                replacement = None
                if text is not None:
                    replacement = self._new_row(
                        actor,
                        authority,
                        MEMORY,
                        "gqa:memory:" + new_id(),
                        {
                            "kind": data["kind"],
                            "text": text.strip(),
                            "manual": True,
                            "source_turn_ids": [],
                            "conversation_id": data.get("conversation_id"),
                            "origin_turn_ids": data.get("origin_turn_ids", sources),
                        },
                        page.path_type,
                    )
                    session.add(replacement)
                current = _data(state)
                state.structured_output = {
                    **current,
                    "generation": int(current.get("generation", 0)) + 1,
                    "journal_checkpoint": self._journal().read(actor.user_id).head,
                }
                return {
                    "forgotten": identifier,
                    "replacement_id": replacement.id if replacement else None,
                }

    def forget_conversation(
        self, actor: Principal, page: AgentPage, identifier: str
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            self._context_guard(state, actor, consent=False)
            conversation = self._owned(session, actor, identifier, CONVERSATION, page.course_id)
            with self._dispatch_mutation_scope(actor):
                self._journal().forget(actor.user_id, conversations=(identifier,))
                rows = session.scalars(
                    select(AiInteraction).where(
                        AiInteraction.user_id == actor.user_id,
                        AiInteraction.course_id == page.course_id,
                        AiInteraction.purpose.in_((TURN, MEMORY, MEMORY_JOB)),
                        AiInteraction.structured_output["conversation_id"].as_string()
                        == identifier,
                    )
                ).all()
                for row in [conversation, *rows]:
                    if _data(row).get("has_image"):
                        row.request_fingerprint = None
                    row.output_text = None
                    row.structured_output = {"forgotten": True}
                    row.processing_status = "forgotten"
                current = _data(state)
                state.structured_output = {
                    **current,
                    "generation": int(current.get("generation", 0)) + 1,
                    "journal_checkpoint": self._journal().read(actor.user_id).head,
                }
        return {"forgotten": identifier}

    def summarize_memory(self, actor: Principal, page: AgentPage, turn_id: str) -> dict[str, Any]:
        with self._work_scope(actor, page, "memory"):
            return self._summarize_memory(actor, page, turn_id)

    @staticmethod
    def _memory_expired(data: dict[str, Any]) -> bool:
        deadline = data.get("memory_deadline")
        return isinstance(deadline, int) and utc_now().timestamp() >= deadline

    def _skip_pending_memory(self, actor: Principal, turn_id: str) -> None:
        # Never reconstitute forgotten content. Lock and change only a pending flag.
        try:
            with self.sessions.begin() as session:
                turn = session.scalar(select(AiInteraction).where(
                    AiInteraction.id == turn_id, AiInteraction.user_id == actor.user_id,
                    AiInteraction.purpose == TURN, AiInteraction.processing_status == "completed",
                ).with_for_update())
                if turn is not None:
                    self._finish_pending_memory(turn, "skipped")
        except Exception:
            logger.warning("Course memory status unavailable")

    @staticmethod
    def _finish_pending_memory(turn: AiInteraction, status: str) -> None:
        data = _data(turn)
        response = data.get("response")
        if isinstance(response, dict) and response.get("memory_status") == "pending":
            turn.structured_output = {**data, "response": {**response, "memory_status": status}}

    def _background_memory(self, actor: Principal, page: AgentPage, turn_id: str) -> None:
        try:
            with self._work_scope(actor, page, "memory"):
                self._summarize_memory(actor, page, turn_id, automatic=True)
        except Exception:
            self._skip_pending_memory(actor, turn_id)

    def _summarize_memory(
        self, actor: Principal, page: AgentPage, turn_id: str, *, automatic: bool = False
    ) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            state = self._state(session, actor, authority)
            exclusions = self._context_guard(state, actor)
            turn = self._owned(session, actor, turn_id, TURN, page.course_id)
            data = _data(turn)
            if (turn.content_version_id, turn.course_path_binding_id) != (
                authority.version.id, authority.binding_id
            ):
                raise CourseAgentError("content_generation_changed", 409)
            if (turn.processing_status not in {"completed", "answer_ready"}
                or data.get("personal_answer_used") or data.get("declined_memory")
                or _declines_memory(str(data.get("question", "")))):
                raise CourseAgentError("global_qa_memory_source_not_allowed", 409)
            if (
                turn_id in exclusions.source_turn_ids
                or data.get("conversation_id") in exclusions.conversation_ids
            ):
                raise CourseAgentError("global_qa_memory_source_not_allowed", 409)
            assessment_marker = self._assessment_marker(session, actor, authority, page)
            assessment_limited = self._assessment_limited(session, actor, authority, page)
            if automatic and (
                turn.processing_status != "completed"
                or self._memory_expired(data)
                or data.get("response", {}).get("memory_status") != "pending"
                or data.get("memory_generation") != int(_data(state).get("generation", 0))
                or data.get("memory_journal_head") != exclusions.head
                or data.get("assessment_marker") != assessment_marker
                or data.get("assessment_limited") or data.get("has_image")
            ):
                raise CourseAgentError("global_qa_memory_changed", 409)
            if assessment_limited:
                raise CourseAgentError("global_qa_assessment_hints_only", 403)
            if (
                turn.processing_status == "answer_ready"
                and data.get("assessment_marker") != assessment_marker
            ):
                raise CourseAgentError("global_qa_request_changed", 409)
            self._verify_turn_snapshot(session, actor, turn)
            existing = session.scalar(
                select(AiInteraction).where(
                    AiInteraction.user_id == actor.user_id,
                    AiInteraction.client_request_id == "gqa:memory-job:" + turn_id,
                )
            )
            if existing and existing.processing_status == "completed":
                return {"status": "updated"}
            if existing and automatic:
                raise CourseAgentError("global_qa_request_changed", 409)
            if (
                existing
                and existing.processing_status == "processing"
                and existing.processing_started_at
                and (utc_now() - _as_utc(existing.processing_started_at))
                < timedelta(seconds=self.settings.model_timeout_seconds + 30)
            ):
                raise CourseAgentError("global_qa_request_in_progress", 409)
            if existing and existing.attempt_count >= 3:
                raise CourseAgentError("global_qa_retry_limit", 409)
            prompt = build_memory_prompt(str(data.get("question", "")), data.get("topics", []))
            self._reserve(session, state, prompt, "global_course_memory")
            job = existing or self._new_row(
                actor,
                authority,
                MEMORY_JOB,
                "gqa:memory-job:" + turn_id,
                {"conversation_id": data.get("conversation_id"), "source_turn_ids": [turn_id]},
                page.path_type,
                status="processing",
            )
            session.add(job)
            job.prompt_version = MEMORY_PROMPT_VERSION
            job.attempt_count = (job.attempt_count or 0) + 1
            job.processing_started_at = utc_now()
            job.processing_status = "processing"
            session.flush()
            job_attempt = job.attempt_count
            job_id, generation, head = (
                job.id,
                int(_data(state).get("generation", 0)),
                exclusions.head,
            )
            version_id, binding_id = authority.version.id, authority.binding_id
        def acquire_memory_dispatch() -> AgentDispatchLease:
            dispatch: AgentDispatchLease | None = None
            try:
                with self.sessions.begin() as session:
                    authority = require_agent_authority(session, actor, self.settings, page)
                    state = self._state(session, actor, authority)
                    exclusions = self._context_guard(state, actor)
                    job = self._owned(session, actor, job_id, MEMORY_JOB, page.course_id)
                    if job.attempt_count != job_attempt or job.processing_status != "processing":
                        raise CourseAgentError("global_qa_request_changed", 409)
                    if (authority.version.id, authority.binding_id) != (version_id, binding_id):
                        raise CourseAgentError("content_generation_changed", 409)
                    if (
                        generation != int(_data(state).get("generation", 0))
                        or head != exclusions.head
                    ):
                        raise CourseAgentError("global_qa_memory_changed", 409)
                    source_turn = self._owned(session, actor, turn_id, TURN, page.course_id)
                    if source_turn.processing_status not in {"completed", "answer_ready"}:
                        raise CourseAgentError("global_qa_memory_source_not_allowed", 409)
                    if (
                        self._assessment_marker(session, actor, authority, page)
                        != assessment_marker
                        or (
                            self._assessment_limited(session, actor, authority, page)
                            and not assessment_limited
                        )
                    ):
                        raise CourseAgentError("global_qa_request_changed", 409)
                    self._verify_turn_snapshot(session, actor, source_turn)
                    dispatch = self._acquire_dispatch(actor)
                return dispatch
            except BaseException:
                if dispatch is not None:
                    dispatch.release()
                raise

        try:
            dispatch = _DeferredDispatch(acquire_memory_dispatch)
            try:
                output = self.gateway.generate(
                    ModelRequest(
                        "global_course_memory", MEMORY_PROMPT_VERSION, prompt,
                        on_dispatch=dispatch.release, before_dispatch=dispatch.begin,
                    )
                )
            finally:
                dispatch.release()
            if not dispatch.started:
                raise CourseAgentError("global_qa_temporarily_unavailable", 503)
            candidate = MemoryCandidate.model_validate_json(output.text)
            with self.sessions.begin() as session:
                authority = require_agent_authority(session, actor, self.settings, page)
                state = self._state(session, actor, authority)
                exclusions = self._context_guard(state, actor)
                job = self._owned(session, actor, job_id, MEMORY_JOB, page.course_id)
                if job.attempt_count != job_attempt or job.processing_status != "processing":
                    raise CourseAgentError("global_qa_request_changed", 409)
                if (authority.version.id, authority.binding_id) != (version_id, binding_id):
                    raise CourseAgentError("content_generation_changed", 409)
                if generation != int(_data(state).get("generation", 0)) or head != exclusions.head:
                    raise CourseAgentError("global_qa_memory_changed", 409)
                source_turn = self._owned(session, actor, turn_id, TURN, page.course_id)
                if source_turn.processing_status not in {"completed", "answer_ready"}:
                    raise CourseAgentError("global_qa_memory_source_not_allowed", 409)
                if (
                    self._assessment_marker(session, actor, authority, page) != assessment_marker
                    or (
                        self._assessment_limited(session, actor, authority, page)
                        and not assessment_limited
                    )
                ):
                    raise CourseAgentError("global_qa_request_changed", 409)
                self._verify_turn_snapshot(session, actor, source_turn)
                existing_rows = self._memory_rows(session, actor, page.course_id, exclusions)
                known = {(d.get("kind"), d.get("text")) for d in map(_data, existing_rows)}
                manual_kinds = {
                    _data(r).get("kind") for r in existing_rows if _data(r).get("manual")
                }
                for suggestion in candidate.memories:
                    text = suggestion.text.strip()
                    # Reject obvious answers, executable text and secrets in model suggestions.
                    if (
                        not text
                        or suggestion.kind in manual_kinds
                        or (suggestion.kind, text) in known
                    ):
                        continue
                    if re.search(
                        r"```|https?://|file://|/Users/|sk-[A-Za-z0-9]|标准答案|答案是|密码|令牌|API.?Key",
                        text,
                        re.I,
                    ):
                        continue
                    row = self._new_row(
                        actor,
                        authority,
                        MEMORY,
                        "gqa:memory:" + new_id(),
                        {
                            "kind": suggestion.kind,
                            "text": text,
                            "manual": False,
                            "source_turn_ids": [turn_id],
                            "conversation_id": data.get("conversation_id"),
                        },
                        page.path_type,
                    )
                    session.add(row)
                job.processing_status = "completed"
                job.model_name, job.provider = output.model_name, output.provider
                job.structured_output = {**_data(job), "usage": output.usage}
                self._finish_pending_memory(source_turn, "updated")
        except Exception:
            with self.sessions.begin() as session:
                failed_job = session.get(AiInteraction, job_id)
                if (
                    failed_job
                    and failed_job.user_id == actor.user_id
                    and failed_job.processing_status == "processing"
                    and failed_job.attempt_count == job_attempt
                ):
                    failed_job.processing_status = "failed"
                    failed_job.error_code = "memory_summary_failed"
            raise
        return {"status": "updated"}

    def answer_history(self, actor: Principal, page: AgentPage) -> dict[str, Any]:
        with self.sessions.begin() as session:
            authority = require_agent_authority(session, actor, self.settings, page)
            self._context_guard(self._state(session, actor, authority), actor)
            rows = session.execute(
                select(
                    QuestionAttempt.id,
                    QuestionAttempt.question_source_id,
                    QuestionAttempt.attempted_at,
                )
                .join(LearningSession, LearningSession.id == QuestionAttempt.session_id)
                .where(
                    QuestionAttempt.user_id == actor.user_id,
                    LearningSession.user_id == actor.user_id,
                    LearningSession.course_id == page.course_id,
                )
                .order_by(QuestionAttempt.attempted_at.desc())
                .limit(30)
            ).all()
            return {
                "items": [
                    {"id": r[0], "question": r[1], "attempted_at": r[2].isoformat()} for r in rows
                ]
            }
