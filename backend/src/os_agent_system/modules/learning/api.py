from __future__ import annotations

import hashlib
import json
import re
import secrets
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple
from typing import cast as type_cast
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from os_agent_system.core.config import Settings
from os_agent_system.core.dependencies import DbSession, get_db_session
from os_agent_system.core.rate_limit import enforce_short_lived_learning_rate_limit
from os_agent_system.core.security import (
    CurrentPrincipal,
    Principal,
    ShortLivedCurrentPrincipal,
    require_any_role,
    require_production_security_ready,
    require_role_scope,
    require_short_lived_bearer_authentication,
)
from os_agent_system.core.teacher_progress import read_class_learning_notice
from os_agent_system.modules.ai.gateway import ModelResponse
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.audit.service import record_audit_event
from os_agent_system.modules.content.access import (
    ContentVersionAccessError,
    acquire_learning_path_authority_lock,
    content_access_mode,
    content_version_for_learning_path,
    current_content_version_for_user,
    learning_path_access_mode,
    require_content_version_for_user,
    require_current_content_version_for_user,
    require_exam_408_generation_binding,
)
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    KnowledgeRelation,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    RemediationRoute,
    Role,
    Rubric,
    StageBlueprint,
    TeachingContentBlock,
    User,
    UserRole,
)
from os_agent_system.modules.content.release_policy import is_original_408_content_version
from os_agent_system.modules.content.review_qa import configure_review_qa_delta_guard
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.learning.checkpoints import (
    CheckpointAttemptCreate,
    CheckpointAttemptRead,
    CheckpointContext,
    CheckpointProgressRead,
    read_checkpoint_progress,
    submit_checkpoint,
)
from os_agent_system.modules.learning.cohort_stats import load_course_cohort_stats
from os_agent_system.modules.learning.content_feedback import (
    ContentFeedbackCreate,
    ContentFeedbackList,
    ContentFeedbackRead,
    ContentFeedbackResolve,
    append_feedback_event,
    feedback_list,
    feedback_location_signature,
    feedback_view,
)
from os_agent_system.modules.learning.course_current_authority import (
    CourseCurrentGenerationChanged,
    course_current_is_under_review,
    require_session_generation_authority,
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.domain import (
    STAGE_EVALUATION_VERSION,
    InsufficientKnowledgeCoverage,
    InsufficientQuestionPool,
    QuestionCandidate,
    ScoredEvidence,
    adaptive_retest_question_count,
    assemble_blueprint_questions,
    blueprint_type_targets,
    evaluate_stage,
    question_candidate_capacity,
    remaining_retest_opportunities,
)
from os_agent_system.modules.learning.exam_408 import (
    Exam408ScopeIncomplete,
    Exam408Unavailable,
    load_exam_408,
    question_fits_learning_path,
    resolve_exam_408_stage_source_ids,
)
from os_agent_system.modules.learning.final_review import (
    FinalReviewScopeError,
    FinalReviewV3GovernanceError,
    final_review_v3_enabled,
    final_review_v3_question_source_ids,
    load_final_review,
    load_final_review_v3_evidence,
    validate_final_review_v3_completed_event,
    validate_final_review_v3_open_evidence,
)
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FINAL_REVIEW_PASS_LINE,
    FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
    FINAL_REVIEW_V3_ALGORITHM_VERSION,
    FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_V3_CHAPTER_BLUEPRINT_SOURCE_ID,
    FinalReviewComposition,
    FinalReviewCompositionError,
    FinalReviewPoolError,
    _v3_content_version_identity,
    assemble_balanced_final_review_questions,
    assemble_chapter_practice_questions,
    assemble_final_review_v3,
    assemble_final_review_v3_chapter_practice_questions,
    final_review_v3_chapter_band_capacities,
)
from os_agent_system.modules.learning.final_review_evidence import FinalReviewEvidenceError
from os_agent_system.modules.learning.grading import (
    RUBRIC_GRADING_PROMPT_VERSION,
    RubricGrade,
    grade_rubric_assisted_answer,
    rubric_grading_input_hash,
)
from os_agent_system.modules.learning.grading_reviews import (
    QuestionGradingReviewError,
    apply_authoritative_question_score,
    count_pending_question_grading_reviews_by_course,
    load_pending_question_grading_reviews,
    load_question_grading_review_course,
    resolve_question_grading_review,
)
from os_agent_system.modules.learning.grading_reviews import (
    lock_learning_evidence_scope as _lock_learning_evidence_scope,
)
from os_agent_system.modules.learning.history import load_learning_history
from os_agent_system.modules.learning.inheritance_rechecks import (
    MasteryInheritanceRecheckAssignmentError,
    StudentRecheckAssignment,
    complete_rechecks_for_authoritative_attempt,
    count_ready_student_rechecks_by_course,
    create_mastery_inheritance_recheck_assignment_run,
    load_student_recheck_assignments,
    load_teacher_student_recheck_plans,
)
from os_agent_system.modules.learning.inheritance_reviews import (
    acknowledge_mastery_inheritance_review,
    append_mastery_inheritance_review_disposition,
    count_pending_mastery_inheritance_reviews_by_course,
    count_ready_content_revision_handoffs_by_course,
    load_current_mastery_inheritance_review_disposition,
    load_mastery_inheritance_content_revision_handoffs,
    load_mastery_inheritance_disposition_history,
    load_pending_mastery_inheritance_reviews,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    MasteryState,
    QuestionAttempt,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.learning.navigation import (
    NavigationLookupError,
    load_knowledge_point_navigation,
    load_stage_roadmap,
    validate_position_target,
)
from os_agent_system.modules.learning.next_action import (
    LessonNextPreload,
    lesson_next_action,
    load_lesson_next_preload,
    preferred_next_action,
)
from os_agent_system.modules.learning.practice_metrics import (
    PracticeMetricsRead,
    lesson_practice_metrics,
)
from os_agent_system.modules.learning.record import load_learning_record
from os_agent_system.modules.learning.review_schedules import (
    MAX_DUE_REVIEW_ITEMS,
    load_due_review_schedules,
    load_due_review_schedules_for_courses,
)
from os_agent_system.modules.learning.roadmap import (
    RoadmapBuildError,
    RoadmapPointInput,
    RoadmapRelationInput,
    build_stage_roadmap,
)
from os_agent_system.modules.learning.schemas import (
    AttemptCreate,
    AttemptRead,
    Exam408Read,
    FinalReviewChapterPracticeRead,
    FinalReviewLegacyRead,
    FinalReviewV3Read,
    KnowledgePointNavigationRead,
    LearningChapterOverviewRead,
    LearningContinueTargetRead,
    LearningHistoryRead,
    LearningOverviewRead,
    LearningPositionRead,
    LearningPositionUpdate,
    LearningRecordRead,
    LearningReviewScheduleListRead,
    LearningStageOverviewRead,
    MasteryInheritanceContentRevisionHandoffRead,
    MasteryInheritanceRecheckAssignmentCreate,
    MasteryInheritanceRecheckAssignmentRunRead,
    MasteryInheritanceRecheckAssignmentSummaryRead,
    MasteryInheritanceReviewAcknowledgement,
    MasteryInheritanceReviewDecision,
    MasteryInheritanceReviewDispositionCreate,
    MasteryInheritanceReviewDispositionHistoryRead,
    MasteryInheritanceReviewDispositionRead,
    MasteryInheritanceReviewRead,
    MasteryRead,
    QuestionGradingReviewPageRead,
    QuestionGradingReviewRead,
    QuestionGradingReviewResolve,
    RemediationComplete,
    RemediationCompletionRead,
    RemediationPlanRead,
    RemediationRouteRead,
    SessionCreate,
    SessionRead,
    StageAssemblyRequest,
    StageAssemblyResponse,
    StageAssetRead,
    StageAttemptDetailRead,
    StageEvaluationRequest,
    StageEvaluationResponse,
    StageQuestionRead,
    StageRoadmapRead,
    StudentRecheckAssignmentRead,
    TeacherCohortStatsRead,
    TeacherCourseRead,
    TeacherInboxItemRead,
    TeacherStudentRecheckPlanRead,
    WeaknessEvidenceRead,
    WrongBookItemRead,
    WrongBookListRead,
)
from os_agent_system.modules.learning.school_final_bank import (
    ALGORITHM_VERSION as SCHOOL_FINAL_ALGORITHM,
)
from os_agent_system.modules.learning.school_final_bank import (
    BANK_SHA256 as SCHOOL_FINAL_SHA256,
)
from os_agent_system.modules.learning.school_final_bank import (
    SchoolFinalBank,
    SchoolFinalBankError,
    load_legacy_source_corrections,
    load_school_final_bank,
    select_school_final_questions,
)
from os_agent_system.modules.learning.school_final_local import (
    SchoolFinalLocalCatalog,
    SchoolFinalLocalRequest,
    SchoolFinalLocalSelection,
    local_bank_catalog,
)
from os_agent_system.modules.learning.school_final_progress import (
    PracticeProgress,
    PracticeSave,
    PracticeScope,
    TopicProgress,
    TopicProgressSave,
    TopicProgressScope,
    read_progress,
    read_topic_progress,
    save_progress,
    save_topic_progress,
)
from os_agent_system.modules.learning.school_final_sources import school_final_pool_quarantined
from os_agent_system.modules.learning.session_path import (
    DEFAULT_PATH_TYPE,
    resolve_session_path_type,
)
from os_agent_system.modules.learning.teacher_final_progress import (
    TeacherFinalProgressRead,
    allowed_teacher_progress_cohorts,
    load_teacher_final_progress,
)
from os_agent_system.modules.pilot.learning_access import (
    WithdrawalCheckUnavailable,
    account_has_withdrawn,
)
from os_agent_system.modules.pilot.models import DataDeletionRequest, PilotConsentEvent
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError
from os_agent_system.modules.qa.agent_request_lock import (
    AgentRequestLocks,
    AgentWorkAbsent,
    AgentWorkUnavailable,
    hold_dispatch_until_transaction_end,
)

router = APIRouter(
    tags=["learning"],
    dependencies=[
        Depends(require_short_lived_bearer_authentication),
        Depends(require_production_security_ready),
        Depends(enforce_short_lived_learning_rate_limit),
    ],
)

AVAILABLE_LEARNING_PATHS: tuple[str, ...] = ("beginner", "final_review")
AssemblyDbSession = Annotated[Session, Depends(get_db_session, scope="function")]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _require_reference(
    db: Session,
    model: type[Course] | type[ContentVersion],
    key: str,
) -> None:
    if db.get(model, key) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{model.__tablename__} record does not exist: {key}",
        )


def _require_user_reference(db: Session, user_id: str) -> None:
    if db.scalar(select(User.id).where(User.id == user_id)) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"users record does not exist: {user_id}",
        )


def _require_active_course(db: Session, course_id: str) -> Course:
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"courses record does not exist: {course_id}",
        )
    if course.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "course_not_active"},
        )
    return course


def _require_content_version_access(
    db: Session,
    *,
    user_id: str,
    content_version_id: str,
) -> ContentVersion:
    try:
        return require_content_version_for_user(
            db,
            user_id,
            content_version_id,
        )
    except ContentVersionAccessError as error:
        if error.code == "content_version_not_found":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "content_versions record does not exist: "
                    f"{content_version_id}"
                ),
            ) from error
        version = db.get(ContentVersion, content_version_id)
        detail: dict[str, str | bool] = {
            "code": "content_version_not_published",
        }
        if version is not None:
            detail.update(
                status=version.status,
                validation_status=version.validation_status,
                teacher_approved=version.teacher_approved,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        ) from error


def _require_owned_session_content_access(
    db: Session,
    *,
    principal: Principal,
    learning_session: LearningSession,
) -> ContentVersion:
    """Permit exact draft review access while retaining published history reads."""

    path_type = resolve_session_path_type(db, learning_session)
    if path_type != "exam_408":
        authority = resolve_course_current_authority(
            db,
            user_id=principal.user_id,
            course_id=learning_session.course_id,
            path_type=type_cast(Literal["beginner", "final_review"], path_type),
        )
        if (
            authority is not None
            and authority.content_version_id == learning_session.content_version_id
            and authority.binding_id == learning_session.course_path_binding_id
        ):
            content_version = db.get(ContentVersion, authority.content_version_id)
            if content_version is not None:
                return content_version
    try:
        return _require_content_version_access(
            db,
            user_id=principal.user_id,
            content_version_id=learning_session.content_version_id,
        )
    except HTTPException:
        binding = (
            db.get(
                CoursePathContentBinding,
                learning_session.course_path_binding_id,
            )
            if learning_session.course_path_binding_id is not None
            else None
        )
        if binding is not None and binding.path_type == "course_current":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_generation_changed"},
            ) from None
        raise


def _require_current_content_version(
    db: Session,
    *,
    user_id: str,
    course_id: str | None = None,
) -> ContentVersion:
    version = current_content_version_for_user(
        db,
        user_id,
        course_id=course_id,
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_version_not_published"},
        )
    return version


def _require_current_content_version_access(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
) -> ContentVersion:
    try:
        return require_current_content_version_for_user(
            db,
            user_id,
            course_id,
            content_version_id,
        )
    except ContentVersionAccessError as error:
        if error.code == "content_version_not_current":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_version_not_current"},
            ) from error
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_version_not_published"},
        ) from error


def _require_active_enrollment(
    db: Session,
    user_id: str,
    course_id: str,
) -> None:
    query = select(Enrollment).where(
        Enrollment.user_id == user_id,
        Enrollment.course_id == course_id,
        Enrollment.status == "active",
    )
    enrollment = db.scalar(query)
    if enrollment is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "active_enrollment_required"},
        )


def _require_current_pilot_consent(
    db: Session,
    user_id: str,
    consent_version: str,
    policy_sha256: str,
) -> None:
    if len(policy_sha256) != 64:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "pilot_consent_not_configured"},
        )
    latest = db.scalar(
        select(PilotConsentEvent)
        .where(
            PilotConsentEvent.user_id == user_id,
            PilotConsentEvent.consent_version == consent_version,
            PilotConsentEvent.policy_sha256 == policy_sha256,
        )
        .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc())
        .limit(1)
    )
    if (
        latest is None
        or latest.decision != "granted"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "pilot_consent_required"},
        )


def _lock_and_revalidate_learning_authority(
    db: Session,
    *,
    principal: Principal,
    settings: Settings,
) -> None:
    if not IdentityDatabaseApi(db).lock_and_validate_token_subject(
        access_token_id=principal.access_token_id,
        user_id=principal.user_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_access_token"},
        )
    open_deletion = db.scalar(
        select(DataDeletionRequest.id)
        .where(
            DataDeletionRequest.user_id == principal.user_id,
            DataDeletionRequest.status.in_(("pending", "in_progress")),
        )
        .limit(1)
    )
    if open_deletion is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "pilot_consent_withdrawn"},
        )
    if settings.learning_notice_only:
        try:
            withdrawn = account_has_withdrawn(db, settings, principal.user_id)
        except WithdrawalCheckUnavailable as error:
            raise HTTPException(503, detail={"code": "withdrawal_check_unavailable"}) from error
        if withdrawn:
            raise HTTPException(403, detail={"code": "pilot_consent_withdrawn"})
    else:
        _require_current_pilot_consent(
            db, principal.user_id,
            settings.pilot_consent_version, settings.pilot_consent_policy_sha256,
        )


def _require_navigation_authority(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    course_id: str,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
) -> ContentVersion:
    require_any_role(principal, "student")
    require_role_scope(principal, "student", "course", course_id)
    _require_active_course(db, course_id)
    _require_active_enrollment(db, principal.user_id, course_id)
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    _require_legacy_final_writes_allowed(request, course_id=course_id, path_type=path_type)
    content_version = content_version_for_learning_path(
        db,
        principal.user_id,
        course_id=course_id,
        path_type=path_type,
    )
    if content_version is None:
        if path_type == "final_review":
            # Explain quarantine only after the caller's ordinary reading
            # authority has been established; do not reveal an inaccessible draft.
            readable_version = content_version_for_learning_path(
                db, principal.user_id, course_id=course_id, path_type="beginner"
            )
            if readable_version is not None and school_final_pool_quarantined(
                db, readable_version.id
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "school_final_legacy_pool_isolated"},
                )
        if path_type != "exam_408" and course_current_is_under_review(
            db,
            course_id=course_id,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_under_review"},
            )
        code = (
            "exam_408_content_binding_unavailable"
            if path_type == "exam_408"
            else "content_version_not_published"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": code},
        )
    return content_version


def _require_navigation_binding_id(
    db: Session,
    *,
    principal: Principal,
    course_id: str,
    path_type: Literal["beginner", "final_review", "exam_408"],
    content_version_id: str,
) -> str:
    if path_type != "exam_408":
        authority = resolve_course_current_authority(
            db,
            user_id=principal.user_id,
            course_id=course_id,
            path_type=path_type,
        )
        if authority is not None and authority.content_version_id == content_version_id:
            return authority.binding_id
    else:
        binding_id = db.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.path_type == "exam_408",
                CoursePathContentBinding.content_version_id == content_version_id,
                CoursePathContentBinding.status.in_(("active", "draft")),
            ).limit(1)
        )
        if binding_id is not None:
            return binding_id
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "content_generation_changed"},
    )


def _require_learning_writes_allowed(
    content_version: ContentVersion,
    *,
    path_type: str,
) -> None:
    if learning_path_access_mode(content_version, path_type) == "teacher_review_online":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "teacher_review_read_only"},
        )


def _require_course_current_write_authority(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    course_id: str,
    path_type: Literal["beginner", "final_review"],
    review_qa_event_type: str | None = None,
) -> CoursePathContentBinding:
    _require_legacy_final_writes_allowed(request, course_id=course_id, path_type=path_type)
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type=path_type,
        shared=True,
    )
    authority = resolve_course_current_authority(
        db,
        user_id=principal.user_id,
        course_id=course_id,
        path_type=path_type,
    )
    if authority is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    if not authority.writable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "teacher_review_read_only"},
        )
    binding = db.get(CoursePathContentBinding, authority.binding_id)
    if binding is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    if authority.access_mode == "review_qa":
        configure_review_qa_delta_guard(
            db,
            user_id=principal.user_id,
            course_id=course_id,
            course_path_binding_id=authority.binding_id,
            content_version_id=authority.content_version_id,
            event_type=review_qa_event_type,
        )
    return binding


def _lock_teacher_course_current_write_scope(
    db: Session,
    *,
    principal: Principal,
    course_id: str,
) -> None:
    if not IdentityDatabaseApi(db).lock_and_validate_token_subject(
        access_token_id=principal.access_token_id,
        user_id=principal.user_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_access_token"},
        )
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="course_current",
    )


def _require_teacher_course_current_binding(
    db: Session,
    *,
    principal: Principal,
    course_id: str,
) -> CoursePathContentBinding:
    _lock_teacher_course_current_write_scope(
        db,
        principal=principal,
        course_id=course_id,
    )
    authority = resolve_course_current_authority(
        db,
        user_id=principal.user_id,
        course_id=course_id,
        path_type="beginner",
    )
    if authority is None or not authority.writable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    binding = db.get(CoursePathContentBinding, authority.binding_id)
    if binding is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    return binding


def _require_legacy_final_writes_allowed(
    request: Request, *, course_id: str, path_type: str,
) -> None:
    if (path_type == "final_review"
            and request.app.state.settings.school_final_course_id == course_id):
        raise HTTPException(409, detail={"code": "school_final_legacy_pool_isolated"})


def _require_non_exam_session_generation_authority(
    db: Session,
    *,
    learning_session: LearningSession,
    principal: Principal,
    request: Request,
    review_qa_event_type: str | None = None,
) -> None:
    path_type = resolve_session_path_type(db, learning_session)
    if path_type == "exam_408":
        return
    _require_legacy_final_writes_allowed(
        request, course_id=learning_session.course_id, path_type=path_type,
    )
    try:
        authority = require_session_generation_authority(
            db,
            learning_session=learning_session,
            principal=principal,
            path_type=type_cast(Literal["beginner", "final_review"], path_type),
        )
    except CourseCurrentGenerationChanged as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        ) from error
    if authority.access_mode == "review_qa":
        configure_review_qa_delta_guard(
            db,
            user_id=learning_session.user_id,
            course_id=learning_session.course_id,
            course_path_binding_id=authority.binding_id,
            content_version_id=authority.content_version_id,
            event_type=review_qa_event_type,
        )


def _learning_session_generation_identity(
    learning_session: LearningSession,
) -> tuple[str, str, str, str, str | None, str | None, str | None]:
    return (
        learning_session.id,
        learning_session.user_id,
        learning_session.course_id,
        learning_session.content_version_id,
        learning_session.course_path_binding_id,
        learning_session.learning_path_id,
        learning_session.stage_source_id,
    )


def _reload_locked_learning_session(
    db: Session,
    *,
    session_id: str,
) -> LearningSession | None:
    return db.scalar(
        select(LearningSession)
        .where(LearningSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lock_owned_learning_session_for_write(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    session_id: str,
    missing_status_code: int,
    missing_detail: str | dict[str, str],
    review_qa_event_type: str | None = None,
) -> LearningSession:
    """Lock a write session only after its non-exam generation authority."""

    initial_session = db.get(LearningSession, session_id)
    if initial_session is None:
        raise HTTPException(
            status_code=missing_status_code,
            detail=missing_detail,
        )
    if initial_session.user_id != principal.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "session_access_denied"},
        )
    require_role_scope(
        principal,
        "student",
        "course",
        initial_session.course_id,
    )
    _require_active_course(db, initial_session.course_id)
    _require_active_enrollment(
        db,
        principal.user_id,
        initial_session.course_id,
    )
    initial_identity = _learning_session_generation_identity(initial_session)
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    current_student_assignment = db.scalar(
        select(UserRole.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == principal.user_id,
            Role.code == "student",
            or_(
                and_(UserRole.scope_type == "system", UserRole.scope_id.is_(None)),
                and_(
                    UserRole.scope_type == "course",
                    UserRole.scope_id == initial_session.course_id,
                ),
            ),
        )
        .limit(1)
    )
    if current_student_assignment is None:
        raise HTTPException(403, detail={"code": "role_scope_required", "role": "student"})
    path_type = resolve_session_path_type(db, initial_session)
    if path_type == "exam_408":
        expected_generation_error = "exam_408_session_generation_changed"
    else:
        _require_non_exam_session_generation_authority(
            db,
            learning_session=initial_session,
            principal=principal,
            request=request,
            review_qa_event_type=review_qa_event_type,
        )
        expected_generation_error = "content_generation_changed"
    learning_session = _reload_locked_learning_session(
        db,
        session_id=session_id,
    )
    if (
        learning_session is None
        or _learning_session_generation_identity(learning_session)
        != initial_identity
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": expected_generation_error},
        )
    if path_type == "exam_408":
        _require_content_version_access(
            db,
            user_id=principal.user_id,
            content_version_id=learning_session.content_version_id,
        )
    if learning_session.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "learning_session_not_active"},
        )
    if path_type == "exam_408":
        _require_exam_408_session_path_available(
            db,
            learning_session=learning_session,
        )
    _lock_learning_evidence_scope(
        db,
        user_id=principal.user_id,
        course_id=learning_session.course_id,
    )
    return learning_session


def _list_student_active_courses(
    db: Session,
    principal: Principal,
) -> list[Course]:
    has_system_scope = any(
        assignment.code == "student"
        and assignment.scope_type == "system"
        and assignment.scope_id is None
        for assignment in principal.role_assignments
    )
    course_scope_ids = {
        assignment.scope_id
        for assignment in principal.role_assignments
        if assignment.code == "student"
        and assignment.scope_type == "course"
        and assignment.scope_id is not None
    }
    if not has_system_scope and not course_scope_ids:
        return []
    course_query = (
        select(Course)
        .join(Enrollment, Enrollment.course_id == Course.id)
        .where(
            Enrollment.user_id == principal.user_id,
            Enrollment.status == "active",
            Course.status == "active",
        )
        .order_by(Course.code, Course.id)
    )
    if not has_system_scope:
        course_query = course_query.where(Course.id.in_(course_scope_ids))
    return list(db.scalars(course_query))


def _beginner_stage_scope(request: Request) -> tuple[str, ...]:
    return tuple(request.app.state.settings.beginner_stage_source_ids)


def _final_review_stage_scope(request: Request) -> tuple[str, ...]:
    return tuple(request.app.state.settings.final_review_stage_source_ids)


def _final_review_anchor_scope(request: Request) -> tuple[str, ...]:
    return tuple(
        request.app.state.settings.final_review_anchor_stage_source_ids
    )


def _exam_408_stage_scope(
    request: Request,
    db: Session,
    content_version_id: str,
) -> tuple[str, ...]:
    try:
        return resolve_exam_408_stage_source_ids(
            db,
            content_version_id,
            request.app.state.settings.exam_408_stage_source_ids,
        )
    except Exam408ScopeIncomplete as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "exam_408_scope_incomplete",
                "required_stages": error.required_stages,
                "available_stages": error.available_stages,
            },
        ) from error


def _stage_scope_for_path(
    request: Request,
    path_type: str,
    db: Session | None = None,
    content_version_id: str | None = None,
) -> tuple[str, ...]:
    if path_type == "final_review":
        return _final_review_stage_scope(request)
    if path_type == "exam_408":
        if db is None or content_version_id is None:
            return tuple(request.app.state.settings.exam_408_stage_source_ids)
        return _exam_408_stage_scope(request, db, content_version_id)
    return _beginner_stage_scope(request)


def _final_review_chapter_orders(
    db: Session,
    request: Request,
    *,
    content_version_id: str,
) -> tuple[int, ...]:
    anchor_source_ids = _final_review_anchor_scope(request)
    anchor_stages = list(
        db.scalars(
            select(LearningStage)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == content_version_id,
                LearningStage.parameter_status == "approved",
                LearningStage.source_id.in_(anchor_source_ids),
                StageBlueprint.content_version_id == content_version_id,
                StageBlueprint.parameter_status == "approved",
            )
        )
    )
    chapter_orders = {
        stage.chapter_order
        for stage in anchor_stages
        if stage.chapter_order is not None
    }
    if (
        len(anchor_stages) != len(anchor_source_ids)
        or len(chapter_orders) != len(anchor_source_ids)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "final_review_diagnosis_scope_incomplete",
                "required_chapters": len(anchor_source_ids),
                "available_chapters": len(chapter_orders),
            },
        )
    return tuple(sorted(chapter_orders))


def _final_review_chapter_order_from_stage_source_id(stage_source_id: str) -> int:
    if not stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "final_review_chapter_invalid"},
        )
    raw_chapter_order = stage_source_id.removeprefix(
        FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
    )
    if (
        not raw_chapter_order.isascii()
        or not raw_chapter_order.isdecimal()
        or raw_chapter_order != str(int(raw_chapter_order))
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "final_review_chapter_invalid"},
        )
    chapter_order = int(raw_chapter_order)
    if chapter_order <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "final_review_chapter_invalid"},
        )
    return chapter_order


def _continue_target_for_path(
    learning_path: LearningPath | None,
) -> LearningContinueTargetRead | None:
    if learning_path is None:
        return None
    saved_url = learning_path.last_position.get("url")
    if isinstance(saved_url, str) and saved_url.startswith("/learn"):
        url = saved_url
    elif learning_path.current_knowledge_point_source_id is not None:
        url = f"/learn/points/{learning_path.current_knowledge_point_source_id}"
    elif learning_path.current_stage_source_id is not None:
        url = f"/learn/stages/{learning_path.current_stage_source_id}"
    else:
        url = (
            "/learn/final"
            if learning_path.path_type == "final_review"
            else (
                "/learn/408"
                if learning_path.path_type == "exam_408"
                else "/learn/beginner"
            )
        )
    return LearningContinueTargetRead(
        path_type=learning_path.path_type,
        stage_source_id=learning_path.current_stage_source_id,
        knowledge_point_source_id=learning_path.current_knowledge_point_source_id,
        url=url,
    )


def _require_learning_stage(
    db: Session,
    content_version_id: str,
    stage_source_id: str,
) -> LearningStage:
    stage = db.scalar(
        select(LearningStage).where(
            LearningStage.content_version_id == content_version_id,
            LearningStage.source_id == stage_source_id,
        )
    )
    if stage is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "stage_not_in_content_version",
                "stage_source_id": stage_source_id,
            },
        )
    return stage


def _require_owned_learning_session(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    session_id: str,
) -> LearningSession:
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "learning_session_not_found"},
        )
    if learning_session.user_id != principal.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "session_access_denied"},
        )
    require_role_scope(
        principal,
        "student",
        "course",
        learning_session.course_id,
    )
    _require_active_course(db, learning_session.course_id)
    _require_active_enrollment(
        db,
        principal.user_id,
        learning_session.course_id,
    )
    _require_owned_session_content_access(
        db,
        principal=principal,
        learning_session=learning_session,
    )
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    _require_exam_408_session_path_available(
        db,
        learning_session=learning_session,
    )
    return learning_session


def _require_exam_408_session_path_available(
    db: Session,
    *,
    learning_session: LearningSession,
) -> None:
    if resolve_session_path_type(db, learning_session) != "exam_408":
        return
    acquire_learning_path_authority_lock(
        db,
        course_id=learning_session.course_id,
        path_type="exam_408",
    )
    current_binding = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == learning_session.course_id,
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        )
    )
    if current_binding is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "exam_408_content_binding_unavailable"},
        )
    if (
        learning_session.course_path_binding_id != current_binding.id
        or learning_session.content_version_id
        != current_binding.content_version_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "exam_408_session_generation_changed"},
        )


def _stage_attempt_for_learning_context(
    db: Session,
    *,
    learning_session: LearningSession,
    principal: Principal,
    stage_attempt_id: str,
    lock: bool = False,
) -> StageAttempt | None:
    """Resolve an attempt recoverable from another session owned by the student."""
    query = select(StageAttempt).where(
        StageAttempt.id == stage_attempt_id,
        StageAttempt.user_id == principal.user_id,
        StageAttempt.course_id == learning_session.course_id,
        StageAttempt.content_version_id == learning_session.content_version_id,
        StageAttempt.course_path_binding_id == learning_session.course_path_binding_id,
    )
    if lock:
        query = query.with_for_update()
    stage_attempt = db.scalar(query)
    if stage_attempt is None:
        return None
    attempt_owner = db.get(LearningSession, stage_attempt.session_id)
    if (
        attempt_owner is None
        or attempt_owner.user_id != principal.user_id
        or attempt_owner.course_id != learning_session.course_id
        or attempt_owner.content_version_id
        != learning_session.content_version_id
        or attempt_owner.course_path_binding_id
        != learning_session.course_path_binding_id
    ):
        return None
    receipt_cache: dict[str, bool] = {}

    def has_assembly_receipt(session: LearningSession) -> bool:
        if session.id not in receipt_cache:
            receipt_cache[session.id] = db.scalar(
                select(LearningEvent.id).where(
                    LearningEvent.user_id == principal.user_id,
                    LearningEvent.session_id == session.id,
                    LearningEvent.event_type == "stage_assembly_request",
                    LearningEvent.client_event_id.startswith("stage-assembly:"),
                    LearningEvent.payload["stage_attempt_id"].as_string() == stage_attempt.id,
                ).limit(1)
            ) is not None
        return receipt_cache[session.id]

    def session_path_type(session: LearningSession) -> str:
        resolved_path = resolve_session_path_type(db, session)
        if resolved_path == "exam_408":
            return resolved_path
        stage_source_id = session.stage_source_id
        if (
            stage_source_id is None
            and (
                stage_attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
                or stage_attempt.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)
            )
            and (
                has_assembly_receipt(session)
                or (
                    session.id == attempt_owner.id
                    and has_assembly_receipt(learning_session)
                )
            )
        ):
            stage_source_id = stage_attempt.stage_source_id
        if (
            stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
            or (
                stage_source_id is not None
                and stage_source_id.startswith(
                    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
                )
            )
        ):
            return "final_review"
        return resolved_path

    if (
        stage_attempt.session_id != learning_session.id
        and learning_session.stage_source_id != stage_attempt.stage_source_id
        and not (
            learning_session.stage_source_id is None
            and has_assembly_receipt(learning_session)
        )
    ):
        return None
    if (
        session_path_type(learning_session) != stage_attempt.path_type
        or session_path_type(attempt_owner) != stage_attempt.path_type
    ):
        return None
    return stage_attempt


