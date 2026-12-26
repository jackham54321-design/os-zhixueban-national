from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from os_agent_system.core.config import Settings
from os_agent_system.core.security import Principal
from os_agent_system.modules.content.access import (
    acquire_learning_path_authority_lock,
    content_version_for_learning_path,
    require_exam_408_generation_binding,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    Enrollment,
    Role,
    UserRole,
)
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.learning.course_current_authority import (
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.exam_408 import resolve_exam_408_stage_source_ids
from os_agent_system.modules.learning.school_final_bank import (
    BANK_SHA256,
    SchoolFinalBank,
    load_legacy_source_corrections,
    load_school_final_bank,
)
from os_agent_system.modules.pilot.learning_access import (
    WithdrawalCheckUnavailable,
    account_has_withdrawn,
)
from os_agent_system.modules.pilot.models import DataDeletionRequest, PilotConsentEvent
from os_agent_system.modules.qa.course_agent_contract import AgentPage
from os_agent_system.modules.qa.record_course_retrieval import list_approved_stage_source_ids


class CourseAgentError(RuntimeError):
    def __init__(self, code: str, status: int = 503) -> None:
        self.code, self.status = code, status
        super().__init__(code)


@dataclass(frozen=True)
class AgentAuthority:
    course: Course
    version: ContentVersion
    binding_id: str
    stage_ids: tuple[str, ...]
    teacher: bool
    bank: SchoolFinalBank | None = None


def require_actor(
    session: Session,
    principal: Principal,
    settings: Settings,
    course_id: str,
) -> tuple[Course, bool]:
    if not settings.global_qa_may_dispatch(principal.user_id):
        raise CourseAgentError("global_qa_not_enabled", 404)
    if not IdentityDatabaseApi(session).lock_and_validate_token_subject(
        access_token_id=principal.access_token_id,
        user_id=principal.user_id,
    ):
        raise CourseAgentError("invalid_access_token", 401)
    if session.scalar(
        select(DataDeletionRequest.id)
        .where(
            DataDeletionRequest.user_id == principal.user_id,
            DataDeletionRequest.status.in_(("pending", "in_progress")),
        )
        .limit(1)
    ):
        raise CourseAgentError("pilot_consent_withdrawn", 403)
    course = session.get(Course, course_id)
    if course is None or course.status != "active":
        raise CourseAgentError("course_not_found", 404)
    roles = set(
        session.scalars(
            select(Role.code)
            .join(UserRole, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == principal.user_id,
                Role.code.in_(("student", "teacher")),
                or_(
                    and_(UserRole.scope_type == "system", UserRole.scope_id.is_(None)),
                    and_(UserRole.scope_type == "course", UserRole.scope_id == course_id),
                ),
            )
        )
    )
    teacher = "teacher" in roles and principal.user_id in settings.global_qa_allowed_user_ids
    if not teacher and "student" not in roles:
        raise CourseAgentError("role_scope_required", 403)
    if not teacher:
        if not session.scalar(
            select(Enrollment.id)
            .where(
                Enrollment.user_id == principal.user_id,
                Enrollment.course_id == course_id,
                Enrollment.status == "active",
            )
            .limit(1)
        ):
            raise CourseAgentError("active_enrollment_required", 403)
        if settings.learning_notice_only:
            # Use the same admission rule as the normal learning pages. This
            # does not create consent or bypass the assistant's own notice/state.
            try:
                withdrawn = account_has_withdrawn(session, settings, principal.user_id)
            except WithdrawalCheckUnavailable as error:
                raise CourseAgentError("withdrawal_check_unavailable", 503) from error
            if withdrawn:
                raise CourseAgentError("pilot_consent_withdrawn", 403)
            return course, teacher
        consent = session.scalar(
            select(PilotConsentEvent)
            .where(
                PilotConsentEvent.user_id == principal.user_id,
                PilotConsentEvent.consent_version == settings.pilot_consent_version,
                PilotConsentEvent.policy_sha256 == settings.pilot_consent_policy_sha256,
            )
            .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc())
            .limit(1)
        )
        if consent is None or consent.decision != "granted":
            raise CourseAgentError("pilot_consent_required", 403)
    # Teacher personal AI uses the new, explicit agent notice, not a fabricated student role.
    return course, teacher


def require_agent_authority(
    session: Session,
    principal: Principal,
    settings: Settings,
    page: AgentPage,
) -> AgentAuthority:
    course, teacher = require_actor(session, principal, settings, page.course_id)
    path = "beginner" if page.path_type == "final_review" else page.path_type
    acquire_learning_path_authority_lock(session, course_id=course.id, path_type=path)
    bank = None
    if page.path_type == "final_review":
        preview = settings.school_final_local_bank_enabled and settings.environment in {
            "test",
            "development",
        }
        if not preview and not settings.school_final_bank_enabled:
            raise CourseAgentError("school_final_local_bank_disabled", 404)
        bank = load_school_final_bank()
        load_legacy_source_corrections(bank)
        if settings.school_final_bank_enabled:
            if (
                settings.school_final_bank_sha256 != BANK_SHA256
                or not settings.school_final_course_id
            ):
                raise CourseAgentError("school_final_release_binding_invalid")
            bank = bank.model_copy(update={"course_id": settings.school_final_course_id})
        if course.id != bank.course_id:
            raise CourseAgentError("school_final_course_not_found", 404)
    version = content_version_for_learning_path(
        session, principal.user_id, course_id=course.id, path_type=path
    )
    if version is None or version.status != "published" or version.validation_status != "ready":
        raise CourseAgentError("course_content_not_published", 409)
    if page.content_version_id and page.content_version_id != version.id:
        raise CourseAgentError("content_version_changed", 409)
    if path == "exam_408":
        binding = require_exam_408_generation_binding(
            session,
            course_id=course.id,
            content_version_id=version.id,
            binding_id=page.course_path_binding_id,
        )
        configured = resolve_exam_408_stage_source_ids(
            session, version.id, settings.exam_408_stage_source_ids
        )
    else:
        authority = resolve_course_current_authority(
            session, user_id=principal.user_id, course_id=course.id, path_type="beginner"
        )
        if authority is None or authority.access_mode != "public":
            raise CourseAgentError("course_content_not_published", 409)
        binding = authority.binding_id
        if page.course_path_binding_id and binding != page.course_path_binding_id:
            raise CourseAgentError("content_generation_changed", 409)
        configured = tuple(settings.beginner_stage_source_ids)
    approved = list_approved_stage_source_ids(session, content_version_id=version.id)
    stages = tuple(stage for stage in configured if stage in approved)
    if not stages:
        raise CourseAgentError("course_scope_unavailable", 409)
    return AgentAuthority(course, version, binding, stages, teacher, bank)
