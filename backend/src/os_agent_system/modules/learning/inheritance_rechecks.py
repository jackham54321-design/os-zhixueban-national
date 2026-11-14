from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecheckAssignment,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceRecord,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    QuestionAttempt,
    StageAttempt,
)


class MasteryInheritanceRecheckAssignmentError(ValueError):
    pass


@dataclass(frozen=True)
class StudentRecheckAssignment:
    course_id: str
    content_version_label: str
    knowledge_point_name: str
    target_knowledge_point_source_id: str
    stage_source_id: str
    due_at: datetime
    status: str
    target_content_version_is_current: bool
    cancellation_reason_code: str | None


@dataclass(frozen=True)
class TeacherStudentRecheckPlan:
    review_key: str
    disposition_id: str
    source_content_version_label: str
    target_content_version_label: str
    target_knowledge_point_name: str
    reason_code: str
    eligible_learner_count: int
    assigned_learner_count: int
    completed_learner_count: int
    cancelled_learner_count: int
    due_at: datetime | None
    status: str


_AUTHORITATIVE_RECHECK_REVIEW_STATUSES = frozenset(
    {"not_required", "teacher_approved", "teacher_overridden", "auto_accepted"}
)


def create_mastery_inheritance_recheck_assignment_run(
    db: Session,
    *,
    course_id: str,
    review_key: str,
    disposition_id: str,
    teacher_user_id: str,
    client_event_id: str,
    due_at: datetime,
) -> tuple[MasteryInheritanceRecheckAssignmentRun, bool]:
    review = db.scalar(
        select(MasteryInheritanceReview)
        .where(
            MasteryInheritanceReview.course_id == course_id,
            MasteryInheritanceReview.review_key == review_key,
        )
        .with_for_update()
    )
    if review is None:
        raise LookupError("mastery inheritance review not found")
    disposition = _load_current_disposition(db, review_id=review.id)
    if disposition is None:
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck disposition is missing"
        )
    if disposition.id != disposition_id or disposition.action != "student_recheck":
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck disposition is not current"
        )
    normalized_due_at = _as_utc(due_at)
    if normalized_due_at <= utc_now():
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck due time must be in the future"
        )
    target_binding = _require_current_target_version(
        db,
        course_id=course_id,
        target_content_version_id=review.target_content_version_id,
    )
    if (
        review.course_path_binding_id != target_binding.id
        or disposition.course_path_binding_id != target_binding.id
    ):
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck review generation is not current"
        )
    existing_for_event = db.scalar(
        select(MasteryInheritanceRecheckAssignmentRun)
        .where(
            MasteryInheritanceRecheckAssignmentRun.review_disposition_id
            == disposition.id,
            MasteryInheritanceRecheckAssignmentRun.client_event_id == client_event_id,
        )
        .with_for_update()
    )
    if existing_for_event is not None:
        if (
            _as_utc(existing_for_event.due_at) == normalized_due_at
            and existing_for_event.course_path_binding_id == target_binding.id
        ):
            return existing_for_event, True
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck assignment event conflicts"
        )
    existing_for_disposition = db.scalar(
        select(MasteryInheritanceRecheckAssignmentRun)
        .where(
            MasteryInheritanceRecheckAssignmentRun.review_disposition_id
            == disposition.id
        )
        .with_for_update()
    )
    if existing_for_disposition is not None:
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck assignment already exists"
        )
    stage_source_id = _require_target_learning_stage(
        db,
        target_content_version_id=review.target_content_version_id,
        target_knowledge_point_source_id=review.target_knowledge_point_source_id,
    )
    eligible_user_ids = _eligible_student_ids(db, review=review)
    assignment_run = MasteryInheritanceRecheckAssignmentRun(
        review_disposition_id=disposition.id,
        course_id=course_id,
        course_path_binding_id=target_binding.id,
        target_content_version_id=review.target_content_version_id,
        target_knowledge_point_source_id=review.target_knowledge_point_source_id,
        stage_source_id=stage_source_id,
        client_event_id=client_event_id,
        due_at=normalized_due_at,
        status="assigned",
        eligible_learner_count=len(eligible_user_ids),
        assigned_learner_count=len(eligible_user_ids),
        assigned_by_user_id=teacher_user_id,
    )
    db.add(assignment_run)
    db.flush()
    for user_id in eligible_user_ids:
        db.add(
            MasteryInheritanceRecheckAssignment(
                assignment_run_id=assignment_run.id,
                user_id=user_id,
                course_id=course_id,
                course_path_binding_id=target_binding.id,
                target_content_version_id=review.target_content_version_id,
                target_knowledge_point_source_id=(
                    review.target_knowledge_point_source_id
                ),
                stage_source_id=stage_source_id,
                status="assigned",
            )
        )
    db.add(
        AuditEvent(
            actor_user_id=teacher_user_id,
            action="learning.mastery_inheritance.student_recheck_assigned",
            outcome="succeeded",
            resource_type="mastery_inheritance_recheck_assignment_run",
            resource_id=assignment_run.id,
            request_id=new_id(),
            details={
                "course_id": course_id,
                "review_key": review_key,
                "review_disposition_id": disposition.id,
                "target_content_version_id": review.target_content_version_id,
                "course_path_binding_id": target_binding.id,
                "target_knowledge_point_source_id": (
                    review.target_knowledge_point_source_id
                ),
                "due_at": normalized_due_at.isoformat(),
                "eligible_learner_count": len(eligible_user_ids),
                "assigned_learner_count": len(eligible_user_ids),
            },
        )
    )
    return assignment_run, False