def _remediation_completion_event(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> LearningEvent | None:
    events = db.scalars(
        select(LearningEvent)
        .where(
            LearningEvent.user_id == stage_attempt.user_id,
            LearningEvent.event_type == "remediation_completed",
        )
        .order_by(LearningEvent.occurred_at, LearningEvent.id)
    )
    return next(
        (
            event
            for event in events
            if event.payload.get("stage_attempt_id") == stage_attempt.id
        ),
        None,
    )


def _require_learning_path_scope(
    db: Session,
    *,
    path_id: str,
    user_id: str,
    course_id: str,
) -> LearningPath:
    path = db.scalar(
        select(LearningPath).where(
            LearningPath.id == path_id,
            LearningPath.user_id == user_id,
            LearningPath.course_id == course_id,
            LearningPath.status == "active",
        )
    )
    if path is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "learning_path_access_denied"},
        )
    return path


def _question_scoring_mappings_batch(
    db: Session,
    content_version_id: str,
    question_source_ids: list[str],
) -> dict[str, list[tuple[str, bool, float]]]:
    """一次性按 source_id 批量取 `_question_scoring_context` 所需的知识映射。

    调用方只解包 `mappings`(`_, _, mappings = ...`), 而 question/governance
    仅用于存在性校验。此助手用 3 条 `IN` 查询批量预取, 并把每题内按
    knowledge_point_source_id 排序; 缺失时按输入顺序保持与原函数一致的
    "首个违规先报"语义(422 / question_governance_missing /
    question_knowledge_mapping_missing)。
    """
    if not question_source_ids:
        return {}
    question_by_source = {
        question.source_id: question
        for question in db.scalars(
            select(Question).where(
                Question.content_version_id == content_version_id,
                Question.source_id.in_(question_source_ids),
            )
        )
    }
    found_question_ids = [
        question_by_source[source_id].id
        for source_id in question_source_ids
        if source_id in question_by_source
    ]
    governance_by_question_id = {
        governance.question_id: governance
        for governance in db.scalars(
            select(QuestionGovernance).where(
                QuestionGovernance.content_version_id == content_version_id,
                QuestionGovernance.question_id.in_(found_question_ids),
            )
        )
    }
    mappings_by_question_id: dict[str, list[tuple[str, bool, float]]] = {}
    rows = db.execute(
        select(
            QuestionKnowledgePoint.question_id,
            KnowledgePoint.source_id,
            QuestionKnowledgePoint.is_primary,
            QuestionKnowledgePoint.weight,
        )
        .join(
            KnowledgePoint,
            KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
        )
        .where(QuestionKnowledgePoint.question_id.in_(found_question_ids))
        .order_by(QuestionKnowledgePoint.question_id, KnowledgePoint.source_id)
    ).tuples()
    for question_id, source_id, is_primary, weight in rows:
        mappings_by_question_id.setdefault(question_id, []).append(
            (source_id, bool(is_primary), float(weight))
        )
    result: dict[str, list[tuple[str, bool, float]]] = {}
    for source_id in question_source_ids:
        question = question_by_source.get(source_id)
        if question is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="question does not belong to the session content version",
            )
        if question.review_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "question_not_approved",
                    "question_source_id": source_id,
                },
            )
        if question.id not in governance_by_question_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "question_governance_missing",
                    "question_source_id": source_id,
                },
            )
        mappings = mappings_by_question_id.get(question.id)
        if not mappings:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "question_knowledge_mapping_missing",
                    "question_source_id": source_id,
                },
            )
        result[source_id] = mappings
    return result


def _question_scoring_context(
    db: Session,
    content_version_id: str,
    question_source_id: str,
) -> tuple[Question, QuestionGovernance, list[tuple[str, bool, float]]]:
    question = db.scalar(
        select(Question).where(
            Question.content_version_id == content_version_id,
            Question.source_id == question_source_id,
        )
    )
    if question is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="question does not belong to the session content version",
        )
    if question.review_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_not_approved",
                "question_source_id": question_source_id,
            },
        )
    governance = db.scalar(
        select(QuestionGovernance).where(
            QuestionGovernance.content_version_id == content_version_id,
            QuestionGovernance.question_id == question.id,
        )
    )
    if governance is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_governance_missing",
                "question_source_id": question_source_id,
            },
        )
    mappings = list(
        db.execute(
            select(
                KnowledgePoint.source_id,
                QuestionKnowledgePoint.is_primary,
                QuestionKnowledgePoint.weight,
            )
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .where(QuestionKnowledgePoint.question_id == question.id)
            .order_by(KnowledgePoint.source_id)
        ).tuples()
    )
    if not mappings:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_knowledge_mapping_missing",
                "question_source_id": question_source_id,
            },
        )
    return question, governance, [
        (source_id, bool(is_primary), float(weight))
        for source_id, is_primary, weight in mappings
    ]


def _normalized_exact_value(value: str | int | bool) -> str:
    return unicodedata.normalize("NFKC", str(value)).strip().casefold()


def _ordered_fill_slots(value: str | int | bool) -> list[str] | None:
    text = _normalized_exact_value(value).replace("\r\n", "\n").replace("\r", "\n")
    slots: list[str] = []
    start = depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and char in "、,;\n":
            slots.append(text[start:index].strip())
            start = index + 1
    slots.append(text[start:].strip())
    return slots if depth == 0 and all(slots) else None


def _fill_slot_variants(slot: str) -> set[str]:
    # Only explicit aliases are alternatives; e.g. I/O is never a delimiter.
    match = re.fullmatch(r"([^()]+)\(或([^()]+)\)", slot)
    if match is None:
        return {slot}
    alternatives = [match[1].strip(), match[2].strip()]
    return {slot, *alternatives} if all(alternatives) else {slot}


def _normalized_choice_sequence(value: str | int | bool) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", str(value)).upper()
    return tuple(re.findall(r"(?<![A-Z])([A-H])(?![A-Z])", normalized))


def _normalized_judgment(value: str | int | bool) -> bool | None:
    normalized = _normalized_exact_value(value)
    if normalized in {"t", "true", "1", "正确", "对", "是", "√", "✓"}:
        return True
    if normalized in {"f", "false", "0", "错误", "错", "否", "\u00d7", "✗"}:
        return False
    return None


def _score_server_side(
    question: Question,
    governance: QuestionGovernance,
    response: str | int | bool,
) -> tuple[bool, float]:
    normalized_eligibility = governance.auto_score_eligibility.strip().casefold()
    if (
        normalized_eligibility not in {"eligible", "是", "true", "yes", "1"}
        or not question.standard_answer
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_requires_server_grading",
                "question_source_id": question.source_id,
            },
        )
    question_type = question.question_type.strip().casefold()
    if question_type in {"判断题", "判断", "true_false", "boolean"}:
        expected_judgment = _normalized_judgment(question.standard_answer)
        if expected_judgment is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "question_requires_server_grading",
                    "question_source_id": question.source_id,
                },
            )
        correct = _normalized_judgment(response) is expected_judgment
    elif question_type == "填空题":
        expected_slots = _ordered_fill_slots(question.standard_answer)
        prompt = unicodedata.normalize("NFKC", question.prompt)
        blank_count = len(re.findall(r"_{2,}|\(\s*\)", prompt))
        if not expected_slots or blank_count != len(expected_slots):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "question_requires_server_grading",
                    "question_source_id": question.source_id,
                },
            )
        actual_slots = _ordered_fill_slots(response)
        correct = actual_slots is not None and len(actual_slots) == blank_count and all(
            actual in _fill_slot_variants(expected)
            for actual, expected in zip(actual_slots, expected_slots, strict=True)
        )
    elif question_type == "multi_blank_choice":
        expected_sequence = _normalized_choice_sequence(question.standard_answer)
        correct = bool(expected_sequence) and (
            _normalized_choice_sequence(response) == expected_sequence
        )
    else:
        correct = _normalized_exact_value(response) == _normalized_exact_value(
            question.standard_answer
        )
    return correct, 1.0 if correct else 0.0


def _require_rubric(
    db: Session,
    *,
    content_version_id: str,
    question: Question,
) -> Rubric:
    rubrics = list(db.scalars(
        select(Rubric).where(
            Rubric.content_version_id == content_version_id,
            Rubric.question_id == question.id,
        )
    ))
    governance = db.scalar(
        select(QuestionGovernance).where(
            QuestionGovernance.content_version_id == content_version_id,
            QuestionGovernance.question_id == question.id,
        )
    )
    requires_approved_rubric = (
        governance is not None and governance.review_difficulty_band is not None
    )
    if (
        len(rubrics) != 1
        or (requires_approved_rubric and rubrics[0].review_status != "approved")
        or rubrics[0].total_points <= 0
        or not rubrics[0].scoring_points
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "usable_question_rubric_missing",
                "question_source_id": question.source_id,
            },
        )
    return rubrics[0]


class _RubricGradeInput(NamedTuple):
    question_id: str
    governance_id: str
    rubric_id: str
    question_prompt: str
    question_type: str
    standard_answer: str
    response: str | int | bool
    total_points: float
    scoring_points: Any
    key_terms: Any
    unacceptable_errors: Any
    auto_scoring_advice: str | None


def _rubric_grade_input(
    *,
    question: Question,
    governance: QuestionGovernance,
    rubric: Rubric,
    response: str | int | bool,
) -> _RubricGradeInput:
    detached = json.loads(
        json.dumps(
            {
                "scoring_points": rubric.scoring_points,
                "key_terms": rubric.key_terms,
                "unacceptable_errors": rubric.unacceptable_errors,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    return _RubricGradeInput(
        question_id=question.id,
        governance_id=governance.id,
        rubric_id=rubric.id,
        question_prompt=question.prompt,
        question_type=question.question_type,
        standard_answer=question.standard_answer or "",
        response=response,
        total_points=float(rubric.total_points),
        scoring_points=detached["scoring_points"],
        key_terms=detached["key_terms"],
        unacceptable_errors=detached["unacceptable_errors"],
        auto_scoring_advice=rubric.auto_scoring_advice,
    )


def _rubric_grade_snapshot(
    grade_input: _RubricGradeInput,
    *,
    rubric_review_status: str,
) -> dict[str, Any]:
    return {
        "question": {
            "id": grade_input.question_id,
            "prompt": grade_input.question_prompt,
            "question_type": grade_input.question_type,
            "standard_answer": grade_input.standard_answer,
        },
        "rubric": {
            "id": grade_input.rubric_id,
            "total_points": grade_input.total_points,
            "scoring_points": grade_input.scoring_points,
            "key_terms": grade_input.key_terms,
            "unacceptable_errors": grade_input.unacceptable_errors,
            "auto_scoring_advice": grade_input.auto_scoring_advice,
            "review_status": rubric_review_status,
        },
        "response": grade_input.response,
    }


def _request_rubric_grade(
    request: Request,
    *,
    grade_input: _RubricGradeInput,
) -> RubricGrade:
    try:
        grade = grade_rubric_assisted_answer(
            request.app.state.model_gateway,
            question_prompt=grade_input.question_prompt,
            question_type=grade_input.question_type,
            standard_answer=grade_input.standard_answer,
            response=grade_input.response,
            total_points=grade_input.total_points,
            scoring_points=grade_input.scoring_points,
            key_terms=grade_input.key_terms,
            unacceptable_errors=grade_input.unacceptable_errors,
            auto_scoring_advice=grade_input.auto_scoring_advice,
        )
    except (ModelGatewayError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "model_grading_unavailable",
                "failure_type": type(error).__name__,
            },
        ) from None
    return grade


def _claim_rubric_interaction(
    db: Session,
    *,
    learning_session: LearningSession,
    payload: AttemptCreate,
    grade_input: _RubricGradeInput,
    request: Request,
) -> tuple[str, int, RubricGrade | None]:
    fingerprint = hashlib.sha256(json.dumps(
        {"session_id": learning_session.id, "payload": payload.model_dump(mode="json"),
         "grading": _rubric_grade_snapshot(grade_input, rubric_review_status="approved")},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()
    query = select(AiInteraction).where(
        AiInteraction.user_id == learning_session.user_id,
        AiInteraction.client_request_id == (
            "formal:" + hashlib.sha256(payload.client_event_id.encode()).hexdigest()
        ),
    ).with_for_update()
    interaction = db.scalar(query)
    now = datetime.now(UTC)
    if interaction is not None:
        if interaction.request_fingerprint != fingerprint:
            raise HTTPException(409, detail={"code": "client_event_id_conflict"})
        if interaction.processing_status == "completed":
            stored = type_cast(dict[str, Any], interaction.structured_output)
            grade = RubricGrade(
                score=float(stored["score"]), correct=float(stored["score"]) >= 0.6,
                review_required=stored["review_required"],
                feedback_codes=tuple(stored["feedback_codes"]),
                input_hash=interaction.input_hash,
                model_response=ModelResponse(
                    text=json.dumps(stored), citations=(), no_hit=interaction.no_hit,
                    provider=interaction.provider, model_name=interaction.model_name,
                    request_id=(interaction.provider_request_ids[-1]
                                if interaction.provider_request_ids else None),
                ),
            )
            result: tuple[str, int, RubricGrade | None] = (
                interaction.id, interaction.attempt_count, grade
            )
            db.rollback()
            return result
        started = interaction.processing_started_at
        if started is not None and started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if interaction.processing_status == "processing" and (
            started is None or now - started < timedelta(
                seconds=request.app.state.settings.model_timeout_seconds + 30
            )
        ):
            raise HTTPException(
                409, detail={"code": "model_grading_in_progress"}, headers={"Retry-After": "1"}
            )
        interaction.attempt_count += 1
        interaction.processing_status = "processing"
        interaction.processing_started_at = now
        interaction.error_code = None
        result = (interaction.id, interaction.attempt_count, None)
        db.commit()
        return result
    interaction = AiInteraction(
        user_id=learning_session.user_id,
        session_id=learning_session.id,
        content_version_id=learning_session.content_version_id,
        course_id=learning_session.course_id,
        course_path_binding_id=learning_session.course_path_binding_id,
        path_type=resolve_session_path_type(db, learning_session),
        purpose="short_answer_grading",
        provider="pending",
        model_name="pending",
        prompt_version=RUBRIC_GRADING_PROMPT_VERSION,
        input_hash=rubric_grading_input_hash(
            question_prompt=grade_input.question_prompt,
            question_type=grade_input.question_type,
            standard_answer=grade_input.standard_answer,
            response=grade_input.response,
            total_points=grade_input.total_points,
            scoring_points=grade_input.scoring_points,
            key_terms=grade_input.key_terms,
            unacceptable_errors=grade_input.unacceptable_errors,
            auto_scoring_advice=grade_input.auto_scoring_advice,
        ),
        client_request_id="formal:" + hashlib.sha256(payload.client_event_id.encode()).hexdigest(),
        request_fingerprint=fingerprint,
        processing_status="processing",
        processing_started_at=now,
        attempt_count=1,
        review_status="pending",
    )
    db.add(interaction)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail={"code": "model_grading_in_progress"}) from None
    result = (interaction.id, 1, None)
    db.commit()
    return result


def _finish_rubric_interaction(
    request: Request,
    *,
    interaction_id: str,
    claim_number: int,
    grade: RubricGrade | None,
) -> None:
    with request.app.state.database.session_factory.begin() as db:
        interaction = db.scalar(select(AiInteraction).where(
            AiInteraction.id == interaction_id,
        ).with_for_update())
        if interaction is None or interaction.attempt_count != claim_number:
            raise HTTPException(409, detail={"code": "model_grading_claim_changed"})
        if grade is None:
            interaction.processing_status = "failed"
            interaction.error_code = "model_grading_unavailable"
            return
        interaction.provider = grade.model_response.provider
        interaction.model_name = grade.model_response.model_name
        if interaction.input_hash != grade.input_hash:
            raise HTTPException(409, detail={"code": "question_scoring_context_changed"})
        interaction.processing_status = "completed"
        interaction.no_hit = grade.model_response.no_hit
        interaction.review_status = "pending"
        interaction.structured_output = {
            "score": grade.score, "review_required": grade.review_required,
            "feedback_codes": list(grade.feedback_codes),
        }
        if grade.model_response.request_id is not None:
            interaction.provider_request_ids = [
                *interaction.provider_request_ids, grade.model_response.request_id,
            ]


def _completed_rubric_interaction(
    db: Session, interaction_id: str, grade: RubricGrade,
) -> AiInteraction:
    interaction = db.get(AiInteraction, interaction_id)
    if interaction is None or interaction.processing_status != "completed":
        raise HTTPException(409, detail={"code": "model_grading_claim_changed"})
    interaction.review_status = "pending_teacher" if grade.review_required else "auto_accepted"
    return interaction


class _RubricAttemptContext(NamedTuple):
    learning_session: LearningSession
    stage_attempt: StageAttempt
    question: Question
    governance: QuestionGovernance
    mappings: list[tuple[str, bool, float]]
    rubric: Rubric


def _revalidate_rubric_attempt_after_model(
    db: Session,
    *,
    session_id: str,
    payload: AttemptCreate,
    principal: Principal,
    request: Request,
    expected_grade_input: _RubricGradeInput,
) -> AttemptRead | _RubricAttemptContext:
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
        missing_status_code=status.HTTP_404_NOT_FOUND,
        missing_detail="session not found",
        review_qa_event_type="question_attempt_recorded",
    )
    existing = _existing_attempt_by_event(
        db,
        user_id=principal.user_id,
        client_event_id=payload.client_event_id,
    )
    if existing is not None:
        if (
            existing.session_id != learning_session.id
            or existing.stage_attempt_id != payload.stage_attempt_id
            or existing.question_source_id != payload.question_source_id
            or existing.response != payload.response
            or existing.confidence != payload.confidence
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "client_event_id_conflict"},
            )
        if not existing.result_snapshot:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "legacy_attempt_not_replayable"},
            )
        existing_stage_attempt = _stage_attempt_for_learning_context(
            db,
            learning_session=learning_session,
            principal=principal,
            stage_attempt_id=payload.stage_attempt_id,
            lock=True,
        )
        if existing_stage_attempt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "stage_attempt_not_found"},
            )
        _require_valid_final_review_v3_snapshot(
            db,
            request,
            stage_attempt=existing_stage_attempt,
        )
        return _student_attempt_response(
            AttemptRead.model_validate(existing.result_snapshot),
            existing_stage_attempt,
        )
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=payload.stage_attempt_id,
        lock=True,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    _require_valid_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    if stage_attempt.completed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_attempt_already_completed"},
        )
    if payload.question_source_id not in set(stage_attempt.question_source_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_not_assigned",
                "stage_attempt_id": stage_attempt.id,
            },
        )
    if _duplicate_attempt_by_stage_question(
        db,
        stage_attempt_id=stage_attempt.id,
        question_source_id=payload.question_source_id,
    ) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "question_already_attempted"},
        )
    question, governance, mappings = _question_scoring_context(
        db,
        learning_session.content_version_id,
        payload.question_source_id,
    )
    if governance.auto_score_eligibility.strip().casefold() != "rubric_assisted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "question_scoring_context_changed"},
        )
    rubric = _require_rubric(
        db,
        content_version_id=learning_session.content_version_id,
        question=question,
    )
    if _rubric_grade_input(
        question=question,
        governance=governance,
        rubric=rubric,
        response=payload.response,
    ) != expected_grade_input:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "question_scoring_context_changed"},
        )
    return _RubricAttemptContext(
        learning_session=learning_session,
        stage_attempt=stage_attempt,
        question=question,
        governance=governance,
        mappings=mappings,
        rubric=rubric,
    )


@router.get("/learning/overview", response_model=list[LearningOverviewRead])
def read_learning_overview(
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> list[LearningOverviewRead]:
    require_any_role(principal, "student")
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    has_system_scope = any(
        assignment.code == "student"
        and assignment.scope_type == "system"
        and assignment.scope_id is None
        for assignment in principal.role_assignments
    )
    course_scope_ids = {
        assignment.scope_id
        for assignment in principal.role_assignments
        if assignment.code == "student"
        and assignment.scope_type == "course"
        and assignment.scope_id is not None
    }
    if not has_system_scope and not course_scope_ids:
        return []
    course_query = (
        select(Course, Enrollment.learning_goal)
        .join(Enrollment, Enrollment.course_id == Course.id)
        .where(
            Enrollment.user_id == principal.user_id,
            Enrollment.status == "active",
            Course.status == "active",
        )
        .order_by(Course.code, Course.id)
    )
    if not has_system_scope:
        course_query = course_query.where(Course.id.in_(course_scope_ids))
    course_rows = list(db.execute(course_query).tuples())
    if not course_rows:
        return []
    beginner_stage_source_ids = _beginner_stage_scope(request)
    final_review_stage_source_ids = _final_review_stage_scope(request)
    final_review_anchor_stage_source_ids = _final_review_anchor_scope(request)
    exam_408_configured_ids = tuple(
        request.app.state.settings.exam_408_stage_source_ids
    )
    overview: list[LearningOverviewRead] = []
    preload = _preload_learning_overview(
        db,
        user_id=principal.user_id,
        courses=[course for course, _ in course_rows],
        beginner_stage_source_ids=beginner_stage_source_ids,
        final_review_stage_source_ids=final_review_stage_source_ids,
    )
    for course, learning_goal in course_rows:
        course_overview = _build_learning_overview_for_course(
            db,
            user_id=principal.user_id,
            course=course,
            learning_goal=learning_goal,
            beginner_stage_source_ids=beginner_stage_source_ids,
            final_review_stage_source_ids=final_review_stage_source_ids,
            final_review_anchor_stage_source_ids=final_review_anchor_stage_source_ids,
            exam_408_configured_ids=exam_408_configured_ids,
            preload=preload,
        )
        if course_overview is not None:
            overview.append(course_overview)
    return overview


@dataclass(frozen=True)
class _LearningOverviewPreload:
    lesson_next: LessonNextPreload
    content_versions_by_course: dict[str, ContentVersion]
    content_binding_ids_by_course: dict[str, str]
    learning_access_modes_by_course: dict[
        str,
        Literal[
            "public", "teacher_review_online", "review_qa", "content_under_review"
        ],
    ]
    exam_408_content_versions_by_course: dict[str, ContentVersion]
    exam_408_binding_ids_by_course: dict[str, str]
    stage_rows_by_version: dict[str, list[tuple[LearningStage, StageBlueprint]]]
    attempts_by_course_version: dict[
        tuple[str, str], dict[str, list[StageAttempt]]
    ]
    point_ids_by_stage: dict[str, set[str]]
    paths_by_course_version: dict[tuple[str, str], dict[str, LearningPath]]


def _preload_learning_overview(
    db: Session,
    *,
    user_id: str,
    courses: list[Course],
    beginner_stage_source_ids: tuple[str, ...],
    final_review_stage_source_ids: tuple[str, ...],
) -> _LearningOverviewPreload:
    course_ids = tuple(course.id for course in courses)
    bindings = list(
        db.scalars(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id.in_(course_ids),
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status.in_(("active", "draft")),
            )
        )
    )
    exam_bindings = list(
        db.scalars(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id.in_(course_ids),
                CoursePathContentBinding.path_type == "exam_408",
                CoursePathContentBinding.status.in_(("active", "draft")),
            )
        )
    )
    versions_by_id = {
        version.id: version
        for version in db.scalars(
            select(ContentVersion).where(
                ContentVersion.id.in_(
                    tuple(
                        {
                            binding.content_version_id
                            for binding in [*bindings, *exam_bindings]
                        }
                    )
                )
            )
        )
    } if bindings or exam_bindings else {}
    bindings_by_course_status = {
        (binding.course_id, binding.status): binding for binding in bindings
    }
    draft_bindings = [binding for binding in bindings if binding.status == "draft"]
    draft_version_ids = tuple(
        {
            binding.content_version_id
            for binding in draft_bindings
            if binding.content_version_id in versions_by_id
        }
    )
    preview_version_ids = {
        scope_id
        for scope_id in db.scalars(
            select(UserRole.scope_id)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                User.status == "active",
                Role.code.in_(("product_owner", "teacher", "content_previewer")),
                UserRole.scope_type == "content_version",
                UserRole.scope_id.in_(draft_version_ids),
            )
        )
        if scope_id is not None
    } if draft_version_ids else set()
    qa_binding_ids = tuple(binding.id for binding in draft_bindings)
    qa_authorization_keys = {
        (
            authorization.course_id,
            authorization.course_path_binding_id,
            authorization.content_version_id,
        )
        for authorization in db.scalars(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.user_id == user_id,
                ContentReviewQaAuthorization.status == "active",
                ContentReviewQaAuthorization.course_path_binding_id.in_(qa_binding_ids),
            )
        )
        if _as_utc(authorization.expires_at) > datetime.now(UTC)
    } if qa_binding_ids else set()
    content_versions_by_course: dict[str, ContentVersion] = {}
    content_binding_ids_by_course: dict[str, str] = {}
    learning_access_modes_by_course: dict[
        str, Literal[
            "public", "teacher_review_online", "review_qa", "content_under_review"
        ]
    ] = {}
    for course in courses:
        active = bindings_by_course_status.get((course.id, "active"))
        active_version = (
            versions_by_id.get(active.content_version_id) if active is not None else None
        )
        if (
            active is not None
            and active.content_version_id == course.current_content_version_id
            and active_version is not None
            and active_version.status == "published"
            and active_version.validation_status == "ready"
        ):
            content_versions_by_course[course.id] = active_version
            content_binding_ids_by_course[course.id] = active.id
            learning_access_modes_by_course[course.id] = "public"
            continue
        draft = bindings_by_course_status.get((course.id, "draft"))
        draft_version = (
            versions_by_id.get(draft.content_version_id) if draft is not None else None
        )
        if (
            draft is None
            or draft_version is None
            or draft_version.status not in {"staging", "approved"}
            or draft_version.validation_status != "ready"
            or (draft_version.teacher_approved and draft_version.status != "approved")
        ):
            continue
        if draft_version.id in preview_version_ids:
            content_versions_by_course[course.id] = draft_version
            content_binding_ids_by_course[course.id] = draft.id
            learning_access_modes_by_course[course.id] = "teacher_review_online"
        elif (
            course.id,
            draft.id,
            draft_version.id,
        ) in qa_authorization_keys:
            content_versions_by_course[course.id] = draft_version
            content_binding_ids_by_course[course.id] = draft.id
            learning_access_modes_by_course[course.id] = "review_qa"
        else:
            learning_access_modes_by_course[course.id] = "content_under_review"
    exam_bindings_by_course_status = {
        (binding.course_id, binding.status): binding for binding in exam_bindings
    }
    exam_draft_version_ids = tuple(
        {
            binding.content_version_id
            for binding in exam_bindings
            if binding.status == "draft" and binding.content_version_id in versions_by_id
        }
    )
    exam_preview_version_ids = {
        scope_id
        for scope_id in db.scalars(
            select(UserRole.scope_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                Role.code == "content_previewer",
                UserRole.scope_type == "content_version",
                UserRole.scope_id.in_(exam_draft_version_ids),
            )
        )
        if scope_id is not None
    } if exam_draft_version_ids else set()
    exam_408_content_versions_by_course: dict[str, ContentVersion] = {}
    exam_408_binding_ids_by_course: dict[str, str] = {}
    for course in courses:
        draft = exam_bindings_by_course_status.get((course.id, "draft"))
        draft_version = (
            versions_by_id.get(draft.content_version_id) if draft is not None else None
        )
        if (
            draft is not None
            and draft_version is not None
            and draft_version.validation_status == "ready"
            and draft_version.status in {"staging", "approved"}
            and (not draft_version.teacher_approved or draft_version.status == "approved")
            and is_original_408_content_version(draft_version)
            and draft_version.id in exam_preview_version_ids
        ):
            exam_408_content_versions_by_course[course.id] = draft_version
            exam_408_binding_ids_by_course[course.id] = draft.id
            continue
        active = exam_bindings_by_course_status.get((course.id, "active"))
        active_version = (
            versions_by_id.get(active.content_version_id) if active is not None else None
        )
        if (
            active is not None
            and active_version is not None
            and active_version.status == "published"
            and active_version.validation_status == "ready"
            and is_original_408_content_version(active_version)
        ):
            exam_408_content_versions_by_course[course.id] = active_version
            exam_408_binding_ids_by_course[course.id] = active.id
    visible_version_ids = tuple(
        {
            version.id
            for version in [
                *content_versions_by_course.values(),
                *exam_408_content_versions_by_course.values(),
            ]
        }
    )
    stage_rows_by_version: dict[str, list[tuple[LearningStage, StageBlueprint]]] = {}
    if visible_version_ids:
        visible_stage_source_ids = tuple(
            set(beginner_stage_source_ids) | set(final_review_stage_source_ids)
        )
        for stage, blueprint in db.execute(
            select(LearningStage, StageBlueprint)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id.in_(visible_version_ids),
                LearningStage.parameter_status == "approved",
                StageBlueprint.content_version_id == LearningStage.content_version_id,
                StageBlueprint.parameter_status == "approved",
                LearningStage.source_id.in_(visible_stage_source_ids),
            )
            .order_by(
                LearningStage.content_version_id,
                LearningStage.stage_order,
                LearningStage.source_id,
            )
        ).tuples():
            stage_rows_by_version.setdefault(stage.content_version_id, []).append(
                (stage, blueprint)
            )
    visible_binding_ids = tuple(
        set(content_binding_ids_by_course.values())
        | set(exam_408_binding_ids_by_course.values())
    )
    attempts_by_course_version: dict[
        tuple[str, str], dict[str, list[StageAttempt]]
    ] = {}
    if visible_binding_ids:
        for stage_attempt in db.scalars(
            select(StageAttempt)
            .join(LearningSession, LearningSession.id == StageAttempt.session_id)
            .where(
                StageAttempt.user_id == user_id,
                LearningSession.course_id.in_(course_ids),
                StageAttempt.content_version_id.in_(visible_version_ids),
                StageAttempt.course_path_binding_id.in_(visible_binding_ids),
                LearningSession.course_path_binding_id
                == StageAttempt.course_path_binding_id,
                StageAttempt.path_type == DEFAULT_PATH_TYPE,
            )
            .order_by(StageAttempt.attempt_number, StageAttempt.id)
        ):
            if stage_attempt.course_path_binding_id is not None:
                attempts_by_course_version.setdefault(
                    (stage_attempt.course_id, stage_attempt.course_path_binding_id), {}
                ).setdefault(stage_attempt.stage_source_id, []).append(stage_attempt)
    visible_stage_ids = tuple(
        stage.id
        for stage_rows in stage_rows_by_version.values()
        for stage, _ in stage_rows
    )
    point_ids_by_stage: dict[str, set[str]] = {}
    if visible_stage_ids:
        for stage_id, knowledge_point_id in db.execute(
            select(LearningStage.id, KnowledgePoint.id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.stage_id == LearningStage.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id == LearningStageKnowledgePoint.knowledge_point_id,
            )
            .where(
                LearningStage.id.in_(visible_stage_ids),
                LearningStageKnowledgePoint.content_version_id
                == LearningStage.content_version_id,
                KnowledgePoint.content_version_id == LearningStage.content_version_id,
                KnowledgePoint.review_status == "approved",
            )
        ).tuples():
            point_ids_by_stage.setdefault(stage_id, set()).add(knowledge_point_id)
    paths_by_course_version: dict[tuple[str, str], dict[str, LearningPath]] = {}
    if visible_binding_ids:
        for path in db.scalars(
            select(LearningPath).where(
                LearningPath.user_id == user_id,
                LearningPath.course_id.in_(course_ids),
                LearningPath.content_version_id.in_(visible_version_ids),
                LearningPath.course_path_binding_id.in_(visible_binding_ids),
                LearningPath.path_type.in_(("beginner", "final_review", "exam_408")),
                LearningPath.status == "active",
            )
        ):
            binding_id = path.course_path_binding_id
            if binding_id is not None:
                paths_by_type = paths_by_course_version.setdefault(
                    (path.course_id, binding_id), {}
                )
                paths_by_type[path.path_type] = path
    return _LearningOverviewPreload(
        lesson_next=load_lesson_next_preload(
            db, user_id, list(visible_version_ids),
            [course.id for course in courses],
            list(visible_binding_ids),
        ),
        content_versions_by_course=content_versions_by_course,
        content_binding_ids_by_course=content_binding_ids_by_course,
        learning_access_modes_by_course=learning_access_modes_by_course,
        exam_408_content_versions_by_course=exam_408_content_versions_by_course,
        exam_408_binding_ids_by_course=exam_408_binding_ids_by_course,
        stage_rows_by_version=stage_rows_by_version,
        attempts_by_course_version=attempts_by_course_version,
        point_ids_by_stage=point_ids_by_stage,
        paths_by_course_version=paths_by_course_version,
    )


