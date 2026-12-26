"""Summarize explicit self-study evidence without disclosing answer text."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from itertools import groupby
from typing import Any

from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from os_agent_system.core.config import Settings
from os_agent_system.core.security import Principal
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    Enrollment,
    LearningStage,
    Role,
    StageBlueprint,
    TeacherProgressCohortGrant,
    User,
    UserRole,
)
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.learning.course_current_authority import (
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    StageAttempt,
)
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, SchoolFinalBank
from os_agent_system.modules.learning.school_final_progress import EVENT_TYPE, TOPIC_EVENT_TYPE
from os_agent_system.modules.pilot.learning_access import journal_withdrawn_users
from os_agent_system.modules.pilot.models import DataDeletionRequest, PilotConsentEvent


@dataclass(frozen=True)
class FinalProgressSummary:
    completed_topic_ids: tuple[str, ...]
    topic_total: int
    answered_questions: int
    checked_questions: int
    has_topic_records: bool
    has_saved_practice: bool
    has_older_bank_records: bool
    has_unreadable_records: bool
    last_activity_at: datetime | None


@dataclass(frozen=True)
class BeginnerProgressSummary:
    total_stages: int
    practice_started_stages: int
    assessed_stages: int
    passed_stages: int
    has_saved_reading_position: bool


class TeacherFinalStudentRead(BaseModel):
    student_reference: str
    student_number: str | None = None
    full_name: str | None = None
    summary: FinalProgressSummary | None = None
    beginner: BeginnerProgressSummary | None = None


class TeacherFinalProgressRead(BaseModel):
    course_id: str
    cohort_code: str
    cohorts: list[str]
    registered_total: int
    visible_total: int
    offset: int
    limit: int
    topic_total: int
    question_total: int
    topics: list[dict[str, str]]
    students: list[TeacherFinalStudentRead]


def _timestamp(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def allowed_teacher_progress_cohorts(db: Session, *, teacher_id: str, course_id: str) -> list[str]:
    return list(db.scalars(
        select(TeacherProgressCohortGrant.cohort_code)
        .where(TeacherProgressCohortGrant.teacher_id == teacher_id,
               TeacherProgressCohortGrant.course_id == course_id)
        .order_by(TeacherProgressCohortGrant.cohort_code)
    ))


def summarize_final_progress(
    events: Iterable[LearningEvent], *, course_id: str, bank: SchoolFinalBank
) -> FinalProgressSummary:
    """Count self-marks and questions ever checked; neither is a correctness score.

    Each saved practice event is an append-only snapshot. Union checked question
    IDs across snapshots, so selecting a new paper does not erase earlier evidence.
    Completion markers instead use the latest revision per topic so undo works.
    """
    topic_ids = {topic.id for topic in bank.topics}
    question_ids = {question.id for question in bank.questions}
    marked: dict[str, tuple[int, datetime, str, bool]] = {}
    answered: set[str] = set()
    checked: set[str] = set()
    has_topic_records = False
    has_saved_practice = False
    has_older_bank_records = False
    has_unreadable_records = False
    last_activity: datetime | None = None
    for event in events:
        if event.event_type not in {EVENT_TYPE, TOPIC_EVENT_TYPE}:
            continue
        payload: Any = event.payload
        if not isinstance(payload, dict) or payload.get("course_id") != course_id:
            continue
        occurred = _timestamp(event.occurred_at)
        last_activity = max(last_activity, occurred) if last_activity else occurred
        if payload.get("bank_sha256") != BANK_SHA256:
            has_older_bank_records = True
            continue
        if event.event_type == TOPIC_EVENT_TYPE:
            topic = payload.get("topic_id")
            revision = payload.get("revision")
            completed = payload.get("completed")
            if (
                not isinstance(topic, str)
                or topic not in topic_ids
                or type(revision) is not int
                or revision < 1
                or type(completed) is not bool
            ):
                has_unreadable_records = True
                continue
            candidate = (revision, occurred, event.id or "", completed)
            has_topic_records = True
            if topic not in marked or candidate[:3] > marked[topic][:3]:
                marked[topic] = candidate
            continue
        has_saved_practice = True
        snapshot = payload.get("snapshot")
        if not isinstance(snapshot, dict):
            has_unreadable_records = True
            continue
        ids = snapshot.get("question_ids")
        responses = snapshot.get("responses")
        if not isinstance(ids, list) or not isinstance(responses, dict):
            has_unreadable_records = True
            continue
        selected = {item for item in ids if isinstance(item, str)}
        for question_id, answer in responses.items():
            # Optional variants are valid saved work but not part of the 59-question bank.
            if question_id not in question_ids:
                if not str(question_id).startswith("SF-VARIANT-"):
                    has_unreadable_records = True
                continue
            if question_id not in selected or not isinstance(answer, dict):
                has_unreadable_records = True
                continue
            text, was_checked = answer.get("answer"), answer.get("checked")
            if not isinstance(text, str) or type(was_checked) is not bool:
                has_unreadable_records = True
                continue
            if text.strip():
                answered.add(question_id)
                if was_checked:
                    checked.add(question_id)
            elif was_checked:
                has_unreadable_records = True
    return FinalProgressSummary(
        completed_topic_ids=tuple(sorted(topic for topic, value in marked.items() if value[3])),
        topic_total=len(topic_ids),
        answered_questions=len(answered),
        checked_questions=len(checked),
        has_topic_records=has_topic_records,
        has_saved_practice=has_saved_practice,
        has_older_bank_records=has_older_bank_records,
        has_unreadable_records=has_unreadable_records,
        last_activity_at=last_activity,
    )


def _beginner_progress(
    db: Session, *, principal: Principal, course_id: str, stage_scope: tuple[str, ...],
    student_ids: list[str],
) -> dict[str, BeginnerProgressSummary]:
    if not student_ids:
        return {}
    authority = resolve_course_current_authority(
        db, user_id=principal.user_id, course_id=course_id, path_type="beginner",
    )
    if authority is None or authority.access_mode != "public":
        return {}
    stage_ids = set(db.scalars(
        select(LearningStage.source_id)
        .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
        .where(LearningStage.content_version_id == authority.content_version_id,
               LearningStage.parameter_status == "approved",
               StageBlueprint.content_version_id == authority.content_version_id,
               StageBlueprint.parameter_status == "approved",
               LearningStage.source_id.in_(stage_scope)),
    ))
    if not stage_ids:
        return {}
    saved_reading = set(db.scalars(select(LearningPath.user_id).where(
        LearningPath.user_id.in_(student_ids), LearningPath.course_id == course_id,
        LearningPath.path_type == "beginner",
        LearningPath.course_path_binding_id == authority.binding_id,
        LearningPath.content_version_id == authority.content_version_id,
        LearningPath.current_stage_source_id.in_(stage_ids),
        LearningPath.current_knowledge_point_source_id.is_not(None),
    )))
    latest: dict[str, dict[str, bool | None]] = {user_id: {} for user_id in student_ids}
    for user_id, stage_id, finished, passed in db.execute(
        select(StageAttempt.user_id, StageAttempt.stage_source_id,
               StageAttempt.completed_at, StageAttempt.passed)
        .join(LearningSession, LearningSession.id == StageAttempt.session_id)
        .where(
            StageAttempt.user_id.in_(student_ids), StageAttempt.course_id == course_id,
            StageAttempt.path_type == "beginner", StageAttempt.stage_source_id.in_(stage_ids),
            StageAttempt.course_path_binding_id == authority.binding_id,
            StageAttempt.content_version_id == authority.content_version_id,
            LearningSession.user_id == StageAttempt.user_id, LearningSession.course_id == course_id,
            LearningSession.course_path_binding_id == authority.binding_id,
            LearningSession.content_version_id == authority.content_version_id,
        ).order_by(StageAttempt.attempt_number, StageAttempt.id)
    ):
        by_stage = latest[user_id]
        by_stage.setdefault(stage_id, None)
        if finished is not None and passed is not None:
            by_stage[stage_id] = passed
    return {
        user_id: BeginnerProgressSummary(
            total_stages=len(stage_ids), practice_started_stages=len(by_stage),
            assessed_stages=sum(result is not None for result in by_stage.values()),
            passed_stages=sum(result is True for result in by_stage.values()),
            has_saved_reading_position=user_id in saved_reading,
        )
        for user_id, by_stage in latest.items()
    }


def load_teacher_final_progress(
    db: Session, *, principal: Principal, course_id: str, bank: SchoolFinalBank,
    settings: Settings, offset: int, limit: int,
    cohort_code: str, allowed_cohorts: list[str], beginner_stage_scope: tuple[str, ...],
) -> TeacherFinalProgressRead:
    """Return current class evidence without answer bodies or email."""
    latest_consent_id = (
        select(PilotConsentEvent.id)
        .where(PilotConsentEvent.user_id == Enrollment.user_id)
        .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc())
        .limit(1).correlate(Enrollment).scalar_subquery()
    )
    qa_account = select(ContentReviewQaAuthorization.id).where(
        ContentReviewQaAuthorization.course_id == course_id,
        ContentReviewQaAuthorization.user_id == Enrollment.user_id,
    ).exists()
    deleting = select(DataDeletionRequest.id).where(
        DataDeletionRequest.user_id == Enrollment.user_id,
        DataDeletionRequest.status.in_(("pending", "in_progress")),
    ).exists()
    student_role = select(UserRole.id).join(Role, Role.id == UserRole.role_id).where(
        UserRole.user_id == Enrollment.user_id, Role.code == "student",
        or_(and_(UserRole.scope_type == "system", UserRole.scope_id.is_(None)),
            and_(UserRole.scope_type == "course", UserRole.scope_id == course_id)),
    ).exists()
    registered = (
        select(Enrollment.user_id)
        .join(User, User.id == Enrollment.user_id)
        .where(
            Enrollment.course_id == course_id, Enrollment.cohort_code == cohort_code,
            Enrollment.status == "active",
            User.status == "active", User.deleted_at.is_(None), ~qa_account, student_role,
        )
    )
    total = db.scalar(select(func.count()).select_from(registered.subquery())) or 0
    eligible = registered.where(
        ~select(PilotConsentEvent.id).where(
            PilotConsentEvent.id == latest_consent_id,
            PilotConsentEvent.decision == "withdrawn",
        ).correlate(Enrollment).exists(),
        ~deleting,
    )
    eligible_ids = list(db.scalars(eligible.order_by(Enrollment.user_id)))
    withdrawn = journal_withdrawn_users(settings, eligible_ids)
    visible_ids = [user_id for user_id in eligible_ids if user_id not in withdrawn]
    student_ids = visible_ids[offset:offset + limit]
    identity_api = IdentityDatabaseApi(db)
    identities = identity_api.teacher_roster_identities(
        user_id=principal.user_id, access_token_id=principal.access_token_id,
        course_id=course_id, student_ids=student_ids,
        cohort_code=cohort_code,
    )
    matched_ids = list(identities)
    beginner = _beginner_progress(
        db, principal=principal, course_id=course_id, stage_scope=beginner_stage_scope,
        student_ids=matched_ids,
    )
    summaries: dict[str, FinalProgressSummary] = {}
    if matched_ids:
        events = db.scalars(
            select(LearningEvent).where(
                LearningEvent.user_id.in_(matched_ids),
                LearningEvent.event_type.in_((EVENT_TYPE, TOPIC_EVENT_TYPE)),
                LearningEvent.payload["course_id"].as_string() == course_id,
            ).order_by(LearningEvent.user_id).execution_options(yield_per=200)
        )
        for student_id, grouped in groupby(events, key=lambda item: item.user_id):
            summaries[student_id] = summarize_final_progress(
                grouped, course_id=course_id, bank=bank
            )
    empty = summarize_final_progress([], course_id=course_id, bank=bank)
    # A withdrawal, class transfer or revocation may have committed while aggregating.
    identities = identity_api.teacher_roster_identities(
        user_id=principal.user_id, access_token_id=principal.access_token_id, course_id=course_id,
        student_ids=matched_ids, cohort_code=cohort_code,
    )
    withdrawn = journal_withdrawn_users(settings, identities)
    students = []
    for student_id in student_ids:
        identity = identities.get(student_id)
        if identity is not None and student_id not in withdrawn:
            students.append(
                TeacherFinalStudentRead(
                    student_reference=sha256(f"{course_id}:{student_id}".encode()).hexdigest()[:12],
                    student_number=identity[0], full_name=identity[1],
                    summary=asdict(summaries.get(student_id, empty)),
                    beginner=beginner.get(student_id),
                )
            )
    return TeacherFinalProgressRead(
        course_id=course_id, cohort_code=cohort_code, cohorts=allowed_cohorts,
        registered_total=total, visible_total=len(visible_ids) - len(withdrawn),
        offset=offset, limit=limit, topic_total=len(bank.topics),
        question_total=len(bank.questions),
        topics=[{"id": topic.id, "title": topic.title} for topic in bank.topics], students=students,
    )