def load_student_recheck_assignments(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str,
) -> list[StudentRecheckAssignment]:
    rows = db.execute(
        select(
            MasteryInheritanceRecheckAssignment.course_id,
            ContentVersion.label,
            KnowledgePoint.name,
            MasteryInheritanceRecheckAssignment.target_knowledge_point_source_id,
            MasteryInheritanceRecheckAssignment.stage_source_id,
            MasteryInheritanceRecheckAssignmentRun.due_at,
            MasteryInheritanceRecheckAssignment.status,
            MasteryInheritanceRecheckAssignment.target_content_version_id,
            MasteryInheritanceRecheckAssignment.course_path_binding_id,
            MasteryInheritanceRecheckAssignmentRun.course_path_binding_id,
            MasteryInheritanceRecheckAssignment.cancellation_reason_code,
        )
        .join(
            MasteryInheritanceRecheckAssignmentRun,
            MasteryInheritanceRecheckAssignment.assignment_run_id
            == MasteryInheritanceRecheckAssignmentRun.id,
        )
        .join(
            MasteryInheritanceReviewDisposition,
            MasteryInheritanceReviewDisposition.id
            == MasteryInheritanceRecheckAssignmentRun.review_disposition_id,
        )
        .join(
            MasteryInheritanceReview,
            MasteryInheritanceReview.id
            == MasteryInheritanceReviewDisposition.review_id,
        )
        .join(
            ContentVersion,
            ContentVersion.id
            == MasteryInheritanceRecheckAssignment.target_content_version_id,
        )
        .join(
            KnowledgePoint,
            and_(
                KnowledgePoint.content_version_id
                == MasteryInheritanceRecheckAssignment.target_content_version_id,
                KnowledgePoint.source_id
                == MasteryInheritanceRecheckAssignment.target_knowledge_point_source_id,
            ),
        )
        .where(
            MasteryInheritanceRecheckAssignment.user_id == user_id,
            MasteryInheritanceRecheckAssignment.course_id == course_id,
            MasteryInheritanceRecheckAssignment.course_path_binding_id
            == course_path_binding_id,
            MasteryInheritanceRecheckAssignmentRun.course_path_binding_id
            == course_path_binding_id,
            MasteryInheritanceReviewDisposition.course_path_binding_id
            == course_path_binding_id,
            MasteryInheritanceReview.course_path_binding_id == course_path_binding_id,
            MasteryInheritanceRecheckAssignment.target_content_version_id
            == content_version_id,
            MasteryInheritanceRecheckAssignmentRun.target_content_version_id
            == content_version_id,
            MasteryInheritanceReview.target_content_version_id == content_version_id,
            MasteryInheritanceRecheckAssignmentRun.status == "assigned",
        )
        .order_by(
            MasteryInheritanceRecheckAssignmentRun.due_at,
            MasteryInheritanceRecheckAssignment.id,
        )
    )
    return [
        StudentRecheckAssignment(
            course_id=course_id_value,
            content_version_label=content_version_label,
            knowledge_point_name=knowledge_point_name,
            target_knowledge_point_source_id=target_source_id,
            stage_source_id=stage_source_id,
            due_at=_as_utc(due_at),
            status=status,
            target_content_version_is_current=(
            target_content_version_id == content_version_id
            and assignment_binding_id == course_path_binding_id
            and run_binding_id == course_path_binding_id
            ),
            cancellation_reason_code=cancellation_reason_code,
        )
        for (
            course_id_value,
            content_version_label,
            knowledge_point_name,
            target_source_id,
            stage_source_id,
            due_at,
            status,
            target_content_version_id,
            assignment_binding_id,
            run_binding_id,
            cancellation_reason_code,
        ) in rows
    ]