def _build_learning_overview_for_course(
    db: Session,
    *,
    user_id: str,
    course: Course,
    learning_goal: str | None,
    beginner_stage_source_ids: tuple[str, ...],
    final_review_stage_source_ids: tuple[str, ...],
    final_review_anchor_stage_source_ids: tuple[str, ...],
    exam_408_configured_ids: tuple[str, ...],
    preload: _LearningOverviewPreload | None = None,
) -> LearningOverviewRead | None:
    learning_access_mode = (
        preload.learning_access_modes_by_course.get(course.id)
        if preload is not None
        else None
    )
    if learning_access_mode == "content_under_review":
        return LearningOverviewRead(
            course_id=course.id,
            course_code=course.code,
            course_title=course.title,
            content_version_id="",
            content_version_label="",
            access_mode="preview",
            learning_access_mode="content_under_review",
            available_paths=[],
            selected_learning_goal="beginner",
            continue_target=None,
            chapters=[],
            stages=[],
        )
    content_version = (
        preload.content_versions_by_course.get(course.id)
        if preload is not None
        else content_version_for_learning_path(
            db,
            user_id,
            course_id=course.id,
            path_type="beginner",
        )
    )
    if content_version is None:
        return None
    content_binding_id = (
        preload.content_binding_ids_by_course.get(course.id)
        if preload is not None
        else (
            authority.binding_id
            if (
                authority := resolve_course_current_authority(
                    db,
                    user_id=user_id,
                    course_id=course.id,
                    path_type="beginner",
                )
            ) is not None
            and authority.content_version_id == content_version.id
            else None
        )
    )
    if content_binding_id is None:
        return None
    exam_408_content_version = (
        preload.exam_408_content_versions_by_course.get(course.id)
        if preload is not None
        else content_version_for_learning_path(
            db,
            user_id,
            course_id=course.id,
            path_type="exam_408",
        )
    )
    try:
        exam_408_stage_source_ids = (
            resolve_exam_408_stage_source_ids(
                db,
                exam_408_content_version.id,
                exam_408_configured_ids,
            )
            if exam_408_content_version is not None
            else ()
        )
    except Exam408ScopeIncomplete:
        exam_408_stage_source_ids = ()
    stage_rows = (
        [
            row
            for row in preload.stage_rows_by_version.get(content_version.id, [])
            if row[0].source_id in beginner_stage_source_ids
        ]
        if preload is not None
        else list(
        db.execute(
            select(LearningStage, StageBlueprint)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == content_version.id,
                LearningStage.parameter_status == "approved",
                StageBlueprint.content_version_id == content_version.id,
                StageBlueprint.parameter_status == "approved",
                LearningStage.source_id.in_(beginner_stage_source_ids),
            )
            .order_by(LearningStage.stage_order, LearningStage.source_id)
        ).tuples()
    )
    )
    attempts_by_stage = (
        preload.attempts_by_course_version.get((course.id, content_binding_id), {})
        if preload is not None
        else {}
    )
    if preload is None:
        for stage_attempt in db.scalars(
        select(StageAttempt)
        .join(LearningSession, LearningSession.id == StageAttempt.session_id)
        .where(
            StageAttempt.user_id == user_id,
            LearningSession.course_id == course.id,
            StageAttempt.content_version_id == content_version.id,
            StageAttempt.course_path_binding_id == content_binding_id,
            LearningSession.course_path_binding_id == content_binding_id,
            StageAttempt.path_type == DEFAULT_PATH_TYPE,
        )
        .order_by(StageAttempt.attempt_number, StageAttempt.id)
        ):
            attempts_by_stage.setdefault(stage_attempt.stage_source_id, []).append(
                stage_attempt
            )
    stages: list[LearningStageOverviewRead] = []
    for stage, blueprint in stage_rows:
        stage_attempts = attempts_by_stage.get(stage.source_id, [])
        attempt_count = len(stage_attempts)
        latest_passed = stage_attempts[-1].passed if stage_attempts else None
        stages.append(
            LearningStageOverviewRead(
                source_id=stage.source_id,
                stage_order=stage.stage_order,
                chapter_order=stage.chapter_order,
                chapter=stage.chapter,
                difficulty_level=stage.difficulty_level,
                objective=stage.objective,
                question_count=blueprint.question_count,
                retest_opportunities=blueprint.retest_opportunities,
                attempts_used=attempt_count,
                latest_passed=latest_passed,
                retests_remaining=remaining_retest_opportunities(
                    retest_opportunities=blueprint.retest_opportunities,
                    attempts_used=attempt_count,
                    latest_passed=latest_passed,
                ),
            )
        )
    point_ids_by_stage: dict[str, set[str]] = {
        stage.source_id: set() for stage, _ in stage_rows
    }
    if stage_rows:
        point_rows = (
            (
                (stage.source_id, point_id)
                for stage, _ in stage_rows
                for point_id in preload.point_ids_by_stage.get(stage.id, set())
            )
            if preload is not None
            else db.execute(
            select(LearningStage.source_id, KnowledgePoint.id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.stage_id == LearningStage.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id
                == LearningStageKnowledgePoint.knowledge_point_id,
            )
            .where(
                LearningStage.id.in_([stage.id for stage, _ in stage_rows]),
                LearningStageKnowledgePoint.content_version_id
                == content_version.id,
                KnowledgePoint.content_version_id == content_version.id,
                KnowledgePoint.review_status == "approved",
            )
        ).tuples()
        )
        for stage_source_id, knowledge_point_id in point_rows:
            point_ids_by_stage[stage_source_id].add(knowledge_point_id)

    ordered_chapter_keys: list[tuple[int | None, str]] = []
    stage_ids_by_chapter: dict[tuple[int | None, str], list[str]] = {}
    point_ids_by_chapter: dict[tuple[int | None, str], set[str]] = {}
    for stage, _ in stage_rows:
        chapter_key = (stage.chapter_order, stage.chapter)
        if chapter_key not in stage_ids_by_chapter:
            ordered_chapter_keys.append(chapter_key)
            stage_ids_by_chapter[chapter_key] = []
            point_ids_by_chapter[chapter_key] = set()
        stage_ids_by_chapter[chapter_key].append(stage.source_id)
        point_ids_by_chapter[chapter_key].update(
            point_ids_by_stage.get(stage.source_id, set())
        )
    chapters = [
        LearningChapterOverviewRead(
            chapter_order=chapter_order,
            chapter=chapter,
            stage_source_ids=stage_ids_by_chapter[(chapter_order, chapter)],
            knowledge_point_count=len(
                point_ids_by_chapter[(chapter_order, chapter)]
            ),
        )
        for chapter_order, chapter in ordered_chapter_keys
    ]
    available_paths = ["beginner"]
    final_review_scope = set(final_review_stage_source_ids)
    final_review_anchor_scope = set(final_review_anchor_stage_source_ids)
    final_review_anchor_rows = [
        stage
        for stage, _ in stage_rows
        if stage.source_id in final_review_anchor_scope
    ]
    final_review_chapters = {
        (stage.chapter_order, stage.chapter)
        for stage in final_review_anchor_rows
    }
    if (
        len(final_review_anchor_rows)
        == len(final_review_anchor_stage_source_ids)
        and len(final_review_chapters)
        == len(final_review_anchor_stage_source_ids)
    ):
        available_paths.append("final_review")

    if exam_408_stage_source_ids:
        assert exam_408_content_version is not None
        exam_408_found = {
            stage_source_id
            for stage_source_id in db.scalars(
                select(LearningStage.source_id)
                .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
                .where(
                    LearningStage.content_version_id
                    == exam_408_content_version.id,
                    LearningStage.parameter_status == "approved",
                    StageBlueprint.content_version_id
                    == exam_408_content_version.id,
                    StageBlueprint.parameter_status == "approved",
                    LearningStage.source_id.in_(exam_408_stage_source_ids),
                )
            )
        }
        if len(exam_408_found) == len(exam_408_stage_source_ids):
            available_paths.append("exam_408")

    path_stage_scopes = {
        "beginner": set(beginner_stage_source_ids),
        "final_review": final_review_scope,
        "exam_408": set(exam_408_stage_source_ids),
    }
    visible_content_version_ids = {content_version.id}
    binding_ids_by_path_type = {
        "beginner": content_binding_id,
        "final_review": content_binding_id,
    }
    if exam_408_content_version is not None:
        visible_content_version_ids.add(exam_408_content_version.id)
        exam_408_binding_id = (
            preload.exam_408_binding_ids_by_course.get(course.id)
            if preload is not None
            else db.scalar(
                select(CoursePathContentBinding.id).where(
                    CoursePathContentBinding.course_id == course.id,
                    CoursePathContentBinding.path_type == "exam_408",
                    CoursePathContentBinding.content_version_id
                    == exam_408_content_version.id,
                    CoursePathContentBinding.status == "active",
                ).limit(1)
            )
        )
        if exam_408_binding_id is not None:
            binding_ids_by_path_type["exam_408"] = exam_408_binding_id
    preloaded_paths = (
        {
            **preload.paths_by_course_version.get(
                (course.id, content_binding_id), {}
            ),
            **(
                preload.paths_by_course_version.get(
                    (course.id, binding_ids_by_path_type["exam_408"]), {}
                )
                if "exam_408" in binding_ids_by_path_type
                else {}
            ),
        }
        if preload is not None
        else {}
    )
    paths_by_type = {
        path.path_type: path
        for path in (
            preloaded_paths.values()
            if preload is not None
            else db.scalars(
            select(LearningPath).where(
                LearningPath.user_id == user_id,
                LearningPath.course_id == course.id,
                LearningPath.content_version_id.in_(
                    tuple(visible_content_version_ids)
                ),
                LearningPath.course_path_binding_id.in_(
                    tuple(binding_ids_by_path_type.values())
                ),
                LearningPath.path_type.in_(available_paths),
                LearningPath.status == "active",
            )
        )
        )
        if path.content_version_id
        == (
            exam_408_content_version.id
            if path.path_type == "exam_408"
            and exam_408_content_version is not None
            else content_version.id
        )
        if (
            path.course_path_binding_id == binding_ids_by_path_type.get(path.path_type)
        )
        if path.current_stage_source_id is None
        or path.current_stage_source_id
        in path_stage_scopes.get(path.path_type, set())
    }
    selected_learning_goal = (
        learning_goal if learning_goal in available_paths else "beginner"
    )
    continue_target = _continue_target_for_path(paths_by_type.get(selected_learning_goal))
    next_preload = preload.lesson_next if preload is not None else load_lesson_next_preload(
        db, user_id, list(visible_content_version_ids), [course.id],
        list(binding_ids_by_path_type.values()),
    )
    actions = []
    for path_type in available_paths:
        version = exam_408_content_version if path_type == "exam_408" else content_version
        binding_id = binding_ids_by_path_type.get(path_type)
        if version is None or binding_id is None:
            continue
        action, _ = lesson_next_action(
            db, user_id=user_id, course_id=course.id, version_id=version.id,
            binding_id=binding_id, stage_source_ids=tuple(path_stage_scopes[path_type]),
            continue_target=_continue_target_for_path(paths_by_type.get(path_type)),
            preload=next_preload, path_type=path_type, version_label=version.label,
        )
        actions.append((path_type, action))
    next_action = preferred_next_action(actions, selected_learning_goal)
    return LearningOverviewRead(
        course_id=course.id,
        course_code=course.code,
        course_title=course.title,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        teacher_review_status="approved" if content_version.teacher_approved else "pending",
        exam_408_teacher_review_status=(
            ("approved" if exam_408_content_version.teacher_approved else "pending")
            if exam_408_content_version is not None else None
        ),
        access_mode=content_access_mode(content_version),
        learning_access_mode=(
            learning_access_mode
            or (
                "public"
                if content_access_mode(content_version) == "published"
                else "teacher_review_online"
            )
        ),
        available_paths=list(available_paths),
        selected_learning_goal=selected_learning_goal,
        continue_target=continue_target,
        next_action=next_action,
        chapters=chapters,
        stages=stages,
    )


@router.get("/learning/record", response_model=LearningRecordRead)
def read_learning_record(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> LearningRecordRead:
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
    )
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "course_not_found"},
        )
    record = load_learning_record(
        db,
        user_id=principal.user_id,
        course=course,
        content_version=published_version,
        course_path_binding_id=_require_navigation_binding_id(
            db,
            principal=principal,
            course_id=course_id,
            path_type="beginner",
            content_version_id=published_version.id,
        ),
        stage_source_ids=_beginner_stage_scope(request),
    )
    binding_id = _require_navigation_binding_id(
        db, principal=principal, course_id=course_id,
        path_type="beginner", content_version_id=published_version.id,
    )
    path = db.scalar(select(LearningPath).where(
        LearningPath.user_id == principal.user_id,
        LearningPath.course_id == course_id,
        LearningPath.content_version_id == published_version.id,
        LearningPath.course_path_binding_id == binding_id,
        LearningPath.path_type == "beginner", LearningPath.status == "active",
    ).limit(1))
    lesson_scopes = [
        ("beginner", published_version, binding_id, _beginner_stage_scope(request), path),
        ("final_review", published_version, binding_id,
         (*_final_review_stage_scope(request), *_final_review_anchor_scope(request)), None),
    ]
    exam_version = content_version_for_learning_path(
        db, principal.user_id, course_id=course_id, path_type="exam_408",
    )
    if exam_version is not None:
        exam_binding = _require_navigation_binding_id(
            db, principal=principal, course_id=course_id, path_type="exam_408",
            content_version_id=exam_version.id,
        )
        lesson_scopes.append(("exam_408", exam_version, exam_binding,
                              _exam_408_stage_scope(request, db, exam_version.id), None))
    lesson_preload = load_lesson_next_preload(
        db, principal.user_id, [scope[1].id for scope in lesson_scopes],
        [course_id], [scope[2] for scope in lesson_scopes],
    )
    current_paths = list(db.scalars(select(LearningPath).where(
        LearningPath.user_id == principal.user_id, LearningPath.course_id == course_id,
        LearningPath.course_path_binding_id.in_([scope[2] for scope in lesson_scopes]),
        LearningPath.status == "active",
    )))
    actions = []
    evidence = []
    for path_type, version, scope_binding, stages, _ in lesson_scopes:
        current_path = next((item for item in current_paths
            if item.path_type == path_type and item.content_version_id == version.id
            and item.course_path_binding_id == scope_binding), None)
        action, facts = lesson_next_action(
            db, user_id=principal.user_id, course_id=course_id,
            version_id=version.id, binding_id=scope_binding,
            stage_source_ids=stages, continue_target=_continue_target_for_path(current_path),
            path_type=path_type, version_label=version.label, preload=lesson_preload,
        )
        actions.append((path_type, action))
        evidence.extend(facts)
    next_action = preferred_next_action(actions, "beginner")
    return record.model_copy(update={"next_action": next_action, "lesson_practice": evidence})


@router.get("/learning/wrong-book", response_model=WrongBookListRead)
def read_wrong_book(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> WrongBookListRead:
    require_any_role(principal, "student")
    require_role_scope(principal, "student", "course", course_id)
    course = _require_active_course(db, course_id)
    _require_active_enrollment(db, principal.user_id, course_id)
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    active_bindings = {
        binding.path_type: binding
        for binding in db.scalars(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.status == "active",
                CoursePathContentBinding.path_type.in_(("course_current", "exam_408")),
            )
        )
    }
    rows = list(db.execute(
        select(WrongBookEntry, QuestionAttempt, StageAttempt, Question, ContentVersion)
        .join(QuestionAttempt, QuestionAttempt.id == WrongBookEntry.last_attempt_id)
        .join(StageAttempt, StageAttempt.id == QuestionAttempt.stage_attempt_id)
        .join(
            Question,
            and_(
                Question.content_version_id == WrongBookEntry.content_version_id,
                Question.source_id == WrongBookEntry.question_source_id,
            ),
        )
        .join(ContentVersion, ContentVersion.id == WrongBookEntry.content_version_id)
        .where(
            WrongBookEntry.user_id == principal.user_id,
            WrongBookEntry.course_id == course_id,
            QuestionAttempt.user_id == principal.user_id,
            QuestionAttempt.course_id == course_id,
            QuestionAttempt.content_version_id == WrongBookEntry.content_version_id,
            QuestionAttempt.question_source_id == WrongBookEntry.question_source_id,
            StageAttempt.user_id == principal.user_id,
            StageAttempt.course_id == course_id,
            StageAttempt.content_version_id == WrongBookEntry.content_version_id,
            StageAttempt.course_path_binding_id.is_not_distinct_from(
                WrongBookEntry.course_path_binding_id
            ),
        )
        .order_by(WrongBookEntry.updated_at.desc(), WrongBookEntry.id.desc())
    ).tuples())
    point_names = {
        (point.content_version_id, point.source_id): point.name
        for point in db.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id.in_(
                    {wrong.content_version_id for wrong, *_ in rows}
                ),
                KnowledgePoint.source_id.in_({
                    source_id
                    for wrong, *_ in rows
                    for source_id in wrong.knowledge_point_source_ids
                }),
            )
        )
    } if rows else {}
    items: list[WrongBookItemRead] = []
    for wrong, answer, stage, question, version in rows:
        if (
            stage.path_type == "final_review"
            and stage.blueprint_source_id != FINAL_REVIEW_V3_CHAPTER_BLUEPRINT_SOURCE_ID
            and stage.completed_at is None
        ):
            continue
        binding = active_bindings.get(
            "exam_408" if stage.path_type == "exam_408" else "course_current"
        )
        current = bool(
            binding is not None
            and binding.id == wrong.course_path_binding_id
            and binding.content_version_id == wrong.content_version_id
            and (
                stage.path_type == "exam_408"
                or course.current_content_version_id == wrong.content_version_id
            )
        )
        target_url = None
        if current:
            if stage.path_type == "final_review":
                target_url = f"/learn/final?{urlencode({'courseId': course_id})}"
            elif wrong.knowledge_point_source_ids:
                target_url = _student_recheck_assignment_target_url(
                    course_id=course_id,
                    stage_source_id=stage.stage_source_id,
                    knowledge_point_source_id=wrong.knowledge_point_source_ids[0],
                ) + f"&{urlencode({'pathType': stage.path_type})}"
            else:
                target_url = (
                    f"/learn/stages/{stage.stage_source_id}?"
                    f"{urlencode({'courseId': course_id, 'pathType': stage.path_type})}"
                )
        items.append(
            WrongBookItemRead(
                entry_id=wrong.id,
                question_source_id=wrong.question_source_id,
                path_type=stage.path_type,
                chapter=question.chapter,
                question_type=question.question_type,
                knowledge_point_source_ids=wrong.knowledge_point_source_ids,
                knowledge_point_names=[
                    point_names.get((wrong.content_version_id, source_id), source_id)
                    for source_id in wrong.knowledge_point_source_ids
                ],
                prompt=question.prompt,
                options=question.options,
                response=answer.response,
                standard_answer=question.standard_answer,
                explanation=question.explanation,
                error_count=wrong.error_count,
                status=wrong.status,
                last_error_reason=wrong.last_error_reason,
                content_version_label=version.label,
                content_version_is_current=current,
                target_url=target_url,
            )
        )
    return WrongBookListRead(course_id=course_id, items=items)


@router.get("/learning/review-schedules", response_model=LearningReviewScheduleListRead)
def read_learning_review_schedules(
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    course_id: str | None = None,
) -> LearningReviewScheduleListRead:
    if course_id is not None:
        acquire_learning_path_authority_lock(
            db,
            course_id=course_id,
            path_type="course_current",
        )
        published_version = _require_navigation_authority(
            db,
            principal=principal,
            request=request,
            course_id=course_id,
        )
        course = db.get(Course, course_id)
        if course is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "course_not_found"},
            )
        return load_due_review_schedules(
            db,
            user_id=principal.user_id,
            course=course,
            content_version=published_version,
            course_path_binding_id=_require_navigation_binding_id(
                db,
                principal=principal,
                course_id=course_id,
                path_type="beginner",
                content_version_id=published_version.id,
            ),
            stage_source_ids=_beginner_stage_scope(request),
        )
    require_any_role(principal, "student")
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    beginner_stage_source_ids = _beginner_stage_scope(request)
    courses = _list_student_active_courses(db, principal)
    content_versions: dict[str, ContentVersion] = {}
    course_path_binding_ids: dict[str, str] = {}
    for course in courses:
        acquire_learning_path_authority_lock(
            db,
            course_id=course.id,
            path_type="course_current",
        )
        content_version = content_version_for_learning_path(
            db,
            principal.user_id,
            course_id=course.id,
            path_type="beginner",
        )
        authority = resolve_course_current_authority(
            db,
            user_id=principal.user_id,
            course_id=course.id,
            path_type="beginner",
        )
        if (
            content_version is None
            or authority is None
            or authority.content_version_id != content_version.id
        ):
            continue
        content_versions[course.id] = content_version
        course_path_binding_ids[course.id] = authority.binding_id
    return load_due_review_schedules_for_courses(
        db,
        user_id=principal.user_id,
        courses=courses,
        content_versions=content_versions,
        course_path_binding_ids=course_path_binding_ids,
        stage_source_ids=beginner_stage_source_ids,
    )


@router.get("/learning/history", response_model=LearningHistoryRead)
def read_learning_history(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> LearningHistoryRead:
    require_any_role(principal, "student")
    require_role_scope(principal, "student", "course", course_id)
    _require_active_course(db, course_id)
    _require_active_enrollment(db, principal.user_id, course_id)
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "course_not_found"},
        )
    current_content_version = (
        db.get(ContentVersion, course.current_content_version_id)
        if course.current_content_version_id is not None
        else None
    )
    return load_learning_history(
        db,
        user_id=principal.user_id,
        course=course,
        current_content_version=current_content_version,
    )


def _configured_school_bank(request: Request, course_id: str) -> SchoolFinalBank:
    settings = request.app.state.settings
    preview = (settings.school_final_local_bank_enabled
               and settings.environment in {"development", "test"})
    released = settings.school_final_bank_enabled
    if not preview and not released:
        raise HTTPException(404, detail={"code": "school_final_local_bank_disabled"})
    try:
        bank = load_school_final_bank()
        load_legacy_source_corrections(bank)
    except (SchoolFinalBankError, OSError, ValueError) as error:
        raise HTTPException(503, detail={"code": "school_final_bank_unavailable"}) from error
    if released:
        if (
            settings.school_final_bank_sha256 != SCHOOL_FINAL_SHA256
            or not settings.school_final_course_id
        ):
            raise HTTPException(503, detail={"code": "school_final_release_binding_invalid"})
        # Runtime binding is external to the immutable, source-audited bank bytes.
        bank = bank.model_copy(update={"course_id": settings.school_final_course_id})
    if course_id != bank.course_id:
        raise HTTPException(404, detail={"code": "school_final_course_not_found"})
    return bank


def _require_local_school_bank(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    course_id: str,
) -> SchoolFinalBank:
    bank = _configured_school_bank(request, course_id)
    # Course-wide reading authority only; never resolve/select from the quarantined
    # legacy final pool or grant access to a different course's material.
    _require_navigation_authority(
        db, principal=principal, request=request, course_id=course_id, path_type="beginner"
    )
    return bank


@router.get("/learning/school-final-bank", response_model=SchoolFinalLocalCatalog)
def read_local_school_bank(
    course_id: str, db: DbSession, principal: CurrentPrincipal, request: Request,
) -> SchoolFinalLocalCatalog:
    return local_bank_catalog(
        _require_local_school_bank(db, principal=principal, request=request, course_id=course_id)
    )


@router.post("/learning/school-final-bank/select", response_model=SchoolFinalLocalSelection)
def select_local_school_bank(
    payload: SchoolFinalLocalRequest, db: DbSession,
    principal: CurrentPrincipal, request: Request,
) -> SchoolFinalLocalSelection:
    _require_local_school_bank(
        db, principal=principal, request=request, course_id=payload.course_id
    )
    try:
        result = select_school_final_questions(
            mode=payload.mode, question_count=payload.question_count,
            random_seed=payload.random_seed, chapter_order=payload.chapter_order,
            topic_ids=payload.topic_ids, exclude_ids=payload.exclude_ids,
        )
    except SchoolFinalBankError as error:
        raise HTTPException(
            409, detail={"code": error.code, "available": error.available}
        ) from error
    return SchoolFinalLocalSelection(
        bank_id=result.bank_id, bank_sha256=SCHOOL_FINAL_SHA256,
        algorithm_version=SCHOOL_FINAL_ALGORITHM, mode=payload.mode,
        random_seed=payload.random_seed,
        available=result.available, questions=result.questions,
    )


@router.get("/learning/school-final-bank/progress", response_model=PracticeProgress)
def read_local_school_progress(
    db: DbSession, principal: CurrentPrincipal, request: Request,
    scope: Annotated[PracticeScope, Depends()],
) -> PracticeProgress:
    bank = _require_local_school_bank(
        db, principal=principal, request=request, course_id=scope.course_id
    )
    return read_progress(db, principal.user_id, scope, bank)


@router.put("/learning/school-final-bank/progress", response_model=PracticeProgress)
def save_local_school_progress(
    payload: PracticeSave, db: DbSession, principal: CurrentPrincipal, request: Request,
) -> PracticeProgress:
    bank = _require_local_school_bank(
        db, principal=principal, request=request, course_id=payload.course_id
    )
    _require_course_current_write_authority(
        db, principal=principal, request=request, course_id=payload.course_id,
        path_type="beginner", review_qa_event_type="school_final_practice_saved",
    )
    return save_progress(db, principal.user_id, payload, bank)


@router.get("/learning/school-final-bank/topic-progress", response_model=TopicProgress)
def read_school_topic_progress(
    db: DbSession, principal: CurrentPrincipal, request: Request,
    scope: Annotated[TopicProgressScope, Depends()],
) -> TopicProgress:
    if not request.app.state.settings.school_final_topic_progress_enabled:
        raise HTTPException(404, detail={"code": "school_final_topic_progress_disabled"})
    bank = _require_local_school_bank(
        db, principal=principal, request=request, course_id=scope.course_id
    )
    return read_topic_progress(db, principal.user_id, scope, bank)


@router.put("/learning/school-final-bank/topic-progress", response_model=TopicProgress)
def save_school_topic_progress(
    payload: TopicProgressSave, db: DbSession, principal: CurrentPrincipal, request: Request,
) -> TopicProgress:
    if not request.app.state.settings.school_final_topic_progress_enabled:
        raise HTTPException(404, detail={"code": "school_final_topic_progress_disabled"})
    bank = _require_local_school_bank(
        db, principal=principal, request=request, course_id=payload.course_id
    )
    _require_course_current_write_authority(
        db, principal=principal, request=request, course_id=payload.course_id,
        path_type="beginner", review_qa_event_type="school_final_topic_completion_saved",
    )
    return save_topic_progress(db, principal.user_id, payload, bank)