def count_ready_student_rechecks_by_course(
    db: Session,
    *,
    courses: list[Course],
) -> dict[str, int]:
    """Count ``ready_to_assign`` student rechecks per course, in one batch.

    Matches the semantics of
    ``sum(1 for plan in load_teacher_student_recheck_plans(...)
    if plan.status == "ready_to_assign")`` using batched ``IN (...)``
    lookups instead of a per-review query loop.
    """
    course_ids = [course.id for course in courses]
    if not course_ids:
        return {}
    reviews = list(
        db.scalars(
            select(MasteryInheritanceReview)
            .where(MasteryInheritanceReview.course_id.in_(course_ids))
            .order_by(MasteryInheritanceReview.reviewed_at, MasteryInheritanceReview.id)
        )
    )
    if not reviews:
        return {course_id: 0 for course_id in course_ids}
    review_ids = [review.id for review in reviews]
    dispositions = list(
        db.scalars(
            select(MasteryInheritanceReviewDisposition)
            .where(MasteryInheritanceReviewDisposition.review_id.in_(review_ids))
            .order_by(
                MasteryInheritanceReviewDisposition.decided_at.desc(),
                MasteryInheritanceReviewDisposition.id.desc(),
            )
        )
    )
    latest_by_review: dict[str, MasteryInheritanceReviewDisposition] = {}
    for disposition in dispositions:
        latest_by_review.setdefault(disposition.review_id, disposition)
    disposition_ids = [
        disposition.id for disposition in latest_by_review.values()
    ]
    course_by_id = {course.id: course for course in courses}
    active_binding_rows = list(
        db.execute(
            select(
                CoursePathContentBinding.id,
                CoursePathContentBinding.course_id,
                CoursePathContentBinding.content_version_id,
                ContentVersion,
            )
            .join(Course, Course.id == CoursePathContentBinding.course_id)
            .join(
                ContentVersion,
                ContentVersion.id == CoursePathContentBinding.content_version_id,
            )
            .where(
                CoursePathContentBinding.course_id.in_(course_ids),
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
                Course.current_content_version_id
                == CoursePathContentBinding.content_version_id,
            )
        ).tuples()
    )
    active_binding_ids = {
        (course_id, content_version_id): binding_id
        for binding_id, course_id, content_version_id, _ in active_binding_rows
    }
    versions = {
        version.id: version
        for _, _, _, version in active_binding_rows
    }
    target_version_ids = tuple(versions)
    current_run_disposition_ids: set[str] = set()
    stale_run_disposition_ids: set[str] = set()
    for disposition_id, course_id, target_version_id, binding_id in db.execute(
        select(
            MasteryInheritanceRecheckAssignmentRun.review_disposition_id,
            MasteryInheritanceRecheckAssignmentRun.course_id,
            MasteryInheritanceRecheckAssignmentRun.target_content_version_id,
            MasteryInheritanceRecheckAssignmentRun.course_path_binding_id,
        ).where(
            MasteryInheritanceRecheckAssignmentRun.review_disposition_id.in_(
                disposition_ids
            )
        )
    ).tuples():
        if active_binding_ids.get((course_id, target_version_id)) == binding_id:
            current_run_disposition_ids.add(disposition_id)
        else:
            stale_run_disposition_ids.add(disposition_id)
    approved_stage_point_ids: set[str] = set(
        db.scalars(
            select(LearningStageKnowledgePoint.knowledge_point_id)
            .join(
                LearningStage,
                LearningStage.id == LearningStageKnowledgePoint.stage_id,
            )
            .where(
                LearningStage.content_version_id.in_(target_version_ids),
                LearningStage.parameter_status == "approved",
            )
        )
    )
    points = {
        (point.content_version_id, point.source_id): point
        for point in db.scalars(
            select(KnowledgePoint)
            .where(KnowledgePoint.content_version_id.in_(target_version_ids))
        )
    }
    counts: dict[str, int] = {course_id: 0 for course_id in course_ids}
    for review in reviews:
        the_disposition = latest_by_review.get(review.id)
        if the_disposition is None or the_disposition.action != "student_recheck":
            continue
        course = course_by_id.get(review.course_id)
        if course is None:
            continue
        target = versions.get(review.target_content_version_id)
        expected_binding_id = active_binding_ids.get(
            (review.course_id, review.target_content_version_id)
        )
        if (
            course.current_content_version_id != review.target_content_version_id
            or target is None
            or target.status != "published"
            or target.validation_status != "ready"
            or expected_binding_id is None
            or review.course_path_binding_id != expected_binding_id
            or the_disposition.course_path_binding_id != expected_binding_id
        ):
            continue
        target_point = points.get(
            (
                review.target_content_version_id,
                review.target_knowledge_point_source_id,
            )
        )
        if (
            target_point is None
            or target_point.review_status != "approved"
            or target_point.id not in approved_stage_point_ids
        ):
            continue
        if the_disposition.id in stale_run_disposition_ids:
            continue
        if the_disposition.id not in current_run_disposition_ids:
            counts[review.course_id] = counts.get(review.course_id, 0) + 1
    return counts