@router.get(
    "/learning/final-review",
    response_model=FinalReviewLegacyRead | FinalReviewV3Read,
)
def read_final_review(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> FinalReviewLegacyRead | FinalReviewV3Read:
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
        path_type="final_review",
    )
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "course_not_found"},
        )
    course_path_binding_id = _require_navigation_binding_id(
        db,
        principal=principal,
        course_id=course_id,
        path_type="final_review",
        content_version_id=published_version.id,
    )
    try:
        review = load_final_review(
            db,
            user_id=principal.user_id,
            course=course,
            content_version=published_version,
            course_path_binding_id=course_path_binding_id,
            stage_source_ids=_final_review_stage_scope(request),
            anchor_stage_source_ids=_final_review_anchor_scope(request),
            validate_v3_attempt=lambda stage_attempt: (
                _validated_final_review_v3_snapshot(
                    db,
                    request,
                    stage_attempt=stage_attempt,
                )
            ),
        )
        candidates_by_chapter = _final_review_candidates_by_chapter(
            db,
            request,
            content_version_id=published_version.id,
        )
        chapter_rows = {
            int(chapter_order): chapter
            for chapter_order, chapter in db.execute(
                select(KnowledgePoint.chapter_order, KnowledgePoint.chapter)
                .where(
                    KnowledgePoint.content_version_id == published_version.id,
                    KnowledgePoint.review_status == "approved",
                    KnowledgePoint.chapter_order.is_not(None),
                )
                .distinct()
            ).tuples()
            if chapter_order is not None
        }
        practice_chapters = []
        is_v3 = review.algorithm_version == FINAL_REVIEW_V3_ALGORITHM_VERSION
        prior_correct_by_chapter = (
            _final_review_v3_prior_correct_source_ids_by_chapter(
                db,
                user_id=principal.user_id,
                course_id=course.id,
                content_version_id=published_version.id,
                course_path_binding_id=course_path_binding_id,
            )
            if is_v3
            else {}
        )
        for chapter_order in sorted(chapter_rows):
            candidates = candidates_by_chapter.get(chapter_order, [])
            if is_v3:
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.source_id
                    not in prior_correct_by_chapter.get(chapter_order, set())
                ]
                available_count = question_candidate_capacity(candidates)
                review_band_counts = final_review_v3_chapter_band_capacities(
                    candidates
                )
                practice_chapters.append(
                    FinalReviewChapterPracticeRead(
                        chapter_order=chapter_order,
                        chapter=chapter_rows[chapter_order],
                        available_question_count=available_count,
                        review_band_counts=review_band_counts,
                        available=(
                            available_count >= 20
                            and min(review_band_counts.values()) >= 3
                        ),
                    )
                )
                continue
            available_count = question_candidate_capacity(candidates)
            difficulty_counts = {
                difficulty: sum(
                    candidate.difficulty == difficulty for candidate in candidates
                )
                for difficulty in ("基础", "核心", "进阶")
            }
            practice_chapters.append(
                FinalReviewChapterPracticeRead(
                    chapter_order=chapter_order,
                    chapter=chapter_rows[chapter_order],
                    available_question_count=available_count,
                    difficulty_counts=difficulty_counts,
                    available=(
                        available_count >= 20
                        and all(difficulty_counts.values())
                    ),
                )
            )
        response_data = review.model_copy(
            update={"practice_chapters": practice_chapters}
        ).model_dump()
        if is_v3:
            return FinalReviewV3Read.model_validate(response_data)
        return FinalReviewLegacyRead.model_validate(response_data)
    except FinalReviewScopeError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "final_review_diagnosis_scope_incomplete",
                "required_chapters": error.required_chapters,
                "available_chapters": error.available_chapters,
            },
        ) from error
    except FinalReviewV3GovernanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": str(error)},
        ) from error
    except FinalReviewEvidenceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": str(error)},
        ) from error


@router.get("/learning/exam-408", response_model=Exam408Read)
def read_exam_408(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> Exam408Read:
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
        path_type="exam_408",
    )
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "course_not_found"},
        )
    try:
        workspace = load_exam_408(
            db,
            course=course,
            content_version=published_version,
            stage_source_ids=_exam_408_stage_scope(
                request,
                db,
                published_version.id,
            ),
        )
        return workspace.model_copy(update={
            "course_path_binding_id": _require_navigation_binding_id(
                db, principal=principal, course_id=course_id,
                path_type="exam_408", content_version_id=published_version.id,
            ),
        })
    except Exam408Unavailable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "exam_408_unavailable"},
        ) from None
    except Exam408ScopeIncomplete as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "exam_408_scope_incomplete",
                "required_stages": error.required_stages,
                "available_stages": error.available_stages,
            },
        ) from error


@router.get(
    "/learning/stages/{stage_source_id}/roadmap",
    response_model=StageRoadmapRead,
)
def read_stage_roadmap(
    stage_source_id: str,
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
) -> StageRoadmapRead:
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
        path_type=path_type,
    )
    try:
        return load_stage_roadmap(
            db,
            user_id=principal.user_id,
            course_id=course_id,
            content_version_id=published_version.id,
            course_path_binding_id=_require_navigation_binding_id(
                db,
                principal=principal,
                course_id=course_id,
                path_type=path_type,
                content_version_id=published_version.id,
            ),
            stage_source_id=stage_source_id,
            stage_source_ids=_stage_scope_for_path(
                request,
                path_type,
                db,
                published_version.id,
            ),
            path_type=path_type,
        )
    except NavigationLookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": error.code, "stage_source_id": stage_source_id},
        ) from error
    except RoadmapBuildError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": error.code, "stage_source_id": stage_source_id},
        ) from error


@router.get(
    "/learning/knowledge-points/{point_source_id}",
    response_model=KnowledgePointNavigationRead,
)
def read_knowledge_point_navigation(
    point_source_id: str,
    course_id: str,
    stage_source_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner",
) -> KnowledgePointNavigationRead:
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
        path_type=path_type,
    )
    try:
        navigation_access_mode: Literal[
            "public", "teacher_review_online", "review_qa"
        ] | None = None
        if path_type != "exam_408":
            authority = resolve_course_current_authority(
                db,
                user_id=principal.user_id,
                course_id=course_id,
                path_type=path_type,
            )
            if authority is not None:
                navigation_access_mode = authority.access_mode
        navigation = load_knowledge_point_navigation(
            db,
            user_id=principal.user_id,
            course_id=course_id,
            content_version_id=published_version.id,
            course_path_binding_id=_require_navigation_binding_id(
                db,
                principal=principal,
                course_id=course_id,
                path_type=path_type,
                content_version_id=published_version.id,
            ),
            stage_source_id=stage_source_id,
            point_source_id=point_source_id,
            stage_source_ids=_stage_scope_for_path(
                request,
                path_type,
                db,
                published_version.id,
            ),
            include_exam_extension=path_type == "exam_408",
            path_type=path_type,
            access_mode_override=navigation_access_mode,
        )
        return navigation.model_copy(
            update={
                "teacher_review_status": (
                    "approved" if published_version.teacher_approved else "pending"
                )
            }
        )
    except NavigationLookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": error.code,
                "stage_source_id": stage_source_id,
                "point_source_id": point_source_id,
            },
        ) from error
    except RoadmapBuildError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": error.code, "stage_source_id": stage_source_id},
        ) from error


@router.get(
    "/learning/knowledge-points/{point_source_id}/assets/{asset_source_id}",
    response_class=FileResponse,
)
def read_knowledge_point_asset(
    point_source_id: str,
    asset_source_id: str,
    course_id: str,
    stage_source_id: str,
    path_type: Literal["beginner", "final_review", "exam_408"],
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    content_version_id: str | None = None,
) -> FileResponse:
    content_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=course_id,
        path_type=path_type,
    )
    if content_version_id is not None and content_version_id != content_version.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    try:
        validate_position_target(
            db,
            content_version_id=content_version.id,
            stage_source_id=stage_source_id,
            point_source_id=point_source_id,
            stage_source_ids=_stage_scope_for_path(
                request,
                path_type,
                db,
                content_version.id,
            ),
        )
    except NavigationLookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "knowledge_point_asset_not_found"},
        ) from None
    asset = db.scalar(
        select(ContentAsset).where(
            ContentAsset.content_version_id == content_version.id,
            ContentAsset.source_id == asset_source_id,
            ContentAsset.asset_scope == "knowledge_point",
            ContentAsset.knowledge_point_source_id == point_source_id,
            ContentAsset.review_status == "approved",
        )
    )
    asset_file = (
        _resolve_content_asset_file(
            _content_asset_root_for_version(request, content_version),
            asset.primary_relative_path,
        )
        if asset is not None
        else None
    )
    media_type = _verified_asset_media_type(asset_file) if asset_file else None
    expected_sha256 = str(asset.hash_manifest or "").strip() if asset else ""
    if (
        asset_file is None
        or media_type is None
        or len(expected_sha256) != 64
        or any(character not in "0123456789abcdef" for character in expected_sha256)
        or _sha256_asset_file(asset_file) != expected_sha256
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "knowledge_point_asset_not_found"},
        )
    return FileResponse(
        asset_file,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{expected_sha256}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def _require_checkpoint_context(
    db: Session, principal: Principal, request: Request,
    context: CheckpointContext, *, write: bool,
    review_event_type: str = "checkpoint_attempted",
) -> KnowledgePointNavigationRead:
    navigation = read_knowledge_point_navigation(
        point_source_id=context.knowledge_point_source_id,
        course_id=context.course_id, stage_source_id=context.stage_source_id,
        path_type=context.path_type, db=db, principal=principal, request=request,
    )
    if (navigation.content_version_id != context.content_version_id
            or navigation.course_path_binding_id != context.course_path_binding_id):
        raise HTTPException(409, detail={"code": "content_generation_changed"})
    if write:
        if context.path_type == "exam_408":
            version = db.get(ContentVersion, context.content_version_id)
            if version is None:
                raise HTTPException(409, detail={"code": "content_generation_changed"})
            _require_learning_writes_allowed(
                version,
                path_type=context.path_type,
            )
            try:
                require_exam_408_generation_binding(
                    db, course_id=context.course_id,
                    content_version_id=context.content_version_id,
                    binding_id=context.course_path_binding_id,
                )
            except ContentVersionAccessError as error:
                raise HTTPException(409, detail={"code": error.code}) from error
        else:
            binding = _require_course_current_write_authority(
                db, principal=principal, request=request, course_id=context.course_id,
                path_type=context.path_type, review_qa_event_type=review_event_type,
            )
            if (binding.id != context.course_path_binding_id
                    or binding.content_version_id != context.content_version_id):
                raise HTTPException(409, detail={"code": "content_generation_changed"})
    return navigation


@router.get("/learning/checkpoint-progress", response_model=CheckpointProgressRead)
def get_checkpoint_progress(
    db: DbSession, principal: CurrentPrincipal, request: Request,
    context: Annotated[CheckpointContext, Depends()],
) -> CheckpointProgressRead:
    _require_checkpoint_context(db, principal, request, context, write=False)
    return read_checkpoint_progress(db, principal.user_id, context)


@router.post("/learning/checkpoint-attempts", response_model=CheckpointAttemptRead)
def post_checkpoint_attempt(
    payload: CheckpointAttemptCreate,
    db: DbSession, principal: CurrentPrincipal, request: Request,
) -> CheckpointAttemptRead:
    navigation = _require_checkpoint_context(db, principal, request, payload, write=True)
    if payload.block_source_id not in {block.source_id for block in navigation.teaching_blocks}:
        raise HTTPException(404, detail={"code": "checkpoint_not_found"})
    block = db.scalar(select(TeachingContentBlock).where(
        TeachingContentBlock.content_version_id == payload.content_version_id,
        TeachingContentBlock.source_id == payload.block_source_id,
        TeachingContentBlock.review_status == "approved",
    ))
    if block is None:
        raise HTTPException(404, detail={"code": "checkpoint_not_found"})
    return submit_checkpoint(db, principal.user_id, payload, block)


@router.post("/learning/content-feedback", response_model=ContentFeedbackRead)
def post_content_feedback(
    payload: ContentFeedbackCreate,
    db: DbSession, principal: CurrentPrincipal, request: Request,
) -> ContentFeedbackRead:
    navigation = _require_checkpoint_context(
        db, principal, request, payload, write=True, review_event_type="content_feedback_submitted",
    )
    if (payload.block_source_id is not None
            and payload.block_source_id not in {
                block.source_id for block in navigation.teaching_blocks
            }):
        raise HTTPException(404, detail={"code": "feedback_location_not_found"})
    if not payload.message.strip():
        raise HTTPException(422, detail={"code": "feedback_message_required"})
    event = append_feedback_event(
        db, user_id=principal.user_id, event_type="content_feedback_submitted",
        client_event_id=payload.client_event_id, snapshot=payload.model_dump(mode="json"),
    )
    return feedback_view(event)


@router.get("/learning/content-feedback", response_model=ContentFeedbackList)
def get_my_content_feedback(
    db: DbSession, principal: CurrentPrincipal, request: Request,
    context: Annotated[CheckpointContext, Depends()], cursor: str | None = None,
    include_history: bool = False,
) -> ContentFeedbackList:
    _require_checkpoint_context(db, principal, request, context, write=False)
    return feedback_list(db, context.course_id, cursor, user_id=principal.user_id,
                         context=context, include_history=include_history)


@router.get("/teacher/content-feedback", response_model=ContentFeedbackList)
def get_teacher_content_feedback(
    course_id: str, db: DbSession, principal: CurrentPrincipal, request: Request,
    cursor: str | None = None,
) -> ContentFeedbackList:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    if _class_teacher_without_course_review(principal, request):
        return ContentFeedbackList(items=[], next_cursor=None)
    _require_active_course(db, course_id)
    return feedback_list(db, course_id, cursor, include_correction_versions=True)


@router.get("/teacher/lesson-practice-metrics", response_model=PracticeMetricsRead)
def get_teacher_practice_metrics(
    course_id: str, db: DbSession, principal: CurrentPrincipal,
) -> PracticeMetricsRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    _require_active_course(db, course_id)
    return lesson_practice_metrics(db, course_id)


@router.post("/teacher/content-feedback/{feedback_id}/resolve", response_model=ContentFeedbackRead)
def resolve_content_feedback(
    feedback_id: str, payload: ContentFeedbackResolve,
    course_id: str, db: DbSession, principal: CurrentPrincipal, request: Request,
) -> ContentFeedbackRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    if _class_teacher_without_course_review(principal, request):
        raise HTTPException(403, detail={"code": "course_review_scope_required"})
    _require_active_course(db, course_id)
    _lock_teacher_course_current_write_scope(db, principal=principal, course_id=course_id)
    event = db.scalar(select(LearningEvent).where(
        LearningEvent.id == feedback_id, LearningEvent.event_type == "content_feedback_submitted",
        LearningEvent.payload["course_id"].as_string() == course_id,
    ).with_for_update())
    if event is None:
        raise HTTPException(404, detail={"code": "content_feedback_not_found"})
    if not payload.note.strip():
        raise HTTPException(422, detail={"code": "feedback_note_required"})
    if payload.action != "corrected" and payload.corrected_content_version_id is not None:
        raise HTTPException(422, detail={"code": "feedback_correction_version_unexpected"})
    snapshot = {**payload.model_dump(mode="json"), "course_id": course_id,
                "feedback_id": event.id, "content_version_id": event.payload["content_version_id"]}
    existing = db.scalar(select(LearningEvent).where(
        LearningEvent.user_id == principal.user_id,
        LearningEvent.client_event_id == payload.client_event_id,
    ))
    if existing:
        if (existing.event_type != "content_feedback_resolved"
                or existing.payload.get("request") != snapshot):
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        return feedback_view(event, existing)
    proof: dict[str, object] = {}
    if payload.action == "corrected":
        acquire_learning_path_authority_lock(
            db, course_id=course_id,
            path_type="exam_408" if event.payload["path_type"] == "exam_408" else "course_current",
        )
        version = (db.get(ContentVersion, payload.corrected_content_version_id)
                   if payload.corrected_content_version_id else None)
        correction_binding = db.scalar(select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.content_version_id == payload.corrected_content_version_id,
            CoursePathContentBinding.status == "active",
            CoursePathContentBinding.path_type == (
                "exam_408" if event.payload["path_type"] == "exam_408" else "course_current"
            ),
        ).limit(1))
        if (version is None or version.status != "published" or correction_binding is None
                or version.id == event.payload["content_version_id"]):
            raise HTTPException(409, detail={"code": "feedback_correction_version_required"})
        course = db.get(Course, course_id)
        if (correction_binding.path_type == "course_current"
                and (course is None or course.current_content_version_id != version.id)):
            raise HTTPException(409, detail={"code": "feedback_correction_version_required"})
        published_at = version.published_at
        submitted_at = event.occurred_at
        published_utc = (published_at.replace(tzinfo=UTC) if published_at.tzinfo is None
                         else published_at.astimezone(UTC)) if published_at else None
        submitted_utc = (submitted_at.replace(tzinfo=UTC) if submitted_at.tzinfo is None
                         else submitted_at.astimezone(UTC))
        if published_utc is None or published_utc <= submitted_utc:
            raise HTTPException(409, detail={"code": "feedback_correction_version_required"})
        location = event.payload.get("block_source_id")
        old_signature = feedback_location_signature(
            db, event.payload["content_version_id"],
            event.payload["knowledge_point_source_id"], location,
        )
        new_signature = feedback_location_signature(
            db, version.id, event.payload["knowledge_point_source_id"], location,
        )
        if old_signature is None or new_signature is None or old_signature == new_signature:
            raise HTTPException(409, detail={"code": "feedback_correction_location_unchanged"})
        proof = {"old_location_sha256": old_signature, "new_location_sha256": new_signature,
                 "publication_binding_id": correction_binding.id}
    decision = append_feedback_event(
        db, user_id=principal.user_id, event_type="content_feedback_resolved",
        client_event_id=payload.client_event_id,
        snapshot={**snapshot, **proof, "request": snapshot},
    )
    return feedback_view(event, decision)


@router.put("/learning/position", response_model=LearningPositionRead)
def update_learning_position(
    payload: LearningPositionUpdate,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> LearningPositionRead:
    current_path_binding_id: str | None = None
    if payload.path_type != "exam_408":
        require_any_role(principal, "student")
        require_role_scope(principal, "student", "course", payload.course_id)
        _require_active_course(db, payload.course_id)
        _require_active_enrollment(db, principal.user_id, payload.course_id)
        _lock_and_revalidate_learning_authority(
            db,
            principal=principal,
            settings=request.app.state.settings,
        )
        binding = _require_course_current_write_authority(
            db,
            principal=principal,
            request=request,
            course_id=payload.course_id,
            path_type=payload.path_type,
            review_qa_event_type="position_updated",
        )
        if (
            binding.content_version_id != payload.content_version_id
            or (
                payload.course_path_binding_id is not None
                and payload.course_path_binding_id != binding.id
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_generation_changed"},
            )
        current_path_binding_id = binding.id
    published_version = _require_navigation_authority(
        db,
        principal=principal,
        request=request,
        course_id=payload.course_id,
        path_type=payload.path_type,
    )
    if published_version.id != payload.content_version_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": (
                    "exam_408_content_binding_unavailable"
                    if payload.path_type == "exam_408"
                    else "content_generation_changed"
                )
            },
        )
    if payload.path_type == "exam_408":
        _require_learning_writes_allowed(
            published_version,
            path_type=payload.path_type,
        )
        if payload.course_path_binding_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_generation_changed"},
            )
        try:
            current_path_binding_id = require_exam_408_generation_binding(
                db,
                course_id=payload.course_id,
                content_version_id=payload.content_version_id,
                binding_id=payload.course_path_binding_id,
            )
        except ContentVersionAccessError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": error.code},
            ) from error

    request_snapshot = payload.model_dump(mode="json", exclude_none=True)
    event_query = select(LearningEvent).where(
        LearningEvent.user_id == principal.user_id,
        LearningEvent.client_event_id == payload.client_event_id,
    )

    def replay_position_event(
        existing_event: LearningEvent,
    ) -> LearningPositionRead:
        if current_path_binding_id is not None:
            stored_binding_id = existing_event.payload.get("generation_binding_id")
            saved_result = existing_event.payload.get("result")
            saved_path_id = (
                saved_result.get("path_id") if isinstance(saved_result, dict) else None
            )
            saved_path = (
                db.get(LearningPath, saved_path_id)
                if isinstance(saved_path_id, str)
                else None
            )
            if (
                stored_binding_id != current_path_binding_id
                and (
                    saved_path is None
                    or saved_path.course_path_binding_id != current_path_binding_id
                )
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "content_generation_changed"},
                )
        if (
            existing_event.event_type != "learning_position_updated"
            or existing_event.payload.get("request") != request_snapshot
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "client_event_id_conflict"},
            )
        saved_result = existing_event.payload.get("result")
        if not isinstance(saved_result, dict):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "learning_position_not_replayable"},
            )
        return LearningPositionRead.model_validate(saved_result)

    existing_event = db.scalar(event_query)
    if existing_event is not None:
        return replay_position_event(existing_event)

    try:
        ordered_stage_source_ids = validate_position_target(
            db,
            content_version_id=published_version.id,
            stage_source_id=payload.stage_source_id,
            point_source_id=payload.knowledge_point_source_id,
            stage_source_ids=_stage_scope_for_path(
                request,
                payload.path_type,
                db,
                published_version.id,
            ),
        )
    except NavigationLookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": error.code,
                "stage_source_id": payload.stage_source_id,
                "point_source_id": payload.knowledge_point_source_id,
            },
        ) from error

    learning_path_query = select(LearningPath).where(
        LearningPath.user_id == principal.user_id,
        LearningPath.course_id == payload.course_id,
        LearningPath.content_version_id == published_version.id,
        LearningPath.course_path_binding_id == current_path_binding_id,
        LearningPath.path_type == payload.path_type,
    )
    learning_path = db.scalar(
        learning_path_query
        .with_for_update()
    )
    if learning_path is None:
        candidate = LearningPath(
            user_id=principal.user_id,
            course_id=payload.course_id,
            content_version_id=published_version.id,
            course_path_binding_id=current_path_binding_id,
            path_type=payload.path_type,
        )
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
            learning_path = candidate
        except IntegrityError:
            learning_path = db.scalar(learning_path_query.with_for_update())
            if learning_path is None:
                raise

    # The path-row lock serializes the common same-path retry race. Re-check
    # the globally unique client event after acquiring it so the second request
    # replays the committed first result instead of attempting a duplicate row.
    existing_event = db.scalar(event_query)
    if existing_event is not None:
        return replay_position_event(existing_event)

    def position_event_order(value: str) -> tuple[str, int] | None:
        parts = value.split(":")
        if len(parts) != 3 or parts[0] != "position":
            return None
        try:
            session_id = str(UUID(parts[1]))
            sequence = int(parts[2])
        except (ValueError, TypeError):
            return None
        if session_id != parts[1] or sequence < 1:
            return None
        return session_id, sequence

    incoming_order = position_event_order(payload.client_event_id)
    stored_event_id = str(learning_path.last_position.get("client_event_id") or "")
    stored_order = position_event_order(stored_event_id)
    stale_position = stored_order is not None and (
        incoming_order is None
        or (
            incoming_order[0] == stored_order[0]
            and incoming_order[1] <= stored_order[1]
        )
    )

    def record_position_event() -> LearningPositionRead:
        target_url = (
            f"/learn/points/{payload.knowledge_point_source_id}"
            f"?courseId={payload.course_id}&stageId={payload.stage_source_id}"
        )
        if payload.path_type == "final_review":
            target_url = f"{target_url}&pathType=final_review"
        elif payload.path_type == "exam_408":
            target_url = f"{target_url}&pathType=exam_408"
        if not stale_position:
            learning_path.current_stage_source_id = payload.stage_source_id
            learning_path.current_knowledge_point_source_id = (
                payload.knowledge_point_source_id
            )
            learning_path.ordered_stage_source_ids = list(
                ordered_stage_source_ids
            )
            learning_path.target = payload.knowledge_point_source_id
            learning_path.last_position = {
                "url": target_url,
                **(
                    {"client_event_id": payload.client_event_id}
                    if incoming_order is not None
                    else {}
                ),
            }
        else:
            target_url = str(
                learning_path.last_position.get("url") or target_url
            )

        response_stage_source_id = (
            learning_path.current_stage_source_id or payload.stage_source_id
        )
        response_point_source_id = (
            learning_path.current_knowledge_point_source_id
            or payload.knowledge_point_source_id
        )
        event = LearningEvent(
            session_id=None,
            user_id=principal.user_id,
            event_type="learning_position_updated",
            client_event_id=payload.client_event_id,
            payload={},
        )
        db.add(event)
        db.flush()
        response = LearningPositionRead(
            path_id=learning_path.id,
            event_id=event.id,
            path_type=learning_path.path_type,
            stage_source_id=response_stage_source_id,
            knowledge_point_source_id=response_point_source_id,
            target_url=target_url,
            algorithm_version=learning_path.algorithm_version,
        )
        event.payload = {
            "request": request_snapshot,
            "result": response.model_dump(mode="json"),
            "generation_binding_id": current_path_binding_id,
        }
        db.flush()
        return response

    try:
        with db.begin_nested():
            response = record_position_event()
    except IntegrityError:
        # A duplicate on another path row is not serialized by the path lock.
        # The savepoint restores any tentative path mutation before replaying
        # the winning globally unique client event.
        concurrent_event = db.scalar(event_query)
        if concurrent_event is None:
            raise
        return replay_position_event(concurrent_event)
    return response


@router.post("/learning/sessions", response_model=SessionRead, status_code=status.HTTP_201_CREATED)
def create_learning_session(
    payload: SessionCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    response: Response,
) -> LearningSession:
    require_any_role(principal, "student")
    require_role_scope(principal, "student", "course", payload.course_id)
    _require_user_reference(db, principal.user_id)
    _require_active_course(db, payload.course_id)
    _require_active_enrollment(db, principal.user_id, payload.course_id)
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    learning_path: LearningPath | None = None
    if payload.learning_path_id is not None:
        learning_path = _require_learning_path_scope(
            db,
            path_id=payload.learning_path_id,
            user_id=principal.user_id,
            course_id=payload.course_id,
        )
    path_type = learning_path.path_type if learning_path is not None else "beginner"
    if (
        learning_path is None
        and (
            payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
            or (
                payload.stage_source_id is not None
                and payload.stage_source_id.startswith(
                    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
                )
            )
        )
    ):
        path_type = "final_review"
    current_path_binding: CoursePathContentBinding | None = None
    if path_type == "exam_408":
        acquire_learning_path_authority_lock(
            db,
            course_id=payload.course_id,
            path_type="exam_408",
        )
        current_path_binding = db.scalar(
            select(CoursePathContentBinding)
            .where(
                CoursePathContentBinding.course_id == payload.course_id,
                CoursePathContentBinding.path_type == "exam_408",
                CoursePathContentBinding.status == "active",
            )
                .limit(1)
        )
    else:
        current_path_binding = _require_course_current_write_authority(
            db,
            principal=principal,
            request=request,
            course_id=payload.course_id,
            path_type=type_cast(Literal["beginner", "final_review"], path_type),
            review_qa_event_type="session_started",
        )
    if (
        learning_path is not None
        and (
            learning_path.course_path_binding_id
            != (current_path_binding.id if current_path_binding is not None else None)
            or learning_path.content_version_id != payload.content_version_id
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "content_generation_changed"},
        )
    current_path_version = content_version_for_learning_path(
        db,
        principal.user_id,
        course_id=payload.course_id,
        path_type=path_type,
    )
    if current_path_version is None:
        code = (
            "exam_408_content_binding_unavailable"
            if path_type == "exam_408"
            else "content_version_not_published"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": code},
        )
    if current_path_version.id != payload.content_version_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": (
                    "exam_408_content_binding_unavailable"
                    if path_type == "exam_408"
                    else "content_generation_changed"
                )
            },
        )
    if (
        path_type == "exam_408"
        and (
            current_path_binding is None
            or current_path_binding.content_version_id
            != payload.content_version_id
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "exam_408_content_binding_unavailable"},
        )
    if path_type == "exam_408":
        _require_learning_writes_allowed(
            current_path_version,
            path_type=path_type,
        )
    _lock_learning_evidence_scope(
        db,
        user_id=principal.user_id,
        course_id=payload.course_id,
    )
    if payload.stage_source_id is not None:
        if payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
            _final_review_chapter_orders(
                db,
                request,
                content_version_id=payload.content_version_id,
            )
        elif payload.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX):
            chapter_order = _final_review_chapter_order_from_stage_source_id(
                payload.stage_source_id
            )
            chapter_exists = db.scalar(
                select(KnowledgePoint.id).where(
                    KnowledgePoint.content_version_id == payload.content_version_id,
                    KnowledgePoint.review_status == "approved",
                    KnowledgePoint.chapter_order == chapter_order,
                ).limit(1)
            )
            if chapter_exists is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "final_review_chapter_not_found"},
                )
        else:
            _require_learning_stage(
                db,
                payload.content_version_id,
                payload.stage_source_id,
            )
            if payload.stage_source_id not in _stage_scope_for_path(
                request,
                path_type,
                db,
                payload.content_version_id,
            ):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "stage_not_found"},
                )
    existing_session = db.scalar(
        select(LearningSession)
        .where(
            LearningSession.user_id == principal.user_id,
            LearningSession.course_id == payload.course_id,
            LearningSession.content_version_id == payload.content_version_id,
            LearningSession.learning_path_id == payload.learning_path_id,
            LearningSession.stage_source_id == payload.stage_source_id,
            LearningSession.course_path_binding_id
            == (
                current_path_binding.id
                if current_path_binding is not None
                else None
            ),
            LearningSession.status == "active",
        )
        .order_by(LearningSession.started_at, LearningSession.id)
        .limit(1)
    )
    if existing_session is not None:
        response.status_code = status.HTTP_200_OK
        return existing_session
    record_data = payload.model_dump()
    record_data["course_path_binding_id"] = (
        current_path_binding.id if current_path_binding is not None else None
    )
    if payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        record_data["current_chapter"] = "全课程期末诊断"
    record = LearningSession(user_id=principal.user_id, **record_data)
    db.add(record)
    db.flush()
    db.add(
        LearningEvent(
            session_id=record.id,
            user_id=record.user_id,
            event_type="session_started",
            payload={
                "course_id": record.course_id,
                "content_version_id": record.content_version_id,
                "course_path_binding_id": record.course_path_binding_id,
                "stage_source_id": record.stage_source_id,
            },
        )
    )
    return record