def load_teacher_student_recheck_plans(
    db: Session,
    *,
    course_id: str,
) -> list[TeacherStudentRecheckPlan]:
    course = db.get(Course, course_id)
    if course is None:
        return []
    reviews = list(
        db.scalars(
            select(MasteryInheritanceReview)
            .where(MasteryInheritanceReview.course_id == course_id)
            .order_by(MasteryInheritanceReview.reviewed_at, MasteryInheritanceReview.id)
        )
    )
    plans: list[TeacherStudentRecheckPlan] = []
    for review in reviews:
        disposition = _read_current_disposition(db, review_id=review.id)
        if disposition is None or disposition.action != "student_recheck":
            continue
        source = db.get(ContentVersion, review.source_content_version_id)
        target = db.get(ContentVersion, review.target_content_version_id)
        point = db.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == review.target_content_version_id,
                KnowledgePoint.source_id == review.target_knowledge_point_source_id,
            )
        )
        if source is None or target is None or point is None:
            continue
        expected_binding_id = _current_target_binding_id(
            db,
            course_id=course_id,
            target_content_version_id=review.target_content_version_id,
        )
        if (
            expected_binding_id is None
            or review.course_path_binding_id != expected_binding_id
            or disposition.course_path_binding_id != expected_binding_id
        ):
            continue
        assignment_run = db.scalar(
            select(MasteryInheritanceRecheckAssignmentRun).where(
                MasteryInheritanceRecheckAssignmentRun.review_disposition_id
                == disposition.id,
                MasteryInheritanceRecheckAssignmentRun.course_path_binding_id
                == expected_binding_id,
            )
        )
        if assignment_run is not None and not _assignment_run_is_current(
            db,
            assignment_run=assignment_run,
        ):
            continue
        if assignment_run is not None:
            status_counts: dict[str, int] = {
                status: count
                for status, count in db.execute(
                    select(
                        MasteryInheritanceRecheckAssignment.status,
                        func.count(MasteryInheritanceRecheckAssignment.id),
                    )
                    .where(
                        MasteryInheritanceRecheckAssignment.assignment_run_id
                        == assignment_run.id,
                        MasteryInheritanceRecheckAssignment.course_path_binding_id
                        == expected_binding_id,
                    )
                    .group_by(MasteryInheritanceRecheckAssignment.status)
                ).all()
            }
            plans.append(
                TeacherStudentRecheckPlan(
                    review_key=review.review_key,
                    disposition_id=disposition.id,
                    source_content_version_label=source.label,
                    target_content_version_label=target.label,
                    target_knowledge_point_name=point.name,
                    reason_code=review.reason_code,
                    eligible_learner_count=assignment_run.eligible_learner_count,
                    assigned_learner_count=assignment_run.assigned_learner_count,
                    completed_learner_count=status_counts.get("completed", 0),
                    cancelled_learner_count=status_counts.get("cancelled", 0),
                    due_at=_as_utc(assignment_run.due_at),
                    status="assigned",
                )
            )
            continue
        status = "ready_to_assign"
        if not _target_is_assignable(
            db,
            course=course,
            review=review,
            target_point=point,
        ):
            status = "unavailable"
        eligible_learner_count = len(_eligible_student_ids(db, review=review))
        plans.append(
            TeacherStudentRecheckPlan(
                review_key=review.review_key,
                disposition_id=disposition.id,
                source_content_version_label=source.label,
                target_content_version_label=target.label,
                target_knowledge_point_name=point.name,
                reason_code=review.reason_code,
                eligible_learner_count=eligible_learner_count,
                assigned_learner_count=0,
                completed_learner_count=0,
                cancelled_learner_count=0,
                due_at=None,
                status=status,
            )
        )
    return plans