@router.post(
    "/learning/sessions/{session_id}/attempts",
    response_model=AttemptRead,
    status_code=status.HTTP_201_CREATED,
)
def record_attempt(
    session_id: str,
    payload: AttemptCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> AttemptRead:
    require_any_role(principal, "student")
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
        missing_status_code=status.HTTP_404_NOT_FOUND,
        missing_detail="session not found",
        review_qa_event_type="question_attempt_recorded",
    )

    existing = _existing_attempt_by_event(
        db,
        user_id=principal.user_id,
        client_event_id=payload.client_event_id,
    )
    if existing is not None:
        if (
            existing.session_id != learning_session.id
            or existing.stage_attempt_id != payload.stage_attempt_id
            or existing.question_source_id != payload.question_source_id
            or existing.response != payload.response
            or existing.confidence != payload.confidence
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "client_event_id_conflict"},
            )
        if not existing.result_snapshot:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "legacy_attempt_not_replayable"},
            )
        existing_stage_attempt = _stage_attempt_for_learning_context(
            db,
            learning_session=learning_session,
            principal=principal,
            stage_attempt_id=payload.stage_attempt_id,
            lock=True,
        )
        if existing_stage_attempt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "stage_attempt_not_found"},
            )
        _require_valid_final_review_v3_snapshot(
            db,
            request,
            stage_attempt=existing_stage_attempt,
        )
        return AttemptRead.model_validate(existing.result_snapshot)

    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=payload.stage_attempt_id,
        lock=True,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    _require_valid_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    if stage_attempt.completed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_attempt_already_completed"},
        )
    if payload.question_source_id not in set(stage_attempt.question_source_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "question_not_assigned",
                "stage_attempt_id": stage_attempt.id,
            },
        )
    duplicate = _duplicate_attempt_by_stage_question(
        db,
        stage_attempt_id=stage_attempt.id,
        question_source_id=payload.question_source_id,
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "question_already_attempted"},
        )

    question, governance, mappings = _question_scoring_context(
        db,
        learning_session.content_version_id,
        payload.question_source_id,
    )
    knowledge_point_source_ids = [source_id for source_id, _, _ in mappings]
    normalized_eligibility = governance.auto_score_eligibility.strip().casefold()
    if normalized_eligibility == "rubric_assisted":
        settings = request.app.state.settings
        if settings.learning_notice_only:
            _require_current_pilot_consent(
                db, principal.user_id,
                settings.pilot_consent_version, settings.pilot_consent_policy_sha256,
            )
        rubric = _require_rubric(
            db,
            content_version_id=learning_session.content_version_id,
            question=question,
        )
        grade_input = _rubric_grade_input(
            question=question,
            governance=governance,
            rubric=rubric,
            response=payload.response,
        )
        # Persist the logical-call claim before releasing locks. Competing
        # requests see an in-progress claim; completed provider work survives
        # failures between grading and the final attempt transaction.
        interaction_id, claim_number, cached_grade = _claim_rubric_interaction(
            db, learning_session=learning_session, payload=payload,
            grade_input=grade_input, request=request,
        )
        db.rollback()
        provisional_grade = cached_grade
        if provisional_grade is None:
            try:
                provisional_grade = _request_rubric_grade(request, grade_input=grade_input)
            except HTTPException:
                _finish_rubric_interaction(
                    request, interaction_id=interaction_id, claim_number=claim_number, grade=None,
                )
                raise
            _finish_rubric_interaction(
                request, interaction_id=interaction_id, claim_number=claim_number,
                grade=provisional_grade,
            )
        db.expire_all()
        revalidated = _revalidate_rubric_attempt_after_model(
            db,
            session_id=session_id,
            payload=payload,
            principal=principal,
            request=request,
            expected_grade_input=grade_input,
        )
        if isinstance(revalidated, AttemptRead):
            return revalidated
        learning_session = revalidated.learning_session
        stage_attempt = revalidated.stage_attempt
        question = revalidated.question
        governance = revalidated.governance
        mappings = revalidated.mappings
        rubric = revalidated.rubric
        knowledge_point_source_ids = [
            source_id for source_id, _, _ in mappings
        ]
        interaction = _completed_rubric_interaction(db, interaction_id, provisional_grade)
        accepted_score = float(provisional_grade.score)
        is_pending_teacher_review = provisional_grade.review_required
        correct = None if is_pending_teacher_review else accepted_score >= 0.6
        performance = None if is_pending_teacher_review else accepted_score
        scoring_method = (
            "model_pending_teacher"
            if is_pending_teacher_review
            else "model_auto_accepted"
        )
        scoring_version = RUBRIC_GRADING_PROMPT_VERSION
        scoring_evidence = {
            "authority": (
                "model_pending_teacher"
                if is_pending_teacher_review
                else "model_auto_accepted"
            ),
            "governance_id": governance.id,
            "rubric_id": rubric.id,
            "ai_interaction_id": interaction.id,
            "input_hash": provisional_grade.input_hash,
            "grading_snapshot": _rubric_grade_snapshot(
                grade_input,
                rubric_review_status=rubric.review_status,
            ),
            "provisional_score": provisional_grade.score,
            "model_review_required": provisional_grade.review_required,
            "feedback_codes": list(provisional_grade.feedback_codes),
            "provider_request_id": provisional_grade.model_response.request_id,
        }
        review_status = (
            "pending_teacher" if is_pending_teacher_review else "auto_accepted"
        )
        wrong_answer_reason = "model_rubric_below_threshold"
    else:
        correct, performance = _score_server_side(
            question,
            governance,
            payload.response,
        )
        scoring_method = "server_normalized_exact"
        scoring_version = (
            "structured-fill-exact-v1"
            if question.question_type.strip().casefold() == "填空题"
            else "normalized-exact-v1"
        )
        scoring_evidence = {
            "authority": "server_content",
            "governance_id": governance.id,
        }
        review_status = "not_required"
        wrong_answer_reason = "server_exact_mismatch"

    if stage_attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        scoring_evidence = {**scoring_evidence, "learning_evidence_deferred": True}
    attempt = QuestionAttempt(
        session_id=learning_session.id,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
        content_version_id=learning_session.content_version_id,
        stage_attempt_id=stage_attempt.id,
        stage_source_id=stage_attempt.stage_source_id,
        question_source_id=payload.question_source_id,
        knowledge_point_source_ids=knowledge_point_source_ids,
        response=payload.response,
        correct=correct,
        score=performance,
        confidence=payload.confidence,
        scoring_method=scoring_method,
        scoring_version=scoring_version,
        scoring_evidence=scoring_evidence,
        review_status=review_status,
        client_event_id=payload.client_event_id,
        result_snapshot={},
    )
    db.add(attempt)
    try:
        db.flush()
    except IntegrityError:
        # 并发双提交落败:回滚本次未提交尝试(其余仅读)，开新事务重查并发
        # 胜者已提交的行并按幂等语义收口，而不是让 IntegrityError 冒泡成 500。
        db.rollback()
        return _resolve_concurrent_attempt_insert(
            db,
            session_id=learning_session.id,
            stage_attempt_id=stage_attempt.id,
            payload=payload,
            principal=principal,
            request=request,
        )

    mastery_records = (
        apply_authoritative_question_score(
            db,
            learning_session=learning_session,
            attempt=attempt,
            performance=performance,
            wrong_answer_reason=wrong_answer_reason,
        )
        if performance is not None
        else []
    )
    if performance is not None and not attempt.scoring_evidence.get("learning_evidence_deferred"):
        complete_rechecks_for_authoritative_attempt(db, attempt=attempt)

    db.add(
        LearningEvent(
            session_id=learning_session.id,
            user_id=learning_session.user_id,
            event_type="question_attempted",
            client_event_id=payload.client_event_id,
            payload={
                "attempt_id": attempt.id,
                "question_source_id": payload.question_source_id,
                "knowledge_point_source_ids": knowledge_point_source_ids,
                "performance": performance,
                "review_status": attempt.review_status,
            },
        )
    )
    db.flush()
    result = _student_attempt_response(
        _attempt_response(attempt, mastery_records),
        stage_attempt,
    )
    attempt.result_snapshot = result.model_dump(mode="json")
    db.flush()
    return result


def _existing_attempt_by_event(
    db: Session,
    *,
    user_id: str,
    client_event_id: str,
) -> QuestionAttempt | None:
    return db.scalar(
        select(QuestionAttempt).where(
            QuestionAttempt.user_id == user_id,
            QuestionAttempt.client_event_id == client_event_id,
        )
    )


def _duplicate_attempt_by_stage_question(
    db: Session,
    *,
    stage_attempt_id: str,
    question_source_id: str,
) -> str | None:
    return db.scalar(
        select(QuestionAttempt.id).where(
            QuestionAttempt.stage_attempt_id == stage_attempt_id,
            QuestionAttempt.question_source_id == question_source_id,
        )
    )


def _resolve_concurrent_attempt_insert(
    db: Session,
    *,
    session_id: str,
    stage_attempt_id: str,
    payload: AttemptCreate,
    principal: Principal,
    request: Request,
) -> AttemptRead:
    """并发双提交落败时按幂等语义收口(重放 / 冲突 / 已完成)。

    仅在 record_attempt 的插入 flush 撞唯一约束(IntegrityError)后调用;此时并发
    胜者的行已在此事务中可见。据此决定是重放胜者快照，还是以 409 冲突关闭。
    两者皆不匹配则视为意外冲突，抛出 RuntimeError 冒泡(不编造语义)。
    """
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
        missing_status_code=status.HTTP_404_NOT_FOUND,
        missing_detail="session not found",
        review_qa_event_type="question_attempt_recorded",
    )
    existing = db.scalar(
        select(QuestionAttempt).where(
            QuestionAttempt.user_id == learning_session.user_id,
            QuestionAttempt.client_event_id == payload.client_event_id,
        )
    )
    if existing is not None:
        if (
            existing.session_id != learning_session.id
            or existing.stage_attempt_id != payload.stage_attempt_id
            or existing.question_source_id != payload.question_source_id
            or existing.response != payload.response
            or existing.confidence != payload.confidence
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "client_event_id_conflict"},
            )
        if not existing.result_snapshot:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "legacy_attempt_not_replayable"},
            )
        existing_stage_attempt = _stage_attempt_for_learning_context(
            db,
            learning_session=learning_session,
            principal=principal,
            stage_attempt_id=stage_attempt_id,
        )
        if existing_stage_attempt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "stage_attempt_not_found"},
            )
        return _student_attempt_response(
            AttemptRead.model_validate(existing.result_snapshot),
            existing_stage_attempt,
        )

    stage_conflict = db.scalar(
        select(QuestionAttempt.id).where(
            QuestionAttempt.stage_attempt_id == stage_attempt_id,
            QuestionAttempt.question_source_id == payload.question_source_id,
        )
    )
    if stage_conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "question_already_attempted"},
        )
    raise RuntimeError(
        "unresolved concurrent attempt conflict: no snapshot and no duplicate stage/question"
    )


def _attempt_response(
    attempt: QuestionAttempt,
    mastery_records: list[MasteryState],
) -> AttemptRead:
    return AttemptRead(
        id=attempt.id,
        client_event_id=attempt.client_event_id,
        question_source_id=attempt.question_source_id,
        correct=attempt.correct,
        score=attempt.score,
        confidence=attempt.confidence,
        scoring_method=attempt.scoring_method,
        scoring_version=attempt.scoring_version,
        review_status=attempt.review_status,
        mastery=[MasteryRead.model_validate(item) for item in mastery_records],
    )


def _student_attempt_response(
    result: AttemptRead,
    stage_attempt: StageAttempt,
) -> AttemptRead:
    if _can_reveal_stage_question_answer(stage_attempt, submitted=True):
        return result
    # A whole-paper diagnostic must not reveal per-question correctness or
    # mastery through the submission response before the paper is complete.
    return result.model_copy(update={"correct": None, "score": None, "mastery": []})


@router.get("/teacher/courses", response_model=list[TeacherCourseRead])
def list_teacher_courses(
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[TeacherCourseRead]:
    require_any_role(principal, "teacher")
    has_system_scope = any(
        assignment.code == "teacher"
        and assignment.scope_type == "system"
        and assignment.scope_id is None
        for assignment in principal.role_assignments
    )
    course_scope_ids = {
        assignment.scope_id
        for assignment in principal.role_assignments
        if assignment.code == "teacher"
        and assignment.scope_type == "course"
        and assignment.scope_id is not None
    }
    if not has_system_scope and not course_scope_ids:
        return []
    course_query = select(Course).where(Course.status == "active")
    if not has_system_scope:
        course_query = course_query.where(Course.id.in_(course_scope_ids))
    courses = list(db.scalars(course_query.order_by(Course.code, Course.id)))
    course_ids = [course.id for course in courses]
    current_version_ids = [
        course.current_content_version_id
        for course in courses
        if course.current_content_version_id is not None
    ]
    current_version_labels = (
        dict(
            db.execute(
                select(ContentVersion.id, ContentVersion.label).where(
                    ContentVersion.id.in_(current_version_ids)
                )
            )
            .tuples()
            .all()
        )
        if current_version_ids
        else {}
    )
    pending_inheritance_counts = count_pending_mastery_inheritance_reviews_by_course(
        db,
        course_ids=course_ids,
    )
    return [
        TeacherCourseRead(
            course_id=course.id,
            course_code=course.code,
            course_title=course.title,
            current_content_version_label=(
                current_version_labels.get(course.current_content_version_id)
                if course.current_content_version_id is not None
                else None
            ),
            pending_mastery_inheritance_reviews=int(
                pending_inheritance_counts.get(course.id, 0)
            ),
        )
        for course in courses
    ]


class _TeacherInboxBatchCounts(NamedTuple):
    pending_inheritance: dict[str, int]
    ready_rechecks: dict[str, int]
    ready_handoffs: dict[str, int]
    pending_question_grading_reviews: dict[str, int]


def _teacher_inbox_batch_counts(
    db: DbSession,
    courses: list[TeacherCourseRead],
) -> _TeacherInboxBatchCounts:
    course_ids = [course.course_id for course in courses]
    fresh_courses = (
        list(db.scalars(select(Course).where(Course.id.in_(course_ids))))
        if course_ids
        else []
    )
    return _TeacherInboxBatchCounts(
        pending_inheritance=count_pending_mastery_inheritance_reviews_by_course(
            db,
            course_ids=course_ids,
        ),
        ready_rechecks=count_ready_student_rechecks_by_course(
            db,
            courses=fresh_courses,
        ),
        ready_handoffs=count_ready_content_revision_handoffs_by_course(
            db,
            courses=fresh_courses,
        ),
        pending_question_grading_reviews=(
            count_pending_question_grading_reviews_by_course(
                db,
                course_ids=course_ids,
            )
        ),
    )


@router.get("/teacher/inbox", response_model=list[TeacherInboxItemRead])
def list_teacher_inbox(
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[TeacherInboxItemRead]:
    courses = list_teacher_courses(db, principal)
    batches = _teacher_inbox_batch_counts(db, courses)
    items: list[TeacherInboxItemRead] = []
    for course in courses:
        course_pending_inheritance = batches.pending_inheritance.get(course.course_id, 0)
        course_ready_rechecks = batches.ready_rechecks.get(course.course_id, 0)
        course_ready_handoffs = batches.ready_handoffs.get(course.course_id, 0)
        course_pending_grading_reviews = batches.pending_question_grading_reviews.get(
            course.course_id, 0
        )
        if course_pending_inheritance:
            items.append(
                TeacherInboxItemRead(
                    course_id=course.course_id,
                    course_code=course.course_code,
                    course_title=course.course_title,
                    current_content_version_label=(
                        course.current_content_version_label
                    ),
                    kind="mastery_inheritance_review",
                    pending_count=course_pending_inheritance,
                )
            )
        if course_ready_rechecks:
            items.append(
                TeacherInboxItemRead(
                    course_id=course.course_id,
                    course_code=course.course_code,
                    course_title=course.course_title,
                    current_content_version_label=(
                        course.current_content_version_label
                    ),
                    kind="student_recheck_assignment",
                    pending_count=course_ready_rechecks,
                )
            )
        if course_ready_handoffs:
            items.append(
                TeacherInboxItemRead(
                    course_id=course.course_id,
                    course_code=course.course_code,
                    course_title=course.course_title,
                    current_content_version_label=(
                        course.current_content_version_label
                    ),
                    kind="content_revision_handoff",
                    pending_count=course_ready_handoffs,
                )
            )
        if course_pending_grading_reviews:
            items.append(
                TeacherInboxItemRead(
                    course_id=course.course_id,
                    course_code=course.course_code,
                    course_title=course.course_title,
                    current_content_version_label=(
                        course.current_content_version_label
                    ),
                    kind="question_grading_review",
                    pending_count=course_pending_grading_reviews,
                )
            )
    return items


def _question_grading_review_http_error(error: QuestionGradingReviewError) -> HTTPException:
    if error.code == "question_grading_review_not_found":
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": error.code},
        )
    if error.code in {
        "question_grading_review_reason_required",
        "question_grading_review_score_invalid",
        "question_grading_review_cursor_invalid",
    }:
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": error.code},
        )
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": error.code},
    )


def _class_teacher_without_course_review(
    principal: Principal, request: Request,
) -> bool:
    if not request.app.state.settings.learning_notice_only:
        return False
    return not any(
        role.code == "teacher" and role.scope_type == "system" and role.scope_id is None
        for role in principal.role_assignments
    )


@router.get(
    "/teacher/question-grading-reviews",
    response_model=QuestionGradingReviewPageRead,
)
def list_pending_question_grading_reviews(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None, min_length=1, max_length=1024),
) -> QuestionGradingReviewPageRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    if _class_teacher_without_course_review(principal, request):
        return QuestionGradingReviewPageRead(items=[], next_cursor=None)
    try:
        page = load_pending_question_grading_reviews(
            db,
            course_id=course_id,
            limit=limit,
            cursor=cursor,
        )
        return QuestionGradingReviewPageRead(
            items=[
            QuestionGradingReviewRead(
                question_attempt_id=item.question_attempt_id,
                course_id=item.course_id,
                stage_attempt_id=item.stage_attempt_id,
                content_version_id=item.content_version_id,
                stage_source_id=item.stage_source_id,
                question_source_id=item.question_source_id,
                prompt=item.prompt,
                response=item.response,
                rubric_points=item.rubric_points,
                provisional_score=item.provisional_score,
                feedback_codes=list(item.feedback_codes),
                scoring_version=item.scoring_version,
            )
            for item in page.items
            ],
            next_cursor=page.next_cursor,
        )
    except QuestionGradingReviewError as error:
        raise _question_grading_review_http_error(error) from None


@router.post(
    "/teacher/question-grading-reviews/{question_attempt_id}/resolve",
    response_model=AttemptRead,
)
def resolve_pending_question_grading_review(
    question_attempt_id: str,
    payload: QuestionGradingReviewResolve,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> AttemptRead:
    require_any_role(principal, "teacher")
    course_id = load_question_grading_review_course(
        db,
        question_attempt_id=question_attempt_id,
    )
    if course_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "question_grading_review_not_found"},
        )
    try:
        require_role_scope(principal, "teacher", "course", course_id)
        if _class_teacher_without_course_review(principal, request):
            raise HTTPException(403, detail={"code": "course_review_scope_required"})
    except HTTPException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "question_grading_review_not_found"},
        ) from None
    _lock_teacher_course_current_write_scope(
        db,
        principal=principal,
        course_id=course_id,
    )
    pending_learning_session = db.scalar(
        select(LearningSession)
        .join(QuestionAttempt, QuestionAttempt.session_id == LearningSession.id)
        .where(QuestionAttempt.id == question_attempt_id)
        .limit(1)
    )
    if pending_learning_session is not None:
        pending_path_type = resolve_session_path_type(db, pending_learning_session)
        if pending_path_type != "exam_408":
            pending_binding = (
                db.get(
                    CoursePathContentBinding,
                    pending_learning_session.course_path_binding_id,
                )
                if pending_learning_session.course_path_binding_id is not None
                else None
            )
            is_draft_review_session = (
                pending_binding is not None
                and pending_binding.path_type == "course_current"
                and pending_binding.status == "draft"
                and pending_binding.course_id == course_id
                and pending_binding.content_version_id
                == pending_learning_session.content_version_id
            )
            if is_draft_review_session and pending_binding is not None:
                active_qa_authorization = db.scalar(
                    select(ContentReviewQaAuthorization.id).where(
                        ContentReviewQaAuthorization.user_id
                        == pending_learning_session.user_id,
                        ContentReviewQaAuthorization.course_id == course_id,
                        ContentReviewQaAuthorization.course_path_binding_id
                        == pending_binding.id,
                        ContentReviewQaAuthorization.content_version_id
                        == pending_learning_session.content_version_id,
                        ContentReviewQaAuthorization.status == "active",
                        ContentReviewQaAuthorization.expires_at > datetime.now(UTC),
                    ).limit(1)
                )
                if active_qa_authorization is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"code": "content_generation_changed"},
                    )
                configure_review_qa_delta_guard(
                    db,
                    user_id=pending_learning_session.user_id,
                    course_id=course_id,
                    course_path_binding_id=pending_binding.id,
                    content_version_id=pending_learning_session.content_version_id,
                    event_type="teacher_question_grade_resolved",
                )
    pending_stage_attempt = db.scalar(
        select(StageAttempt)
        .join(QuestionAttempt, QuestionAttempt.stage_attempt_id == StageAttempt.id)
        .where(QuestionAttempt.id == question_attempt_id)
    )
    if (
        pending_stage_attempt is not None
        and pending_stage_attempt.completed_at is None
    ):
        _require_valid_final_review_v3_snapshot(
            db,
            request,
            stage_attempt=pending_stage_attempt,
        )
    if (
        pending_stage_attempt is not None
        and pending_stage_attempt.blueprint_source_id
        == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        and pending_stage_attempt.completed_at is None
    ):
        try:
            validate_final_review_v3_open_evidence(
                db,
                stage_attempt=pending_stage_attempt,
            )
        except FinalReviewEvidenceError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": str(error)},
            ) from None
    try:
        resolution = resolve_question_grading_review(
            db,
            question_attempt_id=question_attempt_id,
            course_id=course_id,
            teacher_user_id=principal.user_id,
            decision=payload.decision,
            final_score=payload.final_score,
            reason=payload.reason,
            request_id=payload.request_id,
        )
    except QuestionGradingReviewError as error:
        raise _question_grading_review_http_error(error) from None
    stage_attempt = db.get(StageAttempt, resolution.attempt.stage_attempt_id)
    validated_v3_question_ids = (
        _require_valid_final_review_v3_snapshot(
            db,
            request,
            stage_attempt=stage_attempt,
        )
        if stage_attempt is not None
        else None
    )
    v3_expected_question_ids = (
        set(validated_v3_question_ids)
        if validated_v3_question_ids is not None
        else None
    )
    if resolution.replayed:
        if not resolution.attempt.result_snapshot:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "question_grading_review_replay_unavailable"},
            )
        return AttemptRead.model_validate(resolution.attempt.result_snapshot)
    resolved_stage_attempts = (
        list(
            db.scalars(
                select(QuestionAttempt).where(
                    QuestionAttempt.stage_attempt_id == stage_attempt.id
                )
            )
        )
        if stage_attempt is not None
        else []
    )
    if (
        stage_attempt is not None
        and stage_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        and v3_expected_question_ids is not None
        and stage_attempt.completed_at is None
        and {
            item.question_source_id
            for item in resolved_stage_attempts
        }
        == v3_expected_question_ids
        and all(
            item.review_status
            in {"not_required", "auto_accepted", "teacher_approved", "teacher_overridden"}
            for item in resolved_stage_attempts
        )
    ):
        _evaluate_final_review_attempt(
            db,
            request,
            learning_session=resolution.learning_session,
            stage_attempt=stage_attempt,
        )
    db.flush()
    result = _attempt_response(resolution.attempt, resolution.mastery_records)
    resolution.attempt.result_snapshot = result.model_dump(mode="json")
    db.flush()
    return result


@router.get("/teacher/cohort-stats", response_model=TeacherCohortStatsRead)
def list_teacher_cohort_stats(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> TeacherCohortStatsRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    allowed = (
        allowed_teacher_progress_cohorts(db, teacher_id=principal.user_id, course_id=course_id)
        if (request.app.state.settings.learning_notice_only
            or request.app.state.settings.teacher_final_progress_enabled) else None
    )
    return load_course_cohort_stats(db, course_id=course_id, allowed_cohorts=allowed)


@router.get("/teacher/final-progress", response_model=TeacherFinalProgressRead)
def read_teacher_final_progress(
    course_id: str, db: DbSession, principal: CurrentPrincipal, request: Request,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cohort_code: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
) -> JSONResponse:
    settings = request.app.state.settings
    if not settings.teacher_final_progress_enabled:
        raise HTTPException(404, detail={"code": "teacher_final_progress_disabled"})
    if settings.environment == "production" and not read_class_learning_notice(settings):
        raise HTTPException(503, detail={"code": "teacher_final_progress_notice_not_ready"})
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    cohorts = allowed_teacher_progress_cohorts(
        db, teacher_id=principal.user_id, course_id=course_id,
    )
    if not cohorts or (cohort_code is not None and cohort_code not in cohorts):
        raise HTTPException(403, detail={"code": "teacher_progress_cohort_scope_required"})
    selected_cohort = cohort_code if cohort_code is not None else cohorts[0]
    _require_active_course(db, course_id)
    bank = _configured_school_bank(request, course_id)
    try:
        progress = load_teacher_final_progress(
            db, principal=principal, course_id=course_id, bank=bank,
            settings=settings, offset=offset, limit=limit,
            cohort_code=selected_cohort, allowed_cohorts=cohorts,
            beginner_stage_scope=_beginner_stage_scope(request),
        )
    except (SQLAlchemyError, WithdrawalCheckUnavailable):
        raise HTTPException(
            status_code=503, detail={"code": "teacher_final_progress_unavailable"}
        ) from None
    current_cohorts = allowed_teacher_progress_cohorts(
        db, teacher_id=principal.user_id, course_id=course_id,
    )
    if selected_cohort not in current_cohorts:
        raise HTTPException(403, detail={"code": "teacher_progress_cohort_scope_required"})
    progress.cohorts = current_cohorts
    record_audit_event(
        db, request, actor_user_id=principal.user_id, action="teacher_final_progress_read",
        outcome="success", resource_type="course", resource_id=course_id,
        details={"returned_count": len(progress.students)},
    )
    return JSONResponse(progress.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@router.get(
    "/teacher/mastery-inheritance-reviews",
    response_model=list[MasteryInheritanceReviewRead],
)
def list_pending_mastery_inheritance_reviews(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[MasteryInheritanceReviewRead]:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    return [
        MasteryInheritanceReviewRead(
            review_key=group.review_key,
            course_id=group.course_id,
            source_content_version_id=group.source_content_version_id,
            source_content_version_label=group.source_content_version_label,
            target_content_version_id=group.target_content_version_id,
            target_content_version_label=group.target_content_version_label,
            source_knowledge_point_source_id=group.source_knowledge_point_source_id,
            target_knowledge_point_source_id=group.target_knowledge_point_source_id,
            target_knowledge_point_name=group.target_knowledge_point_name,
            reason_code=group.reason_code,
            rule_version=group.rule_version,
            affected_learner_count=group.affected_learner_count,
        )
        for group in load_pending_mastery_inheritance_reviews(db, course_id=course_id)
    ]


@router.post(
    "/teacher/mastery-inheritance-reviews/{review_key}/acknowledge",
    response_model=MasteryInheritanceReviewAcknowledgement,
    status_code=status.HTTP_201_CREATED,
)
def acknowledge_pending_mastery_inheritance_review(
    review_key: str,
    payload: MasteryInheritanceReviewDecision,
    db: DbSession,
    principal: CurrentPrincipal,
    response: Response,
) -> MasteryInheritanceReviewAcknowledgement:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", payload.course_id)
    binding = _require_teacher_course_current_binding(
        db,
        principal=principal,
        course_id=payload.course_id,
    )
    existing = db.scalar(
        select(MasteryInheritanceReview).where(
            MasteryInheritanceReview.course_id == payload.course_id,
            MasteryInheritanceReview.review_key == review_key,
            MasteryInheritanceReview.course_path_binding_id == binding.id,
        )
    )
    if existing is not None:
        if existing.course_path_binding_id != binding.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "mastery_inheritance_review_generation_changed"},
            )
        response.status_code = status.HTTP_200_OK
        return MasteryInheritanceReviewAcknowledgement(
            review_key=existing.review_key,
            status="acknowledged",
            reviewed_at=_as_utc(existing.reviewed_at),
        )
    try:
        review = acknowledge_mastery_inheritance_review(
            db,
            course_id=payload.course_id,
            course_path_binding_id=binding.id,
            review_key=review_key,
            reviewer_user_id=principal.user_id,
            note=(payload.note or "").strip() or None,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "mastery_inheritance_review_not_found"},
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "mastery_inheritance_review_generation_changed"},
        ) from error
    return MasteryInheritanceReviewAcknowledgement(
        review_key=review.review_key,
        status="acknowledged",
        reviewed_at=_as_utc(review.reviewed_at),
    )


def _mastery_inheritance_disposition_response(
    *,
    review_key: str,
    disposition: MasteryInheritanceReviewDisposition,
) -> MasteryInheritanceReviewDispositionRead:
    return MasteryInheritanceReviewDispositionRead(
        id=disposition.id,
        review_key=review_key,
        course_id=disposition.course_id,
        action=disposition.action,
        note=disposition.note,
        supersedes_disposition_id=disposition.supersedes_disposition_id,
        decided_at=_as_utc(disposition.decided_at),
    )


@router.get(
    "/teacher/mastery-inheritance-reviews/{review_key}/dispositions",
    response_model=MasteryInheritanceReviewDispositionRead | None,
)
def read_mastery_inheritance_review_disposition(
    review_key: str,
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> MasteryInheritanceReviewDispositionRead | None:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    try:
        _, disposition = load_current_mastery_inheritance_review_disposition(
            db,
            course_id=course_id,
            review_key=review_key,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "mastery_inheritance_review_not_found"},
        ) from error
    if disposition is None:
        return None
    return _mastery_inheritance_disposition_response(
        review_key=review_key,
        disposition=disposition,
    )


@router.get(
    "/teacher/mastery-inheritance-disposition-history",
    response_model=list[MasteryInheritanceReviewDispositionHistoryRead],
)
def list_mastery_inheritance_disposition_history(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[MasteryInheritanceReviewDispositionHistoryRead]:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    return [
        MasteryInheritanceReviewDispositionHistoryRead(
            review_key=record.review_key,
            source_content_version_label=record.source_content_version_label,
            target_content_version_label=record.target_content_version_label,
            target_knowledge_point_name=record.target_knowledge_point_name,
            reason_code=record.reason_code,
            dispositions=[
                {
                    "action": disposition.action,
                    "note": disposition.note,
                    "status": disposition.status,
                    "decided_at": _as_utc(disposition.decided_at),
                    "recheck_assignment": (
                        MasteryInheritanceRecheckAssignmentSummaryRead(
                            due_at=_as_utc(disposition.recheck_assignment.due_at),
                            eligible_learner_count=(
                                disposition.recheck_assignment.eligible_learner_count
                            ),
                            assigned_learner_count=(
                                disposition.recheck_assignment.assigned_learner_count
                            ),
                            completed_learner_count=(
                                disposition.recheck_assignment.completed_learner_count
                            ),
                            cancelled_learner_count=(
                                disposition.recheck_assignment.cancelled_learner_count
                            ),
                            cancellation_reason_codes=list(
                                disposition.recheck_assignment.cancellation_reason_codes
                            ),
                        )
                        if disposition.recheck_assignment is not None
                        else None
                    ),
                }
                for disposition in record.dispositions
            ],
        )
        for record in load_mastery_inheritance_disposition_history(
            db,
            course_id=course_id,
        )
    ]


@router.get(
    "/teacher/mastery-inheritance-content-revision-handoffs",
    response_model=list[MasteryInheritanceContentRevisionHandoffRead],
)
def list_mastery_inheritance_content_revision_handoffs(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[MasteryInheritanceContentRevisionHandoffRead]:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    return [
        MasteryInheritanceContentRevisionHandoffRead(
            review_key=handoff.review_key,
            course_id=handoff.course_id,
            source_content_version_id=handoff.source_content_version_id,
            source_content_version_label=handoff.source_content_version_label,
            revision_base_content_version_id=(
                handoff.revision_base_content_version_id
            ),
            revision_base_content_version_label=(
                handoff.revision_base_content_version_label
            ),
            source_knowledge_point_source_id=(
                handoff.source_knowledge_point_source_id
            ),
            target_knowledge_point_source_id=(
                handoff.target_knowledge_point_source_id
            ),
            target_knowledge_point_name=handoff.target_knowledge_point_name,
            reason_code=handoff.reason_code,
            rule_version=handoff.rule_version,
            note=handoff.note,
            decided_at=_as_utc(handoff.decided_at),
            status=handoff.status,
        )
        for handoff in load_mastery_inheritance_content_revision_handoffs(
            db,
            course_id=course_id,
        )
    ]


@router.post(
    "/teacher/mastery-inheritance-reviews/{review_key}/dispositions",
    response_model=MasteryInheritanceReviewDispositionRead,
    status_code=status.HTTP_201_CREATED,
)
def append_mastery_inheritance_review_disposition_endpoint(
    review_key: str,
    payload: MasteryInheritanceReviewDispositionCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    response: Response,
) -> MasteryInheritanceReviewDispositionRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", payload.course_id)
    binding = _require_teacher_course_current_binding(
        db,
        principal=principal,
        course_id=payload.course_id,
    )
    try:
        disposition, replayed = append_mastery_inheritance_review_disposition(
            db,
            course_id=payload.course_id,
            course_path_binding_id=binding.id,
            review_key=review_key,
            reviewer_user_id=principal.user_id,
            client_event_id=payload.client_event_id,
            action=payload.action,
            note=(payload.note or "").strip() or None,
            supersedes_disposition_id=payload.supersedes_disposition_id,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "mastery_inheritance_review_not_found"},
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": (
                    "mastery_inheritance_disposition_generation_changed"
                    if str(error) == "mastery inheritance review generation is not current"
                    else "mastery_inheritance_disposition_conflict"
                )
            },
        ) from error
    if replayed:
        response.status_code = status.HTTP_200_OK
    return _mastery_inheritance_disposition_response(
        review_key=review_key,
        disposition=disposition,
    )