def complete_rechecks_for_authoritative_attempt(
    db: Session,
    *,
    attempt: QuestionAttempt,
) -> int:
    if (
        attempt.correct is not True
        or attempt.review_status not in _AUTHORITATIVE_RECHECK_REVIEW_STATUSES
    ):
        return 0
    attempted_at = _as_utc(attempt.attempted_at)
    stage_attempt = db.scalar(
        select(StageAttempt)
        .where(
            StageAttempt.id == attempt.stage_attempt_id,
            StageAttempt.session_id == attempt.session_id,
            StageAttempt.user_id == attempt.user_id,
            StageAttempt.course_id == attempt.course_id,
            StageAttempt.content_version_id == attempt.content_version_id,
        )
        .with_for_update()
    )
    if stage_attempt is None or stage_attempt.course_path_binding_id is None:
        return 0
    assignments = list(
        db.scalars(
            select(MasteryInheritanceRecheckAssignment)
            .join(
                MasteryInheritanceRecheckAssignmentRun,
                MasteryInheritanceRecheckAssignment.assignment_run_id
                == MasteryInheritanceRecheckAssignmentRun.id,
            )
            .join(
                MasteryInheritanceReviewDisposition,
                MasteryInheritanceReviewDisposition.id
                == MasteryInheritanceRecheckAssignmentRun.review_disposition_id,
            )
            .join(
                MasteryInheritanceReview,
                MasteryInheritanceReview.id
                == MasteryInheritanceReviewDisposition.review_id,
            )
            .join(
                CoursePathContentBinding,
                CoursePathContentBinding.id == stage_attempt.course_path_binding_id,
            )
            .join(Course, Course.id == CoursePathContentBinding.course_id)
            .where(
                MasteryInheritanceRecheckAssignment.user_id == attempt.user_id,
                MasteryInheritanceRecheckAssignment.course_id == attempt.course_id,
                MasteryInheritanceRecheckAssignment.target_content_version_id
                == attempt.content_version_id,
                MasteryInheritanceRecheckAssignment.course_path_binding_id
                == stage_attempt.course_path_binding_id,
                MasteryInheritanceRecheckAssignmentRun.course_path_binding_id
                == stage_attempt.course_path_binding_id,
                MasteryInheritanceReviewDisposition.course_path_binding_id
                == stage_attempt.course_path_binding_id,
                MasteryInheritanceReview.course_path_binding_id
                == stage_attempt.course_path_binding_id,
                CoursePathContentBinding.course_id == attempt.course_id,
                CoursePathContentBinding.content_version_id
                == attempt.content_version_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
                Course.current_content_version_id == attempt.content_version_id,
                MasteryInheritanceRecheckAssignment.status == "assigned",
                MasteryInheritanceRecheckAssignment.assigned_at <= attempted_at,
            )
            .with_for_update(of=MasteryInheritanceRecheckAssignment)
        )
    )
    completed = [
        assignment
        for assignment in assignments
        if assignment.target_knowledge_point_source_id
        in attempt.knowledge_point_source_ids
    ]
    if not completed:
        return 0
    completed_at = utc_now()
    for assignment in completed:
        assignment.status = "completed"
        assignment.completed_at = completed_at
        assignment.completion_attempt_id = attempt.id
    db.add(
        AuditEvent(
            actor_user_id=attempt.user_id,
            action="learning.mastery_inheritance.student_recheck_completed",
            outcome="succeeded",
            resource_type="question_attempt",
            resource_id=attempt.id,
            request_id=new_id(),
            details={
                "course_id": attempt.course_id,
                "content_version_id": attempt.content_version_id,
                "course_path_binding_id": stage_attempt.course_path_binding_id,
                "completed_assignment_count": len(completed),
            },
        )
    )
    return len(completed)


def cancel_uncompleted_rechecks_for_superseded_disposition(
    db: Session,
    *,
    superseded_disposition_id: str,
    actor_user_id: str,
) -> int:
    assignments = list(
        db.scalars(
            select(MasteryInheritanceRecheckAssignment)
            .join(
                MasteryInheritanceRecheckAssignmentRun,
                MasteryInheritanceRecheckAssignment.assignment_run_id
                == MasteryInheritanceRecheckAssignmentRun.id,
            )
            .where(
                MasteryInheritanceRecheckAssignmentRun.review_disposition_id
                == superseded_disposition_id,
                MasteryInheritanceRecheckAssignment.status == "assigned",
            )
            .with_for_update(of=MasteryInheritanceRecheckAssignment)
        )
    )
    return _cancel_recheck_assignments(
        db,
        assignments=assignments,
        actor_user_id=actor_user_id,
        cancellation_reason_code="disposition_superseded",
    )


def cancel_uncompleted_rechecks_for_replaced_course_version(
    db: Session,
    *,
    course_id: str,
    current_content_version_id: str,
    actor_user_id: str,
) -> int:
    assignments = list(
        db.scalars(
            select(MasteryInheritanceRecheckAssignment)
            .where(
                MasteryInheritanceRecheckAssignment.course_id == course_id,
                MasteryInheritanceRecheckAssignment.status == "assigned",
                MasteryInheritanceRecheckAssignment.target_content_version_id
                != current_content_version_id,
            )
            .with_for_update()
        )
    )
    return _cancel_recheck_assignments(
        db,
        assignments=assignments,
        actor_user_id=actor_user_id,
        cancellation_reason_code="target_version_not_current",
    )