def _mastery_inheritance_recheck_assignment_run_response(
    *,
    review_key: str,
    assignment_run: MasteryInheritanceRecheckAssignmentRun,
) -> MasteryInheritanceRecheckAssignmentRunRead:
    return MasteryInheritanceRecheckAssignmentRunRead(
        id=assignment_run.id,
        review_key=review_key,
        disposition_id=assignment_run.review_disposition_id,
        course_id=assignment_run.course_id,
        target_content_version_id=assignment_run.target_content_version_id,
        target_knowledge_point_source_id=(
            assignment_run.target_knowledge_point_source_id
        ),
        stage_source_id=assignment_run.stage_source_id,
        due_at=_as_utc(assignment_run.due_at),
        status="assigned",
        eligible_learner_count=assignment_run.eligible_learner_count,
        assigned_learner_count=assignment_run.assigned_learner_count,
        created_at=_as_utc(assignment_run.created_at),
    )


@router.post(
    "/teacher/mastery-inheritance-reviews/{review_key}/student-recheck-assignments",
    response_model=MasteryInheritanceRecheckAssignmentRunRead,
    status_code=status.HTTP_201_CREATED,
)
def create_mastery_inheritance_recheck_assignments(
    review_key: str,
    payload: MasteryInheritanceRecheckAssignmentCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    response: Response,
    request: Request,
) -> MasteryInheritanceRecheckAssignmentRunRead:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", payload.course_id)
    if _class_teacher_without_course_review(principal, request):
        raise HTTPException(403, detail={"code": "course_review_scope_required"})
    _lock_teacher_course_current_write_scope(
        db,
        principal=principal,
        course_id=payload.course_id,
    )
    try:
        assignment_run, replayed = create_mastery_inheritance_recheck_assignment_run(
            db,
            course_id=payload.course_id,
            review_key=review_key,
            disposition_id=payload.disposition_id,
            teacher_user_id=principal.user_id,
            client_event_id=payload.client_event_id,
            due_at=payload.due_at,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "mastery_inheritance_review_not_found"},
        ) from error
    except MasteryInheritanceRecheckAssignmentError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "mastery_inheritance_recheck_assignment_conflict"},
        ) from error
    if replayed:
        response.status_code = status.HTTP_200_OK
    return _mastery_inheritance_recheck_assignment_run_response(
        review_key=review_key,
        assignment_run=assignment_run,
    )


@router.get(
    "/teacher/mastery-inheritance-rechecks",
    response_model=list[TeacherStudentRecheckPlanRead],
)
def list_teacher_student_recheck_plans(
    course_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> list[TeacherStudentRecheckPlanRead]:
    require_any_role(principal, "teacher")
    require_role_scope(principal, "teacher", "course", course_id)
    return [
        TeacherStudentRecheckPlanRead(
            review_key=plan.review_key,
            disposition_id=plan.disposition_id,
            source_content_version_label=plan.source_content_version_label,
            target_content_version_label=plan.target_content_version_label,
            target_knowledge_point_name=plan.target_knowledge_point_name,
                reason_code=plan.reason_code,
                eligible_learner_count=plan.eligible_learner_count,
                assigned_learner_count=plan.assigned_learner_count,
                completed_learner_count=plan.completed_learner_count,
                cancelled_learner_count=plan.cancelled_learner_count,
                due_at=plan.due_at,
            status=plan.status,
        )
        for plan in load_teacher_student_recheck_plans(db, course_id=course_id)
    ]


@router.get(
    "/learning/recheck-assignments",
    response_model=list[StudentRecheckAssignmentRead],
)
def list_student_recheck_assignments(
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
    course_id: str | None = None,
) -> list[StudentRecheckAssignmentRead]:
    if course_id is not None:
        acquire_learning_path_authority_lock(
            db,
            course_id=course_id,
            path_type="course_current",
        )
        content_version = _require_navigation_authority(
            db,
            principal=principal,
            request=request,
            course_id=course_id,
        )
        course = db.get(Course, course_id)
        if course is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "course_not_found"},
            )
        return [
            _student_recheck_assignment_response(assignment, course=course)
            for assignment in load_student_recheck_assignments(
                db,
                user_id=principal.user_id,
                course_id=course_id,
                content_version_id=content_version.id,
                course_path_binding_id=_require_navigation_binding_id(
                    db,
                    principal=principal,
                    course_id=course_id,
                    path_type="beginner",
                    content_version_id=content_version.id,
                ),
            )
        ]
    require_any_role(principal, "student")
    _lock_and_revalidate_learning_authority(
        db,
        principal=principal,
        settings=request.app.state.settings,
    )
    items: list[StudentRecheckAssignmentRead] = []
    for course in _list_student_active_courses(db, principal):
        acquire_learning_path_authority_lock(
            db,
            course_id=course.id,
            path_type="course_current",
        )
        published_version = content_version_for_learning_path(
            db,
            principal.user_id,
            course_id=course.id,
            path_type="beginner",
        )
        if published_version is None:
            continue
        authority = resolve_course_current_authority(
            db,
            user_id=principal.user_id,
            course_id=course.id,
            path_type="beginner",
        )
        if (
            authority is None
            or authority.content_version_id != published_version.id
        ):
            continue
        for assignment in load_student_recheck_assignments(
            db,
            user_id=principal.user_id,
                course_id=course.id,
                content_version_id=published_version.id,
                course_path_binding_id=authority.binding_id,
        ):
            if (
                assignment.status != "assigned"
                or not assignment.target_content_version_is_current
            ):
                continue
            items.append(
                _student_recheck_assignment_response(assignment, course=course)
            )
    items.sort(
        key=lambda item: (item.due_at, item.course_title, item.knowledge_point_name)
    )
    return items[:MAX_DUE_REVIEW_ITEMS]


def _student_recheck_assignment_response(
    assignment: StudentRecheckAssignment,
    *,
    course: Course,
) -> StudentRecheckAssignmentRead:
    return StudentRecheckAssignmentRead(
        course_id=assignment.course_id,
        course_title=course.title,
        content_version_label=assignment.content_version_label,
        knowledge_point_name=assignment.knowledge_point_name,
        due_at=assignment.due_at,
        status=assignment.status,
        target_url=(
            _student_recheck_assignment_target_url(
                course_id=assignment.course_id,
                stage_source_id=assignment.stage_source_id,
                knowledge_point_source_id=(
                    assignment.target_knowledge_point_source_id
                ),
            )
            if (
                assignment.status == "assigned"
                and assignment.target_content_version_is_current
            )
            else None
        ),
        cancellation_reason_code=assignment.cancellation_reason_code,
    )


def _student_recheck_assignment_target_url(
    *,
    course_id: str,
    stage_source_id: str,
    knowledge_point_source_id: str,
) -> str:
    query = urlencode({"courseId": course_id, "stageId": stage_source_id})
    return f"/learn/points/{knowledge_point_source_id}?{query}"


def _preferred_blueprint_difficulty(value: str | None) -> str | None:
    rendered = value or ""
    for difficulty in ("基础", "核心", "进阶"):
        if f"以{difficulty}为主" in rendered:
            return difficulty
    return None


def _resolve_content_asset_file(
    assets_root: Path | None,
    relative_path: str | None,
) -> Path | None:
    if assets_root is None or not relative_path:
        return None
    relative = Path(relative_path)
    if relative.is_absolute():
        return None
    try:
        resolved_root = assets_root.resolve(strict=True)
        resolved_file = (resolved_root / relative).resolve(strict=True)
        metadata = resolved_file.stat()
    except OSError:
        return None
    if (
        resolved_root != resolved_file
        and resolved_root not in resolved_file.parents
    ):
        return None
    if not resolved_file.is_file() or metadata.st_size > 50 * 1024 * 1024:
        return None
    return resolved_file


def _content_asset_root_for_version(
    request: Request,
    content_version: ContentVersion,
) -> Path | None:
    root = request.app.state.content_asset_registry.root_for(
        request.app.state.settings,
        content_version.assets_sha256,
    )
    return root if isinstance(root, Path) else None


def _sha256_asset_file(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _verified_asset_media_type(path: Path) -> str | None:
    try:
        with path.open("rb") as source:
            prefix = source.read(12)
    except OSError:
        return None
    suffix = path.suffix.casefold()
    if suffix == ".png" and prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if suffix in {".jpg", ".jpeg"} and prefix.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if (
        suffix == ".webp"
        and prefix.startswith(b"RIFF")
        and prefix[8:12] == b"WEBP"
    ):
        return "image/webp"
    return None


def _question_asset_ready(
    assets_root: Path | None,
    question: Question,
    assets: list[ContentAsset],
) -> bool:
    dependency = str(question.raw_data.get("图表依赖") or "").strip()
    if not dependency or "无" in dependency:
        return True
    if "已补齐" not in dependency:
        return False
    if assets_root is None:
        return False
    for asset in assets:
        if _question_asset_is_answer_material(asset):
            continue
        if _verified_question_asset_file(
            assets_root,
            asset,
            "primary",
        ) is not None:
            return True
    return False


def _question_asset_is_answer_material(asset: ContentAsset) -> bool:
    return any(marker in asset.asset_type for marker in ("答案", "解析"))


def _can_reveal_stage_question_answer(
    stage_attempt: StageAttempt, *, submitted: bool
) -> bool:
    return submitted and (
        stage_attempt.path_type != "final_review"
        or stage_attempt.blueprint_source_id
        == FINAL_REVIEW_V3_CHAPTER_BLUEPRINT_SOURCE_ID
        or stage_attempt.completed_at is not None
    )


def _question_asset_expected_sha256(
    asset: ContentAsset,
    variant: Literal["primary", "supplemental"],
    relative_path: str | None,
) -> str | None:
    raw = str(asset.hash_manifest or "").strip()
    if re.fullmatch(r"[0-9a-f]{64}", raw):
        return raw if variant == "primary" else None
    try:
        manifest = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(manifest, dict):
        return None
    candidate = manifest.get(variant)
    if candidate is None and relative_path is not None:
        candidate = manifest.get(relative_path)
    digest = str(candidate or "").strip()
    return digest if re.fullmatch(r"[0-9a-f]{64}", digest) else None


def _verified_question_asset_file(
    assets_root: Path | None,
    asset: ContentAsset,
    variant: Literal["primary", "supplemental"],
) -> tuple[Path, str, str] | None:
    if asset.asset_scope != "question" or asset.review_status != "approved":
        return None
    relative_path = (
        asset.primary_relative_path
        if variant == "primary"
        else asset.supplemental_relative_path
    )
    asset_file = _resolve_content_asset_file(assets_root, relative_path)
    expected_sha256 = _question_asset_expected_sha256(
        asset,
        variant,
        relative_path,
    )
    media_type = (
        _verified_asset_media_type(asset_file) if asset_file is not None else None
    )
    if (
        asset_file is None
        or expected_sha256 is None
        or media_type is None
        or _sha256_asset_file(asset_file) != expected_sha256
    ):
        return None
    return asset_file, media_type, expected_sha256


def _question_candidates(
    db: Session,
    request: Request,
    *,
    content_version_id: str,
    source_ids: set[str],
    path_type: str = "beginner",
) -> list[QuestionCandidate]:
    if not source_ids:
        return []
    questions = list(
        db.execute(
            select(Question, QuestionGovernance)
            .outerjoin(
                QuestionGovernance,
                and_(
                    QuestionGovernance.question_id == Question.id,
                    QuestionGovernance.content_version_id
                    == Question.content_version_id,
                ),
            )
            .where(
                Question.content_version_id == content_version_id,
                Question.source_id.in_(source_ids),
                Question.review_status == "approved",
            )
            .order_by(Question.source_id)
        ).tuples()
    )
    mappings: dict[str, list[str]] = {}
    for question_source_id, knowledge_source_id in db.execute(
        select(Question.source_id, KnowledgePoint.source_id)
        .join(
            QuestionKnowledgePoint,
            QuestionKnowledgePoint.question_id == Question.id,
        )
        .join(
            KnowledgePoint,
            KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
        )
        .where(
            Question.content_version_id == content_version_id,
            Question.source_id.in_(source_ids),
        )
        .order_by(Question.source_id, KnowledgePoint.source_id)
    ).tuples():
        mappings.setdefault(question_source_id, []).append(knowledge_source_id)
    assets_by_question: dict[str, list[ContentAsset]] = {}
    for asset in db.scalars(
        select(ContentAsset).where(
            ContentAsset.content_version_id == content_version_id,
            ContentAsset.question_source_id.in_(source_ids),
            ContentAsset.asset_scope == "question",
            ContentAsset.review_status == "approved",
        )
    ):
        if asset.question_source_id is not None:
            assets_by_question.setdefault(asset.question_source_id, []).append(asset)
    content_version = db.get(ContentVersion, content_version_id)
    assets_root = (
        _content_asset_root_for_version(request, content_version)
        if content_version is not None
        else None
    )
    return [
        QuestionCandidate(
            source_id=question.source_id,
            question_type=question.question_type,
            difficulty=question.difficulty,
            knowledge_point_source_ids=tuple(mappings.get(question.source_id, [])),
            duplicate_group=(
                str(question.raw_data.get("重复组") or "").strip() or None
            ),
            asset_ready=_question_asset_ready(
                assets_root,
                question,
                assets_by_question.get(question.source_id, []),
            ),
            audience=question.audience,
            standardized_type=(
                governance.standardized_type if governance is not None else None
            ),
            review_difficulty_band=(
                governance.review_difficulty_band if governance is not None else None
            ),
            source_type=question.source_type,
        )
        for question, governance in questions
        if question_fits_learning_path(question.audience, path_type)
    ]


def _final_review_candidates_by_chapter(
    db: Session,
    request: Request,
    *,
    content_version_id: str,
) -> dict[int, list[QuestionCandidate]]:
    point_chapters: dict[str, int] = {}
    for point_source_id, chapter_order in db.execute(
        select(KnowledgePoint.source_id, KnowledgePoint.chapter_order)
        .join(
            LearningStageKnowledgePoint,
            LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
        )
        .join(
            LearningStage,
            LearningStage.id == LearningStageKnowledgePoint.stage_id,
        )
        .where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.review_status == "approved",
            KnowledgePoint.chapter_order.is_not(None),
            LearningStageKnowledgePoint.content_version_id
            == content_version_id,
            LearningStage.content_version_id == content_version_id,
            LearningStage.parameter_status == "approved",
            LearningStage.source_id.in_(_final_review_stage_scope(request)),
        )
    ).tuples():
        if chapter_order is not None:
            point_chapters[point_source_id] = chapter_order

    final_review_pool = set(
        db.scalars(
            select(Question.source_id)
            .join(
                QuestionGovernance,
                and_(
                    QuestionGovernance.question_id == Question.id,
                    QuestionGovernance.content_version_id
                    == Question.content_version_id,
                ),
            )
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.question_id == Question.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
            )
            .where(
                Question.content_version_id == content_version_id,
                Question.review_status == "approved",
                QuestionGovernance.default_pool_eligible.is_(True),
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.source_id.in_(point_chapters),
            )
            .distinct()
        )
    )
    # 可评分性守卫: rubric 判分题若无可用量规(total_points>0 且 scoring_points 非空),
    # 提交作答必然 409 fail-closed, 组卷时必须排除以免卡死学生的 FINAL-REVIEW。
    if final_review_pool:
        v3_rubric_question_ids = set(
            db.scalars(
                select(QuestionGovernance.question_id).where(
                    QuestionGovernance.content_version_id == content_version_id,
                    QuestionGovernance.question_id.in_(
                        select(Question.id).where(
                            Question.content_version_id == content_version_id,
                            Question.source_id.in_(final_review_pool),
                        )
                    ),
                    QuestionGovernance.review_difficulty_band.is_not(None),
                )
            )
        )
        pool_ids: dict[str, str] = {
            source_id: question_id
            for source_id, question_id in db.execute(
                select(Question.source_id, Question.id).where(
                    Question.content_version_id == content_version_id,
                    Question.source_id.in_(final_review_pool),
                )
            ).all()
        }
        rubric_counts = (
            select(
                Rubric.question_id.label("question_id"),
                func.count(Rubric.id).label("rubric_count"),
            )
            .where(
                Rubric.content_version_id == content_version_id,
                Rubric.question_id.in_(pool_ids.values()),
            )
            .group_by(Rubric.question_id)
            .subquery()
        )
        usable_rubric_query = (
            select(Rubric.question_id)
            .join(
                rubric_counts,
                rubric_counts.c.question_id == Rubric.question_id,
            )
            .where(
                Rubric.content_version_id == content_version_id,
                Rubric.question_id.in_(pool_ids.values()),
                rubric_counts.c.rubric_count == 1,
                Rubric.total_points > 0,
                # JSON 列在 PostgreSQL 上不能与 varchar 直接比较(生产实测 500),
                # 统一经 text cast 判空集合; SQLite(TEXT)语义不变。
                cast(Rubric.scoring_points, String).not_in(("[]", "{}")),
            )
        )
        if v3_rubric_question_ids:
            usable_rubric_query = usable_rubric_query.where(
                or_(
                    Rubric.question_id.not_in(v3_rubric_question_ids),
                    Rubric.review_status == "approved",
                )
            )
        usable_rubric_ids = set(db.scalars(usable_rubric_query))
        rubric_assisted_ids = set(
            db.scalars(
                select(QuestionGovernance.question_id).where(
                    QuestionGovernance.content_version_id == content_version_id,
                    QuestionGovernance.question_id.in_(pool_ids.values()),
                    func.lower(func.trim(QuestionGovernance.auto_score_eligibility))
                    == "rubric_assisted",
                )
            )
        )
        final_review_pool = {
            source_id
            for source_id, question_id in pool_ids.items()
            if question_id not in rubric_assisted_ids
            or question_id in usable_rubric_ids
        }
    candidates_by_chapter: dict[int, list[QuestionCandidate]] = {}
    for candidate in _question_candidates(
        db,
        request,
        content_version_id=content_version_id,
        source_ids=final_review_pool,
        path_type="final_review",
    ):
        chapter_orders = {
            point_chapters[source_id]
            for source_id in candidate.knowledge_point_source_ids
            if source_id in point_chapters
        }
        if len(chapter_orders) != 1:
            continue
        chapter_order = next(iter(chapter_orders))
        candidates_by_chapter.setdefault(chapter_order, []).append(candidate)
    return candidates_by_chapter


def _plain_final_review_counts(values: Mapping[str, int]) -> dict[str, int]:
    return {str(key): int(value) for key, value in sorted(values.items())}


def _final_review_v3_snapshot(
    *,
    composition: FinalReviewComposition,
    candidates_by_chapter: dict[int, list[QuestionCandidate]],
    chapter_orders: tuple[int, ...],
    content_version_id: str,
    random_seed: int,
) -> dict[str, object]:
    candidate_pool_identity = {
        "content_version_id": content_version_id,
        **_v3_content_version_identity(candidates_by_chapter, chapter_orders),
    }
    return {
        "algorithm_version": FINAL_REVIEW_V3_ALGORITHM_VERSION,
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_identity": candidate_pool_identity,
        "chapter_orders": list(chapter_orders),
        "composition_digest": composition.composition_digest,
        "estimated_minutes": composition.estimated_minutes,
        "question_source_ids": list(composition.question_source_ids),
        "random_seed": random_seed,
        "review_band_counts": _plain_final_review_counts(
            composition.review_band_counts
        ),
        "standardized_type_counts": _plain_final_review_counts(
            composition.standardized_type_counts
        ),
        "type_group_counts": _plain_final_review_counts(
            composition.type_group_counts
        ),
    }


def _assemble_final_review_v3_composition(
    db: Session,
    request: Request,
    *,
    content_version_id: str,
    random_seed: int,
) -> tuple[FinalReviewComposition, dict[str, object]]:
    chapter_orders = _final_review_chapter_orders(
        db,
        request,
        content_version_id=content_version_id,
    )
    candidates_by_chapter = _final_review_candidates_by_chapter(
        db,
        request,
        content_version_id=content_version_id,
    )
    composition = assemble_final_review_v3(
        candidates_by_chapter,
        chapter_orders=chapter_orders,
        random_seed=random_seed,
    )
    return composition, _final_review_v3_snapshot(
        composition=composition,
        candidates_by_chapter=candidates_by_chapter,
        chapter_orders=chapter_orders,
        content_version_id=content_version_id,
        random_seed=random_seed,
    )


def _validated_final_review_v3_snapshot(
    db: Session,
    request: Request,
    *,
    stage_attempt: StageAttempt,
) -> dict[str, object]:
    try:
        composition, expected_snapshot = _assemble_final_review_v3_composition(
            db,
            request,
            content_version_id=stage_attempt.content_version_id,
            random_seed=stage_attempt.random_seed,
        )
    except (FinalReviewCompositionError, FinalReviewPoolError, FinalReviewScopeError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_diagnostic_snapshot_invalid"},
        ) from None
    if (
        stage_attempt.composition_snapshot != expected_snapshot
        or stage_attempt.question_source_ids != list(composition.question_source_ids)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_diagnostic_snapshot_invalid"},
        )
    return expected_snapshot


def _require_valid_final_review_v3_snapshot(
    db: Session,
    request: Request,
    *,
    stage_attempt: StageAttempt,
) -> tuple[str, ...] | None:
    snapshot = stage_attempt.composition_snapshot
    snapshot_claims_v3 = (
        isinstance(snapshot, dict)
        and snapshot.get("algorithm_version") == FINAL_REVIEW_V3_ALGORITHM_VERSION
    )
    governance_requires_v3 = False
    if stage_attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        try:
            governance_requires_v3 = final_review_v3_enabled(
                db,
                content_version_id=stage_attempt.content_version_id,
            )
        except FinalReviewV3GovernanceError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": str(error)},
            ) from error
    if not (
        stage_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        or snapshot_claims_v3
        or governance_requires_v3
    ):
        return None
    if stage_attempt.blueprint_source_id != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_v3_blueprint_invalid"},
        )
    try:
        question_source_ids = final_review_v3_question_source_ids(db, stage_attempt)
    except FinalReviewEvidenceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": str(error)},
        ) from error
    _validated_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    return question_source_ids


def _final_review_v3_chapter_practice_evidence(
    db: Session,
    *,
    learning_session: LearningSession,
    prior_attempts: list[StageAttempt],
    stage_source_id: str,
) -> tuple[set[str], set[str], set[str]]:
    attempted_source_ids: set[str] = set()
    prior_correct_source_ids: set[str] = set()
    prior_attempt_ids = [attempt.id for attempt in prior_attempts]
    if prior_attempt_ids:
        for source_id, correct in db.execute(
            select(QuestionAttempt.question_source_id, QuestionAttempt.correct)
            .join(
                StageAttempt,
                and_(
                    QuestionAttempt.stage_attempt_id == StageAttempt.id,
                    QuestionAttempt.user_id == StageAttempt.user_id,
                    QuestionAttempt.course_id == StageAttempt.course_id,
                    QuestionAttempt.content_version_id
                    == StageAttempt.content_version_id,
                    QuestionAttempt.session_id == StageAttempt.session_id,
                    QuestionAttempt.stage_source_id == StageAttempt.stage_source_id,
                ),
            )
            .where(
                StageAttempt.id.in_(prior_attempt_ids),
                QuestionAttempt.user_id == learning_session.user_id,
                QuestionAttempt.course_id == learning_session.course_id,
                QuestionAttempt.content_version_id
                == learning_session.content_version_id,
                QuestionAttempt.stage_source_id == stage_source_id,
            )
        ).tuples():
            attempted_source_ids.add(source_id)
            if correct is True:
                prior_correct_source_ids.add(source_id)

    weak_knowledge_point_source_ids: set[str] = set()
    weak_id_snapshots = db.scalars(
        select(StageAttempt.weak_knowledge_point_source_ids).where(
            StageAttempt.user_id == learning_session.user_id,
            StageAttempt.course_id == learning_session.course_id,
                StageAttempt.content_version_id == learning_session.content_version_id,
                StageAttempt.course_path_binding_id
                == learning_session.course_path_binding_id,
                StageAttempt.path_type == "final_review",
            or_(
                StageAttempt.stage_source_id
                == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                StageAttempt.stage_source_id.startswith(
                    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
                ),
            ),
        )
    )
    for snapshot in weak_id_snapshots:
        weak_knowledge_point_source_ids.update(snapshot or [])
    return (
        prior_correct_source_ids,
        attempted_source_ids,
        weak_knowledge_point_source_ids,
    )


def _final_review_v3_prior_correct_source_ids_by_chapter(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str,
) -> dict[int, set[str]]:
    excluded_by_chapter: dict[int, set[str]] = {}
    for stage_source_id, question_source_id in db.execute(
        select(StageAttempt.stage_source_id, QuestionAttempt.question_source_id)
        .join(
            QuestionAttempt,
            and_(
                QuestionAttempt.stage_attempt_id == StageAttempt.id,
                QuestionAttempt.user_id == StageAttempt.user_id,
                QuestionAttempt.course_id == StageAttempt.course_id,
                QuestionAttempt.content_version_id
                == StageAttempt.content_version_id,
                QuestionAttempt.session_id == StageAttempt.session_id,
                QuestionAttempt.stage_source_id == StageAttempt.stage_source_id,
            ),
        )
        .where(
            StageAttempt.user_id == user_id,
            StageAttempt.course_id == course_id,
            StageAttempt.content_version_id == content_version_id,
            StageAttempt.course_path_binding_id == course_path_binding_id,
            StageAttempt.path_type == "final_review",
            StageAttempt.stage_source_id.startswith(
                FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
            ),
            QuestionAttempt.user_id == user_id,
            QuestionAttempt.course_id == course_id,
            QuestionAttempt.content_version_id == content_version_id,
            QuestionAttempt.stage_source_id == StageAttempt.stage_source_id,
            QuestionAttempt.correct.is_(True),
        )
    ).tuples():
        try:
            chapter_order = int(
                stage_source_id.removeprefix(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)
            )
        except ValueError:
            continue
        excluded_by_chapter.setdefault(chapter_order, set()).add(question_source_id)
    return excluded_by_chapter


def _guard_assessment_dispatch(db: Session, request: Request, user_id: str) -> None:
    """Order a new assessment with this student's already-connected AI send."""
    settings = request.app.state.settings
    eligible = settings.global_qa_enabled and user_id in settings.global_qa_allowed_user_ids
    path = settings.global_qa_memory_journal_file
    if path is None:
        if not eligible:
            return
        raise HTTPException(status_code=503, detail={"code": "global_qa_temporarily_unavailable"})
    try:
        journal = MemoryJournal(path, settings.resolved_auth_token_pepper)
        hold_dispatch_until_transaction_end(
            db, AgentRequestLocks(path.parent), journal.owner_key(user_id),
            existing_only=not eligible,
        )
    except AgentWorkAbsent:
        if not eligible:
            return
        raise HTTPException(
            status_code=503, detail={"code": "global_qa_temporarily_unavailable"}
        ) from None
    except (MemoryJournalError, AgentWorkUnavailable):
        raise HTTPException(
            status_code=503, detail={"code": "global_qa_temporarily_unavailable"}
        ) from None