def _cancel_recheck_assignments(
    db: Session,
    *,
    assignments: list[MasteryInheritanceRecheckAssignment],
    actor_user_id: str,
    cancellation_reason_code: str,
) -> int:
    if not assignments:
        return 0
    cancelled_at = utc_now()
    for assignment in assignments:
        assignment.status = "cancelled"
        assignment.cancelled_at = cancelled_at
        assignment.cancellation_reason_code = cancellation_reason_code
    course_ids = {assignment.course_id for assignment in assignments}
    db.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action="learning.mastery_inheritance.student_recheck_cancelled",
            outcome="succeeded",
            resource_type="mastery_inheritance_recheck_assignment",
            resource_id=assignments[0].id,
            request_id=new_id(),
            details={
                "course_ids": sorted(course_ids),
                "cancelled_assignment_count": len(assignments),
                "cancellation_reason_code": cancellation_reason_code,
            },
        )
    )
    return len(assignments)


def _load_current_disposition(
    db: Session,
    *,
    review_id: str,
) -> MasteryInheritanceReviewDisposition | None:
    return db.scalar(
        select(MasteryInheritanceReviewDisposition)
        .where(MasteryInheritanceReviewDisposition.review_id == review_id)
        .order_by(
            MasteryInheritanceReviewDisposition.decided_at.desc(),
            MasteryInheritanceReviewDisposition.id.desc(),
        )
        .with_for_update()
    )


def _read_current_disposition(
    db: Session,
    *,
    review_id: str,
) -> MasteryInheritanceReviewDisposition | None:
    return db.scalar(
        select(MasteryInheritanceReviewDisposition)
        .where(MasteryInheritanceReviewDisposition.review_id == review_id)
        .order_by(
            MasteryInheritanceReviewDisposition.decided_at.desc(),
            MasteryInheritanceReviewDisposition.id.desc(),
        )
    )


def _require_current_target_version(
    db: Session,
    *,
    course_id: str,
    target_content_version_id: str,
) -> CoursePathContentBinding:
    course = db.get(Course, course_id)
    version = db.get(ContentVersion, target_content_version_id)
    binding = db.scalar(
        select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.content_version_id == target_content_version_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
        )
    )
    if (
        course is None
        or course.current_content_version_id != target_content_version_id
        or version is None
        or version.status != "published"
        or version.validation_status != "ready"
        or binding is None
    ):
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck target is not current"
        )
    return binding


def _current_target_binding_id(
    db: Session,
    *,
    course_id: str,
    target_content_version_id: str,
) -> str | None:
    """Return the active generation only when it is still the course pointer."""
    return db.scalar(
        select(CoursePathContentBinding.id)
        .join(Course, Course.id == CoursePathContentBinding.course_id)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.content_version_id == target_content_version_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
            Course.current_content_version_id == target_content_version_id,
        )
        .limit(1)
    )


def _assignment_run_is_current(
    db: Session,
    *,
    assignment_run: MasteryInheritanceRecheckAssignmentRun,
) -> bool:
    if assignment_run.course_path_binding_id is None:
        return False
    return (
        db.scalar(
            select(CoursePathContentBinding.id)
            .join(Course, Course.id == CoursePathContentBinding.course_id)
            .join(
                ContentVersion,
                ContentVersion.id == CoursePathContentBinding.content_version_id,
            )
            .where(
                CoursePathContentBinding.id
                == assignment_run.course_path_binding_id,
                CoursePathContentBinding.course_id == assignment_run.course_id,
                CoursePathContentBinding.content_version_id
                == assignment_run.target_content_version_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
                Course.current_content_version_id
                == assignment_run.target_content_version_id,
                ContentVersion.status == "published",
                ContentVersion.validation_status == "ready",
            )
        )
        is not None
    )


def _require_target_learning_stage(
    db: Session,
    *,
    target_content_version_id: str,
    target_knowledge_point_source_id: str,
) -> str:
    target_point = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == target_content_version_id,
            KnowledgePoint.source_id == target_knowledge_point_source_id,
            KnowledgePoint.review_status == "approved",
        )
    )
    if target_point is None:
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck target point is unavailable"
        )
    stage_source_id = db.scalar(
        select(LearningStage.source_id)
        .join(
            LearningStageKnowledgePoint,
            LearningStageKnowledgePoint.stage_id == LearningStage.id,
        )
        .where(
            LearningStage.content_version_id == target_content_version_id,
            LearningStage.parameter_status == "approved",
            LearningStageKnowledgePoint.knowledge_point_id == target_point.id,
        )
        .order_by(LearningStage.stage_order, LearningStage.source_id)
    )
    if stage_source_id is None:
        raise MasteryInheritanceRecheckAssignmentError(
            "mastery inheritance recheck target stage is unavailable"
        )
    return stage_source_id


def _target_is_assignable(
    db: Session,
    *,
    course: Course,
    review: MasteryInheritanceReview,
    target_point: KnowledgePoint,
) -> bool:
    target = db.get(ContentVersion, review.target_content_version_id)
    if (
        course.current_content_version_id != review.target_content_version_id
        or target is None
        or target.status != "published"
        or target.validation_status != "ready"
        or target_point.review_status != "approved"
    ):
        return False
    return (
        db.scalar(
            select(LearningStage.id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.stage_id == LearningStage.id,
            )
            .where(
                LearningStage.content_version_id == review.target_content_version_id,
                LearningStage.parameter_status == "approved",
                LearningStageKnowledgePoint.knowledge_point_id == target_point.id,
            )
            .limit(1)
        )
        is not None
    )


def _eligible_student_ids(
    db: Session,
    *,
    review: MasteryInheritanceReview,
) -> list[str]:
    source_match = (
        MasteryInheritanceRecord.source_knowledge_point_source_id.is_(None)
        if review.source_knowledge_point_source_id is None
        else MasteryInheritanceRecord.source_knowledge_point_source_id
        == review.source_knowledge_point_source_id
    )
    return list(
        db.scalars(
            select(MasteryInheritanceRecord.user_id)
            .join(User, User.id == MasteryInheritanceRecord.user_id)
            .join(
                Enrollment,
                and_(
                    Enrollment.user_id == MasteryInheritanceRecord.user_id,
                    Enrollment.course_id == MasteryInheritanceRecord.course_id,
                ),
            )
            .join(UserRole, UserRole.user_id == MasteryInheritanceRecord.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                MasteryInheritanceRecord.course_id == review.course_id,
                MasteryInheritanceRecord.source_content_version_id
                == review.source_content_version_id,
                MasteryInheritanceRecord.target_content_version_id
                == review.target_content_version_id,
                source_match,
                MasteryInheritanceRecord.target_knowledge_point_source_id
                == review.target_knowledge_point_source_id,
                MasteryInheritanceRecord.reason_code == review.reason_code,
                MasteryInheritanceRecord.rule_version == review.rule_version,
                MasteryInheritanceRecord.status == "review_required",
                User.status == "active",
                User.deleted_at.is_(None),
                Enrollment.status == "active",
                Role.code == "student",
                or_(
                    and_(
                        UserRole.scope_type == "system",
                        UserRole.scope_id.is_(None),
                    ),
                    and_(
                        UserRole.scope_type == "course",
                        UserRole.scope_id == review.course_id,
                    ),
                ),
            )
            .distinct()
            .order_by(MasteryInheritanceRecord.user_id)
        )
    )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