def _assemble_final_review_attempt(
    db: Session,
    request: Request,
    *,
    learning_session: LearningSession,
) -> StageAssemblyResponse:
    _lock_learning_evidence_scope(
        db,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
    )
    prior_attempts = list(
        db.scalars(
            select(StageAttempt)
            .where(
                StageAttempt.user_id == learning_session.user_id,
                StageAttempt.course_id == learning_session.course_id,
                StageAttempt.content_version_id
                == learning_session.content_version_id,
                StageAttempt.course_path_binding_id
                == learning_session.course_path_binding_id,
                StageAttempt.path_type == "final_review",
                StageAttempt.stage_source_id
                == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            )
            .order_by(StageAttempt.attempt_number, StageAttempt.id)
            .with_for_update()
        )
    )
    open_attempt = next(
        (item for item in prior_attempts if item.completed_at is None),
        None,
    )
    if open_attempt is not None:
        if open_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID:
            snapshot = _validated_final_review_v3_snapshot(
                db,
                request,
                stage_attempt=open_attempt,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stage_attempt_in_progress",
                    "stage_attempt_id": open_attempt.id,
                    "blueprint_source_id": snapshot["blueprint_source_id"],
                    "composition_digest": snapshot["composition_digest"],
                    "question_count": len(open_attempt.question_source_ids),
                    "question_source_ids": snapshot["question_source_ids"],
                    "random_seed": snapshot["random_seed"],
                    "candidate_pool_identity": snapshot[
                        "candidate_pool_identity"
                    ],
                },
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_in_progress",
                "stage_attempt_id": open_attempt.id,
            },
        )
    if prior_attempts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_diagnosis_already_completed"},
        )

    random_seed = secrets.randbits(31)
    try:
        is_v3 = final_review_v3_enabled(
            db,
            content_version_id=learning_session.content_version_id,
        )
    except FinalReviewV3GovernanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": str(error)},
        ) from error
    if is_v3:
        try:
            composition, snapshot = _assemble_final_review_v3_composition(
                db,
                request,
                content_version_id=learning_session.content_version_id,
                random_seed=random_seed,
            )
        except FinalReviewPoolError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "final_review_question_pool_insufficient",
                    "chapter_order": error.chapter_order,
                    "requested": error.requested,
                    "available": error.available,
                },
            ) from error
        except FinalReviewCompositionError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": error.code},
            ) from error
        _guard_assessment_dispatch(db, request, learning_session.user_id)
        stage_attempt = StageAttempt(
            session_id=learning_session.id,
            user_id=learning_session.user_id,
            course_id=learning_session.course_id,
            content_version_id=learning_session.content_version_id,
            course_path_binding_id=learning_session.course_path_binding_id,
            path_type="final_review",
            stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            blueprint_source_id=FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
            attempt_number=1,
            random_seed=random_seed,
            question_source_ids=list(composition.question_source_ids),
            excluded_question_source_ids=[],
            composition_snapshot=snapshot,
        )
        db.add(stage_attempt)
        db.flush()
        return StageAssemblyResponse(
            stage_attempt_id=stage_attempt.id,
            attempt_number=stage_attempt.attempt_number,
            blueprint_source_id=stage_attempt.blueprint_source_id,
            question_count=len(composition.question_source_ids),
            question_source_ids=list(composition.question_source_ids),
            random_seed=random_seed,
            excluded_source_ids=[],
            type_group_counts=_plain_final_review_counts(
                composition.type_group_counts
            ),
            standardized_type_counts=_plain_final_review_counts(
                composition.standardized_type_counts
            ),
            review_band_counts=_plain_final_review_counts(
                composition.review_band_counts
            ),
            estimated_minutes=composition.estimated_minutes,
            composition_digest=composition.composition_digest,
            candidate_pool_identity=snapshot["candidate_pool_identity"],
        )
    chapter_orders = _final_review_chapter_orders(
        db,
        request,
        content_version_id=learning_session.content_version_id,
    )
    try:
        selected = assemble_balanced_final_review_questions(
            _final_review_candidates_by_chapter(
                db,
                request,
                content_version_id=learning_session.content_version_id,
            ),
            chapter_orders=chapter_orders,
            questions_per_chapter=FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
            random_seed=random_seed,
        )
    except FinalReviewPoolError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "final_review_question_pool_insufficient",
                "chapter_order": error.chapter_order,
                "requested": error.requested,
                "available": error.available,
            },
        ) from error
    _guard_assessment_dispatch(db, request, learning_session.user_id)
    stage_attempt = StageAttempt(
        session_id=learning_session.id,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
        content_version_id=learning_session.content_version_id,
        course_path_binding_id=learning_session.course_path_binding_id,
        path_type="final_review",
        stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
        blueprint_source_id=FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
        attempt_number=1,
        random_seed=random_seed,
        question_source_ids=selected,
        excluded_question_source_ids=[],
    )
    db.add(stage_attempt)
    db.flush()
    return StageAssemblyResponse(
        stage_attempt_id=stage_attempt.id,
        attempt_number=stage_attempt.attempt_number,
        blueprint_source_id=stage_attempt.blueprint_source_id,
        question_count=len(selected),
        question_source_ids=selected,
        random_seed=random_seed,
        excluded_source_ids=[],
    )


def _assemble_final_review_chapter_practice(
    db: Session,
    request: Request,
    *,
    learning_session: LearningSession,
    payload: StageAssemblyRequest,
) -> StageAssemblyResponse:
    chapter_order = _final_review_chapter_order_from_stage_source_id(
        payload.stage_source_id
    )
    if payload.chapter_order != chapter_order or payload.question_count is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "final_review_chapter_practice_parameters_required"},
        )
    prior_attempts = list(
        db.scalars(
            select(StageAttempt)
            .where(
                StageAttempt.user_id == learning_session.user_id,
                StageAttempt.course_id == learning_session.course_id,
                StageAttempt.content_version_id
                == learning_session.content_version_id,
                StageAttempt.course_path_binding_id
                == learning_session.course_path_binding_id,
                StageAttempt.path_type == "final_review",
                StageAttempt.stage_source_id == payload.stage_source_id,
            )
            .order_by(StageAttempt.attempt_number, StageAttempt.id)
            .with_for_update()
        )
    )
    open_attempt = next(
        (item for item in prior_attempts if item.completed_at is None),
        None,
    )
    if open_attempt is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_in_progress",
                "stage_attempt_id": open_attempt.id,
            },
        )
    candidates = _final_review_candidates_by_chapter(
        db,
        request,
        content_version_id=learning_session.content_version_id,
    ).get(chapter_order, [])
    try:
        is_v3 = final_review_v3_enabled(
            db,
            content_version_id=learning_session.content_version_id,
        )
    except FinalReviewV3GovernanceError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": str(error)},
        ) from error
    if is_v3:
        (
            prior_correct_source_ids,
            attempted_source_ids,
            weak_knowledge_point_source_ids,
        ) = _final_review_v3_chapter_practice_evidence(
            db,
            learning_session=learning_session,
            prior_attempts=prior_attempts,
            stage_source_id=payload.stage_source_id,
        )
        candidate_source_ids = {candidate.source_id for candidate in candidates}
        effective_excluded_source_ids = (
            prior_correct_source_ids & candidate_source_ids
        )
        available_candidates = [
            candidate
            for candidate in candidates
            if candidate.source_id not in effective_excluded_source_ids
        ]
        available_count = question_candidate_capacity(available_candidates)
        band_capacities = final_review_v3_chapter_band_capacities(
            available_candidates
        )
        if min(band_capacities.values()) < 3:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "final_review_v3_chapter_band_inventory_incomplete",
                    "review_band_counts": band_capacities,
                },
            )
        if payload.question_count > available_count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "final_review_chapter_question_count_exceeds_inventory",
                    "requested": payload.question_count,
                    "available": available_count,
                },
            )
    else:
        available_count = question_candidate_capacity(candidates)
        if payload.question_count > available_count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "final_review_chapter_question_count_exceeds_inventory",
                    "requested": payload.question_count,
                    "available": available_count,
                },
            )
        difficulty_counts = {
            difficulty: sum(
                candidate.difficulty == difficulty for candidate in candidates
            )
            for difficulty in ("基础", "核心", "进阶")
        }
        if not all(difficulty_counts.values()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "final_review_chapter_difficulty_scope_incomplete"},
            )
    random_seed = secrets.randbits(31)
    try:
        selected = (
            assemble_final_review_v3_chapter_practice_questions(
                candidates,
                question_count=payload.question_count,
                random_seed=random_seed,
                excluded_source_ids=effective_excluded_source_ids,
                preferred_knowledge_point_source_ids=weak_knowledge_point_source_ids,
                attempted_source_ids=attempted_source_ids,
            )
            if is_v3
            else assemble_chapter_practice_questions(
                candidates,
                question_count=payload.question_count,
                random_seed=random_seed,
            )
        )
    except FinalReviewPoolError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "final_review_chapter_question_pool_insufficient",
                "requested": error.requested,
                "available": error.available,
            },
        ) from error
    except FinalReviewCompositionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": error.code},
        ) from error
    _guard_assessment_dispatch(db, request, learning_session.user_id)
    stage_attempt = StageAttempt(
        session_id=learning_session.id,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
        content_version_id=learning_session.content_version_id,
        course_path_binding_id=learning_session.course_path_binding_id,
        path_type="final_review",
        stage_source_id=payload.stage_source_id,
        blueprint_source_id=(
            FINAL_REVIEW_V3_CHAPTER_BLUEPRINT_SOURCE_ID
            if is_v3
            else "FINAL-REVIEW-CHAPTER-V1"
        ),
        attempt_number=len(prior_attempts) + 1,
        random_seed=random_seed,
        question_source_ids=selected,
        excluded_question_source_ids=(
            sorted(effective_excluded_source_ids) if is_v3 else []
        ),
    )
    db.add(stage_attempt)
    db.flush()
    return StageAssemblyResponse(
        stage_attempt_id=stage_attempt.id,
        attempt_number=stage_attempt.attempt_number,
        blueprint_source_id=stage_attempt.blueprint_source_id,
        question_count=len(selected),
        question_source_ids=selected,
        random_seed=random_seed,
        excluded_source_ids=(
            sorted(effective_excluded_source_ids) if is_v3 else []
        ),
    )


def _include_prerequisite_knowledge_points(
    db: Session,
    *,
    content_version_id: str,
    knowledge_point_source_ids: set[str],
) -> set[str]:
    if not knowledge_point_source_ids:
        return set()
    source_id_by_id = dict(
        db.execute(
            select(KnowledgePoint.id, KnowledgePoint.source_id).where(
                KnowledgePoint.content_version_id == content_version_id
            )
        )
        .tuples()
        .all()
    )
    prerequisites: dict[str, set[str]] = {}
    for relation in db.scalars(
        select(KnowledgeRelation).where(
            KnowledgeRelation.content_version_id == content_version_id,
            KnowledgeRelation.relation_type.in_(
                ("前置于", "学习先于", "formal", "recommended")
            ),
        )
    ):
        source_id = source_id_by_id.get(relation.from_knowledge_point_id)
        target_id = source_id_by_id.get(relation.to_knowledge_point_id)
        if source_id is not None and target_id is not None:
            prerequisites.setdefault(target_id, set()).add(source_id)
    expanded = set(knowledge_point_source_ids)
    pending = list(knowledge_point_source_ids)
    while pending:
        current = pending.pop()
        for prerequisite in prerequisites.get(current, set()):
            if prerequisite not in expanded:
                expanded.add(prerequisite)
                pending.append(prerequisite)
    return expanded


def _matching_stage_assembly_attempt(
    db: Session,
    learning_session: LearningSession,
    payload: StageAssemblyRequest,
    attempt_id: str,
) -> StageAttempt | None:
    attempt = db.scalar(select(StageAttempt).where(
        StageAttempt.id == attempt_id,
        StageAttempt.user_id == learning_session.user_id,
        StageAttempt.course_id == learning_session.course_id,
        StageAttempt.content_version_id == learning_session.content_version_id,
        StageAttempt.course_path_binding_id == learning_session.course_path_binding_id,
        StageAttempt.stage_source_id == payload.stage_source_id,
    ))
    if attempt is None:
        return None
    owner = db.get(LearningSession, attempt.session_id)
    if (
        owner is None
        or owner.user_id != learning_session.user_id
        or owner.course_id != learning_session.course_id
        or owner.content_version_id != learning_session.content_version_id
        or owner.course_path_binding_id != learning_session.course_path_binding_id
        or owner.stage_source_id not in (None, payload.stage_source_id)
    ):
        return None
    is_final_stage = (
        payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        or payload.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)
    )
    if is_final_stage and (
        resolve_session_path_type(db, learning_session) == "exam_408"
        or resolve_session_path_type(db, owner) == "exam_408"
    ):
        return None
    requested_path = (
        "final_review" if is_final_stage else resolve_session_path_type(db, learning_session)
    )
    owner_path = "final_review" if is_final_stage else resolve_session_path_type(db, owner)
    if attempt.path_type != requested_path or attempt.path_type != owner_path:
        return None
    return attempt


def _raise_stage_assembly_replay(
    db: Session,
    *,
    event: LearningEvent,
    learning_session: LearningSession,
    payload: StageAssemblyRequest,
    fingerprint: str,
) -> None:
    data = event.payload
    if (
        event.event_type != "stage_assembly_request"
        or event.session_id != learning_session.id
        or not isinstance(data, dict)
        or data.get("request_fingerprint") != fingerprint
    ):
        raise HTTPException(409, detail={"code": "client_event_id_conflict"})
    if data.get("cancelled") is True and data.get("stage_attempt_id") is None:
        raise HTTPException(409, detail={"code": "stage_assembly_cancelled"})
    attempt_id = data.get("stage_attempt_id")
    matching_attempt = (
        _matching_stage_assembly_attempt(db, learning_session, payload, attempt_id)
        if isinstance(attempt_id, str)
        else None
    )
    if matching_attempt is None:
        raise HTTPException(409, detail={"code": "stage_assembly_request_invalid"})
    raise HTTPException(409, detail={
        "code": "stage_request_already_assembled", "stage_attempt_id": matching_attempt.id,
    })


def _start_stage_assembly_request(
    db: Session, learning_session: LearningSession, payload: StageAssemblyRequest
) -> LearningEvent | None:
    if payload.client_request_id is None:
        return None
    client_event_id = "stage-assembly:" + str(payload.client_request_id)
    fingerprint = hashlib.sha256(json.dumps(
        payload.model_dump(mode="json", exclude={"client_request_id"}),
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()
    query = select(LearningEvent).where(
        LearningEvent.user_id == learning_session.user_id,
        LearningEvent.client_event_id == client_event_id,
    )
    previous = db.scalar(query)
    if previous is not None:
        _raise_stage_assembly_replay(
            db, event=previous, learning_session=learning_session,
            payload=payload, fingerprint=fingerprint,
        )
    event = LearningEvent(
        session_id=learning_session.id, user_id=learning_session.user_id,
        event_type="stage_assembly_request", client_event_id=client_event_id,
        payload={"request_fingerprint": fingerprint},
    )
    connection = db.connection()
    # sqlite3's legacy mode does not BEGIN for SELECT. Without an explicit
    # outer transaction, releasing the first SAVEPOINT would commit the marker.
    if (
        connection.dialect.name == "sqlite"
        and not connection.connection.driver_connection.in_transaction
    ):
        connection.exec_driver_sql("BEGIN")
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:
        previous = db.scalar(query)
        if previous is None:
            raise
        _raise_stage_assembly_replay(
            db, event=previous, learning_session=learning_session,
            payload=payload, fingerprint=fingerprint,
        )
    return event


def _finish_stage_assembly_request(
    event: LearningEvent | None, result: StageAssemblyResponse
) -> StageAssemblyResponse:
    if event is not None:
        event.payload = {**event.payload, "stage_attempt_id": result.stage_attempt_id}
    return result


def _bind_stage_assembly_to_in_progress(
    db: Session,
    event: LearningEvent | None,
    learning_session: LearningSession,
    payload: StageAssemblyRequest,
    error: HTTPException,
) -> JSONResponse:
    detail = error.detail
    if (
        event is None
        or error.status_code != 409
        or not isinstance(detail, dict)
        or detail.get("code") not in {
            "stage_attempt_in_progress", "remediation_completion_required",
        }
        or not isinstance(detail.get("stage_attempt_id"), str)
    ):
        raise error
    attempt = _matching_stage_assembly_attempt(
        db, learning_session, payload, detail["stage_attempt_id"]
    )
    if attempt is None:
        raise HTTPException(409, detail={"code": "stage_assembly_request_invalid"}) from error
    event.payload = {**event.payload, "stage_attempt_id": attempt.id}
    # Return the original conflict normally so the receipt and any QA accounting
    # commit together; raising here would roll the new association back.
    return JSONResponse(
        status_code=error.status_code, content={"detail": detail}, headers=error.headers,
    )


@router.post("/stages/assemble/fence")
def fence_stage_assembly(
    payload: StageAssemblyRequest,
    db: AssemblyDbSession,
    principal: ShortLivedCurrentPrincipal,
    request: Request,
) -> dict[str, str]:
    """Close an uncertain request, or return the exact attempt that won the race."""
    if payload.client_request_id is None:
        raise HTTPException(422, detail={"code": "stage_request_id_required"})
    require_any_role(principal, "student")
    learning_session = _lock_owned_learning_session_for_write(
        db, principal=principal, request=request, session_id=payload.session_id,
        missing_status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        missing_detail={"code": "learning_session_not_found", "session_id": payload.session_id},
        review_qa_event_type="stage_assembled",
    )
    if (learning_session.stage_source_id is not None
            and learning_session.stage_source_id != payload.stage_source_id):
        raise HTTPException(409, detail={"code": "stage_session_mismatch"})
    if (payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
            or payload.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)):
        final_binding = _require_course_current_write_authority(
            db, principal=principal, request=request, course_id=learning_session.course_id,
            path_type="final_review", review_qa_event_type="stage_assembled",
        )
        if (final_binding.id != learning_session.course_path_binding_id
                or final_binding.content_version_id != learning_session.content_version_id):
            raise HTTPException(409, detail={"code": "content_generation_changed"})
    try:
        event = _start_stage_assembly_request(db, learning_session, payload)
    except HTTPException as error:
        detail = error.detail
        if error.status_code == 409 and isinstance(detail, dict):
            if detail.get("code") == "stage_request_already_assembled":
                return {"status": "assembled", "stage_attempt_id": detail["stage_attempt_id"]}
            if detail.get("code") == "stage_assembly_cancelled":
                return {"status": "cancelled"}
        raise
    if event is None:
        raise HTTPException(422, detail={"code": "stage_request_id_required"})
    event.payload = {**event.payload, "cancelled": True}
    return {"status": "cancelled"}


@router.post(
    "/stages/assemble",
    response_model=StageAssemblyResponse,
    response_model_exclude_none=True,
)
def assemble_stage(
    payload: StageAssemblyRequest,
    db: AssemblyDbSession,
    principal: ShortLivedCurrentPrincipal,
    request: Request,
) -> StageAssemblyResponse | JSONResponse:
    require_any_role(principal, "student")
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=payload.session_id,
        missing_status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        missing_detail={
            "code": "learning_session_not_found",
            "session_id": payload.session_id,
        },
        review_qa_event_type="stage_assembled",
    )
    if (
        learning_session.stage_source_id is not None
        and learning_session.stage_source_id != payload.stage_source_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_session_mismatch",
                "session_stage_source_id": learning_session.stage_source_id,
            },
        )

    if (
        payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        or payload.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)
    ):
        # Unpinned sessions resolve as beginner; the requested final pool must
        # independently satisfy final authority before any attempt is created.
        final_binding = _require_course_current_write_authority(
            db,
            principal=principal,
            request=request,
            course_id=learning_session.course_id,
            path_type="final_review",
            review_qa_event_type="stage_assembled",
        )
        if (
            final_binding.id != learning_session.course_path_binding_id
            or final_binding.content_version_id != learning_session.content_version_id
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "content_generation_changed"},
            )

    assembly_event = _start_stage_assembly_request(db, learning_session, payload)
    if payload.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        try:
            result = _assemble_final_review_attempt(db, request, learning_session=learning_session)
        except HTTPException as error:
            return _bind_stage_assembly_to_in_progress(
                db, assembly_event, learning_session, payload, error
            )
        return _finish_stage_assembly_request(assembly_event, result)
    if payload.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX):
        try:
            result = _assemble_final_review_chapter_practice(
                db, request, learning_session=learning_session, payload=payload,
            )
        except HTTPException as error:
            return _bind_stage_assembly_to_in_progress(
                db, assembly_event, learning_session, payload, error
            )
        return _finish_stage_assembly_request(assembly_event, result)

    stage = _require_learning_stage(
        db,
        learning_session.content_version_id,
        payload.stage_source_id,
    )
    blueprint = db.scalar(
        select(StageBlueprint).where(
            StageBlueprint.content_version_id == learning_session.content_version_id,
            StageBlueprint.stage_id == stage.id,
        )
    )
    if blueprint is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "stage_blueprint_missing",
                "stage_source_id": payload.stage_source_id,
            },
        )
    assembly_path_type = resolve_session_path_type(db, learning_session)
    prior_stage_attempts = list(
        db.scalars(
            select(StageAttempt)
            .where(
                StageAttempt.user_id == learning_session.user_id,
                StageAttempt.course_id == learning_session.course_id,
                StageAttempt.content_version_id
                == learning_session.content_version_id,
                StageAttempt.course_path_binding_id
                == learning_session.course_path_binding_id,
                StageAttempt.path_type == assembly_path_type,
                StageAttempt.stage_source_id == payload.stage_source_id,
            )
            .order_by(StageAttempt.attempt_number, StageAttempt.id)
            .with_for_update()
        )
    )
    open_attempt = next(
        (item for item in prior_stage_attempts if item.completed_at is None),
        None,
    )
    if open_attempt is not None:
        return _bind_stage_assembly_to_in_progress(
            db, assembly_event, learning_session, payload,
            HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stage_attempt_in_progress",
                    "stage_attempt_id": open_attempt.id,
                },
            ),
        )
    if prior_stage_attempts and prior_stage_attempts[-1].passed is True:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_already_passed"},
        )
    maximum_attempts = 1 + blueprint.retest_opportunities
    if len(prior_stage_attempts) >= maximum_attempts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_retest_opportunities_exhausted",
                "maximum_attempts": maximum_attempts,
            },
        )
    if (
        prior_stage_attempts
        and prior_stage_attempts[-1].passed is False
        and _remediation_completion_event(
            db,
            stage_attempt=prior_stage_attempts[-1],
        )
        is None
    ):
        return _bind_stage_assembly_to_in_progress(
            db, assembly_event, learning_session, payload,
            HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "remediation_completion_required",
                    "stage_attempt_id": prior_stage_attempts[-1].id,
                },
            ),
        )
    stage_scope_exists = db.scalar(
        select(LearningStageKnowledgePoint.id)
        .where(
            LearningStageKnowledgePoint.content_version_id
            == learning_session.content_version_id,
            LearningStageKnowledgePoint.stage_id == stage.id,
        )
        .limit(1)
    )
    if stage_scope_exists is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "stage_knowledge_scope_missing",
                "stage_source_id": payload.stage_source_id,
            },
        )
    stage_knowledge_point_source_ids = set(
        db.scalars(
            select(KnowledgePoint.source_id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id
                == learning_session.content_version_id,
                LearningStageKnowledgePoint.stage_id == stage.id,
            )
        )
    )
    weak_knowledge_point_source_ids = (
        set(prior_stage_attempts[-1].weak_knowledge_point_source_ids)
        if prior_stage_attempts
        else stage_knowledge_point_source_ids
    )
    required_review_knowledge_point_source_ids = set(
        blueprint.review_knowledge_point_source_ids or []
    )
    targeted_retest_knowledge_point_source_ids = (
        (
            _include_prerequisite_knowledge_points(
                db,
                content_version_id=learning_session.content_version_id,
                knowledge_point_source_ids=(
                    weak_knowledge_point_source_ids
                    or stage_knowledge_point_source_ids
                ),
            )
            | required_review_knowledge_point_source_ids
        )
        if prior_stage_attempts
        else stage_knowledge_point_source_ids
    )
    pool_knowledge_point_source_ids = (
        stage_knowledge_point_source_ids
        | required_review_knowledge_point_source_ids
        | targeted_retest_knowledge_point_source_ids
    )

    exact_score_pool = set(
        db.scalars(
            select(Question.source_id)
            .join(QuestionGovernance, QuestionGovernance.question_id == Question.id)
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.question_id == Question.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
            )
            .where(
                Question.content_version_id == learning_session.content_version_id,
                Question.review_status == "approved",
                QuestionGovernance.default_pool_eligible.is_(True),
                QuestionKnowledgePoint.is_primary.is_(True),
                Question.standard_answer.is_not(None),
                func.length(func.trim(Question.standard_answer)) > 0,
                func.lower(
                    func.trim(QuestionGovernance.auto_score_eligibility)
                ).in_(("eligible", "是", "true", "yes", "1")),
                KnowledgePoint.content_version_id
                == learning_session.content_version_id,
                KnowledgePoint.source_id.in_(pool_knowledge_point_source_ids),
            )
            .distinct()
        )
    )
    rubric_score_pool = set(
        db.scalars(
            select(Question.source_id)
            .join(QuestionGovernance, QuestionGovernance.question_id == Question.id)
            .join(Rubric, Rubric.question_id == Question.id)
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.question_id == Question.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
            )
            .where(
                Question.content_version_id == learning_session.content_version_id,
                Question.review_status == "approved",
                QuestionGovernance.default_pool_eligible.is_(True),
                QuestionKnowledgePoint.is_primary.is_(True),
                Question.standard_answer.is_not(None),
                func.length(func.trim(Question.standard_answer)) > 0,
                func.lower(
                    func.trim(QuestionGovernance.auto_score_eligibility)
                )
                == "rubric_assisted",
                Rubric.content_version_id == learning_session.content_version_id,
                Rubric.total_points > 0,
                KnowledgePoint.content_version_id
                == learning_session.content_version_id,
                KnowledgePoint.source_id.in_(pool_knowledge_point_source_ids),
            )
            .distinct()
        )
    )
    persisted_exclusions = set(
        db.scalars(
            select(QuestionAttempt.question_source_id)
            .join(
                StageAttempt,
                StageAttempt.id == QuestionAttempt.stage_attempt_id,
            )
            .where(
                QuestionAttempt.user_id == learning_session.user_id,
                QuestionAttempt.course_id == learning_session.course_id,
                QuestionAttempt.content_version_id
                == learning_session.content_version_id,
                QuestionAttempt.stage_source_id == payload.stage_source_id,
                QuestionAttempt.correct.is_(True),
                StageAttempt.path_type == assembly_path_type,
                StageAttempt.course_path_binding_id
                == learning_session.course_path_binding_id,
            )
        )
    )
    effective_exclusions = persisted_exclusions
    random_seed = secrets.randbits(31)
    candidates = _question_candidates(
        db,
        request,
        content_version_id=learning_session.content_version_id,
        source_ids=exact_score_pool | rubric_score_pool,
        path_type=assembly_path_type,
    )
    try:
        question_count = (
            adaptive_retest_question_count(
                policy=blueprint.retest_policy,
                initial_question_count=blueprint.question_count,
                retest_opportunities=blueprint.retest_opportunities,
                pool_capacity=question_candidate_capacity(candidates),
                weak_knowledge_point_count=len(
                    weak_knowledge_point_source_ids
                ),
            )
            if prior_stage_attempts
            else blueprint.question_count
        )
        selected = assemble_blueprint_questions(
            candidates,
            question_count=question_count,
            excluded_source_ids=effective_exclusions,
            random_seed=random_seed,
            type_targets=blueprint_type_targets(
                blueprint.question_type_mix,
                question_count,
            ),
            preferred_knowledge_point_source_ids=(
                targeted_retest_knowledge_point_source_ids
            ),
            required_knowledge_point_source_ids=(
                weak_knowledge_point_source_ids if prior_stage_attempts else set()
            ),
            preferred_difficulty=_preferred_blueprint_difficulty(
                blueprint.difficulty_mix
            ),
        )
    except InsufficientKnowledgeCoverage as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "retest_weak_point_coverage_missing",
                "missing_knowledge_point_source_ids": list(error.missing_source_ids),
            },
        ) from error
    except InsufficientQuestionPool as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "insufficient_no_repeat_pool",
                "requested": error.requested,
                "available": error.available,
            },
        ) from error
    attempt_number = len(prior_stage_attempts) + 1
    _guard_assessment_dispatch(db, request, learning_session.user_id)
    stage_attempt = StageAttempt(
        session_id=learning_session.id,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
        content_version_id=learning_session.content_version_id,
        course_path_binding_id=learning_session.course_path_binding_id,
        path_type=assembly_path_type,
        stage_source_id=payload.stage_source_id,
        blueprint_source_id=blueprint.source_id,
        attempt_number=attempt_number,
        random_seed=random_seed,
        question_source_ids=selected,
        excluded_question_source_ids=sorted(effective_exclusions),
    )
    db.add(stage_attempt)
    db.flush()
    return _finish_stage_assembly_request(
        assembly_event,
        StageAssemblyResponse(
            stage_attempt_id=stage_attempt.id,
            attempt_number=attempt_number,
            blueprint_source_id=blueprint.source_id,
            question_count=question_count,
            question_source_ids=selected,
            random_seed=random_seed,
            excluded_source_ids=sorted(effective_exclusions),
        ),
    )


@router.get(
    "/learning/sessions/{session_id}/stage-attempts/{stage_attempt_id}",
    response_model=StageAttemptDetailRead,
)
def read_stage_attempt(
    session_id: str,
    stage_attempt_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> StageAttemptDetailRead:
    require_any_role(principal, "student")
    learning_session = _require_owned_learning_session(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
    )
    # assemble 的 in-progress 判定按 (user, course, content_version) 全局,
    # 学生换会话恢复作答时会拿到挂在旧 session 的进行中 attempt;
    # 因此这里不再强绑路径 session, 只要求 attempt 与其所属 session 同属本人。
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=stage_attempt_id,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    _require_valid_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    content_version = db.get(
        ContentVersion,
        learning_session.content_version_id,
    )
    if content_version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_attempt_content_version_missing"},
        )
    course = db.get(Course, learning_session.course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_attempt_course_missing"},
        )
    current_path_binding_id: str | None
    if stage_attempt.path_type == "exam_408":
        current_path_binding_id = db.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == course.id,
                CoursePathContentBinding.path_type == "exam_408",
                CoursePathContentBinding.content_version_id == content_version.id,
                CoursePathContentBinding.status == "active",
            ).limit(1)
        )
    else:
        authority = resolve_course_current_authority(
            db,
            user_id=principal.user_id,
            course_id=course.id,
            path_type=type_cast(
                Literal["beginner", "final_review"], stage_attempt.path_type
            ),
        )
        current_path_binding_id = (
            authority.binding_id
            if authority is not None
            and authority.content_version_id == content_version.id
            else None
        )
    replay_review_statuses = ["approved"]
    if stage_attempt.path_type == "beginner" and not (
        current_path_binding_id is not None
        and learning_session.course_path_binding_id == current_path_binding_id
        and stage_attempt.course_path_binding_id == current_path_binding_id
    ):
        # Legacy assigned items stored source-review prose. Read them only in
        # the owner's historical replay; do not normalize rows or new pools.
        replay_review_statuses.extend(
            [
                "资料驱动生成，自动核验通过",
                "资料驱动生成，自动核验通过（非教师签字）",  # noqa: RUF001 - exact legacy value
                "题干、答案与解析已核验",
            ]
        )
    questions_by_source_id = {
        question.source_id: question
        for question in db.scalars(
            select(Question).where(
                Question.content_version_id == learning_session.content_version_id,
                Question.source_id.in_(stage_attempt.question_source_ids),
                Question.review_status.in_(replay_review_statuses),
            )
        )
    }
    attempts_by_question = {
        attempt.question_source_id: attempt
        for attempt in db.scalars(
            select(QuestionAttempt).where(
                QuestionAttempt.stage_attempt_id == stage_attempt.id,
                QuestionAttempt.user_id == principal.user_id,
            )
        )
    }
    assets_by_question: dict[str, list[ContentAsset]] = {}
    for asset in db.scalars(
        select(ContentAsset)
        .where(
            ContentAsset.content_version_id == learning_session.content_version_id,
            ContentAsset.question_source_id.in_(
                stage_attempt.question_source_ids
            ),
            ContentAsset.asset_scope == "question",
            ContentAsset.review_status == "approved",
        )
        .order_by(ContentAsset.question_source_id, ContentAsset.source_id)
    ):
        if asset.question_source_id is not None:
            assets_by_question.setdefault(
                asset.question_source_id,
                [],
            ).append(asset)
    missing_question_ids = [
        source_id
        for source_id in stage_attempt.question_source_ids
        if source_id not in questions_by_source_id
    ]
    if missing_question_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_question_missing",
                "missing_count": len(missing_question_ids),
            },
        )
    questions: list[StageQuestionRead] = []
    weak_chapters_by_point = {
        source_id: chapter
        for source_id, chapter in db.execute(
            select(KnowledgePoint.source_id, KnowledgePoint.chapter).where(
                KnowledgePoint.content_version_id == content_version.id,
                KnowledgePoint.source_id.in_(
                    stage_attempt.weak_knowledge_point_source_ids
                ),
            )
        )
    }
    assets_root = _content_asset_root_for_version(request, content_version)
    for source_id in stage_attempt.question_source_ids:
        question = questions_by_source_id[source_id]
        attempt = attempts_by_question.get(source_id)
        reveal_answer = _can_reveal_stage_question_answer(
            stage_attempt, submitted=attempt is not None
        )
        asset_reads: list[StageAssetRead] = []
        for asset in assets_by_question.get(source_id, []):
            if not reveal_answer and _question_asset_is_answer_material(asset):
                continue
            variants: list[Literal["primary", "supplemental"]] = []
            if _verified_question_asset_file(
                assets_root,
                asset,
                "primary",
            ) is not None:
                variants.append("primary")
            if reveal_answer and (
                _verified_question_asset_file(
                    assets_root,
                    asset,
                    "supplemental",
                )
                is not None
            ):
                variants.append("supplemental")
            if variants:
                asset_reads.append(
                    StageAssetRead(
                        source_id=asset.source_id,
                        asset_type=asset.asset_type,
                        variants=variants,
                    )
                )
        questions.append(
            StageQuestionRead(
                source_id=source_id,
                question_type=question.question_type,
                difficulty=question.difficulty,
                prompt=question.prompt,
                options=question.options,
                response=attempt.response if attempt is not None else None,
                review_status=(
                    attempt.review_status if attempt is not None else "not_submitted"
                ),
                score=(attempt.score if attempt is not None and reveal_answer else None),
                correct=(attempt.correct if attempt is not None and reveal_answer else None),
                standard_answer=question.standard_answer if reveal_answer else None,
                explanation=question.explanation if reveal_answer else None,
                assets=asset_reads,
            )
        )
    return StageAttemptDetailRead(
        stage_attempt_id=stage_attempt.id,
        stage_source_id=stage_attempt.stage_source_id,
        blueprint_source_id=stage_attempt.blueprint_source_id,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        content_version_is_current=(
            current_path_binding_id is not None
            and learning_session.course_path_binding_id == current_path_binding_id
            and stage_attempt.course_path_binding_id == current_path_binding_id
        ),
        attempt_number=stage_attempt.attempt_number,
        question_count=len(stage_attempt.question_source_ids),
        questions=questions,
        score=stage_attempt.score,
        core_score=stage_attempt.core_score,
        passed=stage_attempt.passed,
        weak_knowledge_point_source_ids=(
            stage_attempt.weak_knowledge_point_source_ids
        ),
        weak_chapters=list(
            dict.fromkeys(
                chapter
                for source_id in stage_attempt.weak_knowledge_point_source_ids
                if (chapter := weak_chapters_by_point.get(source_id))
            )
        ),
        completed_at=stage_attempt.completed_at,
    )


@router.get(
    "/learning/sessions/{session_id}/stage-attempts/{stage_attempt_id}"
    "/questions/{question_source_id}/assets/{asset_source_id}/{variant}",
    response_class=FileResponse,
)
def read_assigned_question_asset(
    session_id: str,
    stage_attempt_id: str,
    question_source_id: str,
    asset_source_id: str,
    variant: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> FileResponse:
    require_any_role(principal, "student")
    learning_session = _require_owned_learning_session(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
    )
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=stage_attempt_id,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "assigned_question_asset_not_found"},
        )
    _require_valid_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    if question_source_id not in set(stage_attempt.question_source_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "assigned_question_asset_not_found"},
        )
    approved_question_id = db.scalar(
        select(Question.id).where(
            Question.content_version_id == learning_session.content_version_id,
            Question.source_id == question_source_id,
            Question.review_status == "approved",
        )
    )
    asset = db.scalar(
        select(ContentAsset).where(
            ContentAsset.content_version_id == learning_session.content_version_id,
            ContentAsset.source_id == asset_source_id,
            ContentAsset.question_source_id == question_source_id,
            ContentAsset.asset_scope == "question",
            ContentAsset.review_status == "approved",
        )
    )
    if (
        approved_question_id is None
        or asset is None
        or variant not in {"primary", "supplemental"}
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "assigned_question_asset_not_found"},
        )
    asset_variant: Literal["primary", "supplemental"] = (
        "primary" if variant == "primary" else "supplemental"
    )
    submitted = db.scalar(
        select(QuestionAttempt.id)
        .where(
            QuestionAttempt.stage_attempt_id == stage_attempt.id,
            QuestionAttempt.user_id == principal.user_id,
            QuestionAttempt.question_source_id == question_source_id,
        )
        .limit(1)
    )
    reveal_answer = _can_reveal_stage_question_answer(
        stage_attempt, submitted=submitted is not None
    )
    if not reveal_answer and (
        variant == "supplemental" or _question_asset_is_answer_material(asset)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "assigned_question_asset_not_found"},
        )
    content_version = db.get(ContentVersion, learning_session.content_version_id)
    verified_asset = _verified_question_asset_file(
        (
            _content_asset_root_for_version(request, content_version)
            if content_version is not None
            else None
        ),
        asset,
        asset_variant,
    )
    if verified_asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "assigned_question_asset_not_found"},
        )
    asset_file, media_type, expected_sha256 = verified_asset
    return FileResponse(
        asset_file,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{expected_sha256}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def _require_failed_stage_attempt(
    db: Session,
    *,
    principal: Principal,
    request: Request,
    session_id: str,
    stage_attempt_id: str,
    lock: bool = False,
) -> tuple[LearningSession, StageAttempt, LearningStage]:
    learning_session = _require_owned_learning_session(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
    )
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=stage_attempt_id,
        lock=lock,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    if stage_attempt.completed_at is None or stage_attempt.passed is not False:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "failed_stage_attempt_required"},
        )
    stage = _require_learning_stage(
        db,
        learning_session.content_version_id,
        stage_attempt.stage_source_id,
    )
    return learning_session, stage_attempt, stage


def _remediation_route_order(
    db: Session,
    *,
    stage_attempt: StageAttempt,
    route_rows: list[tuple[RemediationRoute, KnowledgePoint]],
    weakness_evidence: list[WeaknessEvidenceRead],
) -> list[str]:
    """Order existing, directly evidenced weak points; never infer another weakness."""
    points = {point.source_id: point for _, point in route_rows}
    original = [key for key in stage_attempt.weak_knowledge_point_source_ids if key in points]
    if stage_attempt.path_type != "beginner" or len(original) < 2:
        return original
    observed_errors = {
        item.knowledge_point_source_id
        for item in weakness_evidence
        if item.below_weakness_line_count > 0
    }
    eligible = {
        point.id: point
        for point in points.values()
        if point.source_id in observed_errors
        and point.content_version_id == stage_attempt.content_version_id
        and point.review_status == "approved"
    }
    if len(eligible) < 2:
        return original
    relations = list(db.scalars(select(KnowledgeRelation).where(
        KnowledgeRelation.content_version_id == stage_attempt.content_version_id,
        KnowledgeRelation.review_status == "approved",
        KnowledgeRelation.relation_type.in_(("前置于", "学习先于", "formal")),
        KnowledgeRelation.from_knowledge_point_id.in_(eligible),
        KnowledgeRelation.to_knowledge_point_id.in_(eligible),
    )))
    if not relations:
        return original
    # One internal ordering group preserves evidence priority for unrelated
    # routes. Only the existing approved prerequisites can constrain that order.
    roadmap_points = [
        RoadmapPointInput(key, points[key].name, "remediation", None,
                          points[key].node_type, position)
        for position, key in enumerate(original)
    ]
    roadmap_relations = [
        RoadmapRelationInput(relation.source_id,
                             eligible[relation.from_knowledge_point_id].source_id,
                             eligible[relation.to_knowledge_point_id].source_id,
                             relation.relation_type)
        for relation in relations
    ]
    try:
        roadmap = build_stage_roadmap(roadmap_points, roadmap_relations)
    except RoadmapBuildError as error:
        if error.code != "formal_relation_cycle":
            raise
        return original
    return list(roadmap.ordered_source_ids)


def _remediation_plan_response(
    db: Session,
    *,
    stage_attempt: StageAttempt,
    stage: LearningStage,
) -> RemediationPlanRead:
    weak_source_ids = set(stage_attempt.weak_knowledge_point_source_ids)
    weakness_evidence = _stage_weakness_evidence(db, stage_attempt=stage_attempt)
    evidence_by_source_id = {
        item.knowledge_point_source_id: item for item in weakness_evidence
    }
    route_rows = (
        list(
            db.execute(
                select(RemediationRoute, KnowledgePoint)
                .join(
                    KnowledgePoint,
                    KnowledgePoint.id == RemediationRoute.knowledge_point_id,
                )
                .where(
                    RemediationRoute.content_version_id
                    == stage_attempt.content_version_id,
                    RemediationRoute.stage_id == stage.id,
                    RemediationRoute.rule_status == "approved",
                    KnowledgePoint.content_version_id
                    == stage_attempt.content_version_id,
                    KnowledgePoint.source_id.in_(weak_source_ids),
                )
                .order_by(KnowledgePoint.source_id, RemediationRoute.source_id)
            ).tuples()
        )
        if weak_source_ids
        else []
    )
    route_rows_by_source_id: dict[
        str,
        list[tuple[RemediationRoute, KnowledgePoint]],
    ] = {}
    for route, point in route_rows:
        route_rows_by_source_id.setdefault(point.source_id, []).append(
            (route, point)
        )
    ordered_route_rows = [
        route_row
        for source_id in _remediation_route_order(
            db, stage_attempt=stage_attempt, route_rows=route_rows,
            weakness_evidence=weakness_evidence,
        )
        for route_row in route_rows_by_source_id.get(source_id, [])
    ]
    return RemediationPlanRead(
        stage_attempt_id=stage_attempt.id,
        stage_source_id=stage_attempt.stage_source_id,
        fallback_action=stage.failure_action,
        weak_knowledge_point_source_ids=(
            stage_attempt.weak_knowledge_point_source_ids
        ),
        routes=[
            RemediationRouteRead(
                source_id=route.source_id,
                knowledge_point_source_id=point.source_id,
                knowledge_point_name=point.name,
                weakness_description=route.weakness_description,
                steps=route.steps,
                completion_standard=route.completion_standard,
                retest_strategy=route.retest_strategy,
                evidence=evidence_by_source_id.get(point.source_id),
            )
            for route, point in ordered_route_rows
        ],
        acknowledged=(
            _remediation_completion_event(db, stage_attempt=stage_attempt)
            is not None
        ),
    )


def _evaluate_final_review_chapter_practice(
    db: Session,
    *,
    learning_session: LearningSession,
    stage_attempt: StageAttempt,
) -> StageEvaluationResponse:
    if stage_attempt.completed_at is not None:
        return _stage_evaluation_response(
            db,
            stage_attempt,
            retest_opportunities=0,
        )
    attempts = list(
        db.scalars(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt.id)
            .order_by(QuestionAttempt.question_source_id)
        )
    )
    if {item.question_source_id for item in attempts} != set(
        stage_attempt.question_source_ids
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_incomplete",
                "expected_count": len(stage_attempt.question_source_ids),
                "recorded_count": len(attempts),
            },
        )
    mappings = _question_scoring_mappings_batch(
        db,
        learning_session.content_version_id,
        [item.question_source_id for item in attempts],
    )
    evidence = []
    for attempt in attempts:
        if attempt.score is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "stage_attempt_contains_unscored_question"},
            )
        evidence.append(
            ScoredEvidence(
                score=attempt.score,
                knowledge_point_source_ids=tuple(
                    source_id for source_id, _, _ in mappings[attempt.question_source_id]
                ),
                core=any(
                    primary for _, primary, _ in mappings[attempt.question_source_id]
                ),
                weight=max(
                    1.0,
                    sum(weight for _, _, weight in mappings[attempt.question_source_id]),
                ),
            )
        )
    result = evaluate_stage(evidence, FINAL_REVIEW_PASS_LINE, None)
    stage_attempt.score = result.score
    stage_attempt.core_score = result.core_score
    stage_attempt.passed = result.passed
    stage_attempt.weak_knowledge_point_source_ids = list(
        result.weak_knowledge_point_source_ids
    )
    stage_attempt.evaluation_version = result.evaluation_version
    stage_attempt.completed_at = datetime.now(UTC)
    db.add(
        LearningEvent(
            session_id=learning_session.id,
            user_id=learning_session.user_id,
            event_type="stage_evaluated",
            payload={
                "stage_attempt_id": stage_attempt.id,
                "stage_source_id": stage_attempt.stage_source_id,
                "passed": result.passed,
                "evaluation_version": result.evaluation_version,
                "weakness_evidence": [
                    {
                        "knowledge_point_source_id": item.knowledge_point_source_id,
                        "weighted_average_score": item.weighted_average_score,
                        "evidence_count": item.evidence_count,
                        "below_weakness_line_count": item.below_weakness_line_count,
                    }
                    for item in result.weakness_evidence
                ],
            },
        )
    )
    db.flush()
    return _stage_evaluation_response(db, stage_attempt, retest_opportunities=0)


def _evaluate_final_review_attempt(
    db: Session,
    request: Request,
    *,
    learning_session: LearningSession,
    stage_attempt: StageAttempt,
) -> StageEvaluationResponse:
    if stage_attempt.blueprint_source_id not in {
        FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
        FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_blueprint_mismatch"},
        )
    validated_v3_question_ids = _require_valid_final_review_v3_snapshot(
        db,
        request,
        stage_attempt=stage_attempt,
    )
    v3_expected_question_ids = (
        set(validated_v3_question_ids)
        if validated_v3_question_ids is not None
        else None
    )
    if stage_attempt.completed_at is not None:
        return _stage_evaluation_response(
            db,
            stage_attempt,
            retest_opportunities=0,
        )

    stage_knowledge_point_source_ids = set(
        db.scalars(
            select(KnowledgePoint.source_id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id
                == KnowledgePoint.id,
            )
            .join(
                LearningStage,
                LearningStage.id == LearningStageKnowledgePoint.stage_id,
            )
            .where(
                KnowledgePoint.content_version_id
                == learning_session.content_version_id,
                KnowledgePoint.review_status == "approved",
                LearningStageKnowledgePoint.content_version_id
                == learning_session.content_version_id,
                LearningStage.content_version_id
                == learning_session.content_version_id,
                LearningStage.parameter_status == "approved",
                LearningStage.source_id.in_(_final_review_stage_scope(request)),
            )
        )
    )
    if not stage_knowledge_point_source_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "final_review_knowledge_scope_missing"},
        )

    attempts = list(
        db.scalars(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt.id)
            .order_by(QuestionAttempt.question_source_id)
        )
    )
    expected_question_ids = (
        v3_expected_question_ids
        if v3_expected_question_ids is not None
        else set(stage_attempt.question_source_ids)
    )
    actual_question_ids = {item.question_source_id for item in attempts}
    if actual_question_ids != expected_question_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_incomplete",
                "expected_count": len(expected_question_ids),
                "recorded_count": len(actual_question_ids),
            },
        )
    if stage_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID:
        try:
            v3_evidence = load_final_review_v3_evidence(
                db,
                stage_attempt=stage_attempt,
            )
        except FinalReviewEvidenceError as error:
            if str(error) in {
                "authoritative_evidence_incomplete",
                "authoritative_review_status_invalid",
            }:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"code": "stage_attempt_contains_unreviewed_question"},
                ) from None
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "final_review_v3_evidence_invalid"},
            ) from error
        if v3_evidence.weighted_average_score is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "final_review_v3_evidence_missing"},
            )
        stage_attempt.score = v3_evidence.weighted_average_score
        stage_attempt.core_score = v3_evidence.weighted_average_score
        stage_attempt.passed = v3_evidence.weighted_average_score >= FINAL_REVIEW_PASS_LINE
        stage_attempt.weak_knowledge_point_source_ids = [
            item.knowledge_point_source_id
            for item in v3_evidence.weak_knowledge_points[:3]
        ]
        stage_attempt.evaluation_version = STAGE_EVALUATION_VERSION
        stage_attempt.completed_at = datetime.now(UTC)
        _apply_deferred_diagnostic_learning_evidence(db, learning_session, attempts)
        db.add(
            LearningEvent(
                session_id=learning_session.id,
                user_id=learning_session.user_id,
                event_type="stage_evaluated",
                payload={
                    "stage_attempt_id": stage_attempt.id,
                    "stage_source_id": stage_attempt.stage_source_id,
                    "passed": stage_attempt.passed,
                    "evaluation_version": stage_attempt.evaluation_version,
                    "weakness_evidence": [
                        {
                            "knowledge_point_source_id": item.knowledge_point_source_id,
                            "weighted_average_score": item.weighted_average_score,
                            "evidence_count": item.evidence_count,
                            "below_weakness_line_count": item.error_count,
                        }
                        for item in v3_evidence.weak_knowledge_points[:3]
                    ],
                    "final_review_v3_evidence": {
                        "weighted_average_score": v3_evidence.weighted_average_score,
                        "evidence_weight": v3_evidence.evidence_weight,
                        "evidence_count": v3_evidence.evidence_count,
                        "chapters": [
                            {
                                "chapter_order": item.chapter_order,
                                "weighted_average_score": item.weighted_average_score,
                                "evidence_weight": item.evidence_weight,
                                "error_count": item.error_count,
                                "evidence_count": item.evidence_count,
                            }
                            for item in v3_evidence.weak_chapters
                        ],
                        "knowledge_points": [
                            {
                                "knowledge_point_source_id": item.knowledge_point_source_id,
                                "chapter_order": item.chapter_order,
                                "weighted_average_score": item.weighted_average_score,
                                "evidence_weight": item.evidence_weight,
                                "error_count": item.error_count,
                                "evidence_count": item.evidence_count,
                            }
                            for item in v3_evidence.weak_knowledge_points
                        ],
                    },
                },
            )
        )
        db.flush()
        return _stage_evaluation_response(
            db,
            stage_attempt,
            retest_opportunities=0,
        )
    scoring_mappings: dict[str, list[tuple[str, bool, float]]] | None = None
    evidence: list[ScoredEvidence] = []
    for attempt in attempts:
        if attempt.review_status == "pending_teacher":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stage_attempt_contains_unreviewed_question",
                    "attempt_id": attempt.id,
                },
            )
        if attempt.score is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "stage_attempt_contains_unscored_question"},
            )
        if scoring_mappings is None:
            scoring_mappings = _question_scoring_mappings_batch(
                db,
                learning_session.content_version_id,
                [item.question_source_id for item in attempts],
            )
        mappings = scoring_mappings[attempt.question_source_id]
        score = attempt.score
        evidence.append(
            ScoredEvidence(
                score=score,
                knowledge_point_source_ids=tuple(
                    source_id
                    for source_id, _, _ in mappings
                    if source_id in stage_knowledge_point_source_ids
                ),
                core=any(is_primary for _, is_primary, _ in mappings),
                weight=max(1.0, sum(weight for _, _, weight in mappings)),
            )
        )
    result = evaluate_stage(evidence, FINAL_REVIEW_PASS_LINE, None)
    stage_attempt.score = result.score
    stage_attempt.core_score = result.core_score
    stage_attempt.passed = result.passed
    stage_attempt.weak_knowledge_point_source_ids = list(
        result.weak_knowledge_point_source_ids
    )
    stage_attempt.evaluation_version = result.evaluation_version
    stage_attempt.completed_at = datetime.now(UTC)
    _apply_deferred_diagnostic_learning_evidence(db, learning_session, attempts)
    db.add(
        LearningEvent(
            session_id=learning_session.id,
            user_id=learning_session.user_id,
            event_type="stage_evaluated",
            payload={
                "stage_attempt_id": stage_attempt.id,
                "stage_source_id": stage_attempt.stage_source_id,
                "passed": result.passed,
                "evaluation_version": result.evaluation_version,
                "weakness_evidence": [
                    {
                        "knowledge_point_source_id": (
                            item.knowledge_point_source_id
                        ),
                        "weighted_average_score": (
                            item.weighted_average_score
                        ),
                        "evidence_count": item.evidence_count,
                        "below_weakness_line_count": (
                            item.below_weakness_line_count
                        ),
                    }
                    for item in result.weakness_evidence
                ],
            },
        )
    )
    db.flush()
    return _stage_evaluation_response(
        db,
        stage_attempt,
        retest_opportunities=0,
    )


def _apply_deferred_diagnostic_learning_evidence(
    db: Session,
    learning_session: LearningSession,
    attempts: list[QuestionAttempt],
) -> None:
    for attempt in attempts:
        if attempt.score is None or not attempt.scoring_evidence.get("learning_evidence_deferred"):
            continue
        apply_authoritative_question_score(
            db, learning_session=learning_session, attempt=attempt,
            performance=attempt.score,
            wrong_answer_reason=(
                "teacher_authoritative_score_below_threshold"
                if attempt.review_status in {"teacher_approved", "teacher_overridden"}
                else "model_rubric_below_threshold"
                if attempt.scoring_method == "model_auto_accepted"
                else "server_exact_mismatch"
            ),
        )
        # Autoflush is disabled; another question can share the same point.
        # Flush its evidence before the next scoped lookup in this batch.
        db.flush()
        complete_rechecks_for_authoritative_attempt(db, attempt=attempt)


@router.post("/stages/evaluate", response_model=StageEvaluationResponse)
def evaluate_stage_attempt(
    payload: StageEvaluationRequest,
    db: AssemblyDbSession,
    principal: ShortLivedCurrentPrincipal,
    request: Request,
) -> StageEvaluationResponse:
    require_any_role(principal, "student")
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=payload.session_id,
        missing_status_code=status.HTTP_404_NOT_FOUND,
        missing_detail={"code": "learning_session_not_found"},
        review_qa_event_type="stage_evaluated",
    )
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=payload.stage_attempt_id,
        lock=True,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    if stage_attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        return _evaluate_final_review_attempt(
            db,
            request,
            learning_session=learning_session,
            stage_attempt=stage_attempt,
        )
    if stage_attempt.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX):
        return _evaluate_final_review_chapter_practice(
            db,
            learning_session=learning_session,
            stage_attempt=stage_attempt,
        )
    stage = _require_learning_stage(
        db,
        learning_session.content_version_id,
        stage_attempt.stage_source_id,
    )
    blueprint = db.scalar(
        select(StageBlueprint).where(
            StageBlueprint.content_version_id == learning_session.content_version_id,
            StageBlueprint.stage_id == stage.id,
            StageBlueprint.source_id == stage_attempt.blueprint_source_id,
        )
    )
    if blueprint is None or blueprint.parameter_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "approved_stage_blueprint_missing"},
        )
    if stage_attempt.completed_at is not None:
        return _stage_evaluation_response(
            db,
            stage_attempt,
            retest_opportunities=blueprint.retest_opportunities,
        )

    stage_knowledge_point_source_ids = set(
        db.scalars(
            select(KnowledgePoint.source_id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id
                == KnowledgePoint.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id
                == learning_session.content_version_id,
                LearningStageKnowledgePoint.stage_id == stage.id,
            )
        )
    )
    if not stage_knowledge_point_source_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_knowledge_scope_missing",
                "stage_source_id": stage_attempt.stage_source_id,
            },
        )

    attempts = list(
        db.scalars(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt.id)
            .order_by(QuestionAttempt.question_source_id)
        )
    )
    expected_question_ids = set(stage_attempt.question_source_ids)
    actual_question_ids = {item.question_source_id for item in attempts}
    if actual_question_ids != expected_question_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stage_attempt_incomplete",
                "expected_count": len(expected_question_ids),
                "recorded_count": len(actual_question_ids),
            },
        )
    scoring_mappings: dict[str, list[tuple[str, bool, float]]] | None = None
    evidence: list[ScoredEvidence] = []
    for attempt in attempts:
        if attempt.review_status == "pending_teacher":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stage_attempt_contains_unreviewed_question",
                    "attempt_id": attempt.id,
                },
            )
        if attempt.score is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "stage_attempt_contains_unscored_question"},
            )
        if scoring_mappings is None:
            scoring_mappings = _question_scoring_mappings_batch(
                db,
                learning_session.content_version_id,
                [item.question_source_id for item in attempts],
            )
        mappings = scoring_mappings[attempt.question_source_id]
        score = attempt.score
        evidence.append(
            ScoredEvidence(
                score=score,
                knowledge_point_source_ids=tuple(
                    source_id
                    for source_id, _, _ in mappings
                    if source_id in stage_knowledge_point_source_ids
                ),
                core=any(is_primary for _, is_primary, _ in mappings),
                weight=max(1.0, sum(weight for _, _, weight in mappings)),
            )
        )
    result = evaluate_stage(
        evidence,
        blueprint.pass_line,
        blueprint.core_floor,
    )
    stage_attempt.score = result.score
    stage_attempt.core_score = result.core_score
    stage_attempt.passed = result.passed
    stage_attempt.weak_knowledge_point_source_ids = list(
        result.weak_knowledge_point_source_ids
    )
    stage_attempt.evaluation_version = result.evaluation_version
    stage_attempt.completed_at = datetime.now(UTC)
    db.add(
        LearningEvent(
            session_id=learning_session.id,
            user_id=learning_session.user_id,
            event_type="stage_evaluated",
            payload={
                "stage_attempt_id": stage_attempt.id,
                "stage_source_id": stage_attempt.stage_source_id,
                "passed": result.passed,
                "evaluation_version": result.evaluation_version,
                "weakness_evidence": [
                    {
                        "knowledge_point_source_id": (
                            item.knowledge_point_source_id
                        ),
                        "weighted_average_score": item.weighted_average_score,
                        "evidence_count": item.evidence_count,
                        "below_weakness_line_count": (
                            item.below_weakness_line_count
                        ),
                    }
                    for item in result.weakness_evidence
                ],
            },
        )
    )
    db.flush()
    return _stage_evaluation_response(
        db,
        stage_attempt,
        retest_opportunities=blueprint.retest_opportunities,
    )


@router.get(
    "/learning/sessions/{session_id}/remediation/{stage_attempt_id}",
    response_model=RemediationPlanRead,
)
def read_remediation_plan(
    session_id: str,
    stage_attempt_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> RemediationPlanRead:
    require_any_role(principal, "student")
    _, stage_attempt, stage = _require_failed_stage_attempt(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
        stage_attempt_id=stage_attempt_id,
    )
    return _remediation_plan_response(
        db,
        stage_attempt=stage_attempt,
        stage=stage,
    )


@router.post(
    "/learning/sessions/{session_id}/remediation/{stage_attempt_id}/complete",
    response_model=RemediationCompletionRead,
)
def complete_remediation(
    session_id: str,
    stage_attempt_id: str,
    payload: RemediationComplete,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> RemediationCompletionRead:
    require_any_role(principal, "student")
    learning_session = _lock_owned_learning_session_for_write(
        db,
        principal=principal,
        request=request,
        session_id=session_id,
        missing_status_code=status.HTTP_404_NOT_FOUND,
        missing_detail={"code": "learning_session_not_found"},
        review_qa_event_type="remediation_completed",
    )
    stage_attempt = _stage_attempt_for_learning_context(
        db,
        learning_session=learning_session,
        principal=principal,
        stage_attempt_id=stage_attempt_id,
        lock=True,
    )
    if stage_attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "stage_attempt_not_found"},
        )
    if stage_attempt.completed_at is None or stage_attempt.passed is not False:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "failed_stage_attempt_required"},
        )
    event_with_client_id = db.scalar(
        select(LearningEvent).where(
            LearningEvent.user_id == principal.user_id,
            LearningEvent.client_event_id == payload.client_event_id,
        )
    )
    if event_with_client_id is not None:
        if (
            event_with_client_id.event_type != "remediation_completed"
            or event_with_client_id.payload.get("stage_attempt_id")
            != stage_attempt.id
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "client_event_id_conflict"},
            )
        return RemediationCompletionRead(
            event_id=event_with_client_id.id,
            stage_attempt_id=stage_attempt.id,
            status="completed",
        )
    existing_completion = _remediation_completion_event(
        db,
        stage_attempt=stage_attempt,
    )
    if existing_completion is not None:
        return RemediationCompletionRead(
            event_id=existing_completion.id,
            stage_attempt_id=stage_attempt.id,
            status="completed",
        )
    event = LearningEvent(
        session_id=learning_session.id,
        user_id=principal.user_id,
        event_type="remediation_completed",
        client_event_id=payload.client_event_id,
        payload={
            "stage_attempt_id": stage_attempt.id,
            "stage_source_id": stage_attempt.stage_source_id,
        },
    )
    db.add(event)
    db.flush()
    return RemediationCompletionRead(
        event_id=event.id,
        stage_attempt_id=stage_attempt.id,
        status="completed",
    )


def _stage_weakness_evidence(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> list[WeaknessEvidenceRead]:
    if stage_attempt.evaluation_version == "stage-eval-v1":
        return []
    if stage_attempt.evaluation_version != STAGE_EVALUATION_VERSION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_evidence_invalid"},
        )
    matching_events = list(
        db.scalars(
            select(LearningEvent)
            .where(
                LearningEvent.user_id == stage_attempt.user_id,
                LearningEvent.event_type == "stage_evaluated",
                LearningEvent.payload["stage_attempt_id"].as_string()
                == stage_attempt.id,
            )
            .order_by(LearningEvent.occurred_at, LearningEvent.id)
            .limit(2)
        )
    )
    if len(matching_events) != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_evidence_invalid"},
        )
    raw_evidence = matching_events[0].payload.get("weakness_evidence")
    if not isinstance(raw_evidence, list):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_evidence_invalid"},
        )
    try:
        evidence = [
            WeaknessEvidenceRead.model_validate(item) for item in raw_evidence
        ]
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_evidence_invalid"},
        ) from error
    if (
        len(evidence) > 3
        or [item.knowledge_point_source_id for item in evidence]
        != stage_attempt.weak_knowledge_point_source_ids
        or (
            stage_attempt.blueprint_source_id
            != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
            and any(item.below_weakness_line_count < 1 for item in evidence)
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_evidence_invalid"},
        )
    return evidence


def _stage_evaluation_response(
    db: Session,
    stage_attempt: StageAttempt,
    *,
    retest_opportunities: int,
) -> StageEvaluationResponse:
    if stage_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID:
        try:
            validate_final_review_v3_completed_event(
                db,
                stage_attempt=stage_attempt,
            )
        except FinalReviewEvidenceError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": str(error)},
            ) from error
    if stage_attempt.score is None or stage_attempt.passed is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "stage_evaluation_result_missing"},
        )
    return StageEvaluationResponse(
        score=stage_attempt.score,
        core_score=stage_attempt.core_score,
        passed=stage_attempt.passed,
        weak_knowledge_point_source_ids=stage_attempt.weak_knowledge_point_source_ids,
        weakness_evidence=_stage_weakness_evidence(
            db,
            stage_attempt=stage_attempt,
        ),
        evaluation_version=stage_attempt.evaluation_version,
        retests_remaining=remaining_retest_opportunities(
            retest_opportunities=retest_opportunities,
            attempts_used=stage_attempt.attempt_number,
            latest_passed=stage_attempt.passed,
        ),
    )
