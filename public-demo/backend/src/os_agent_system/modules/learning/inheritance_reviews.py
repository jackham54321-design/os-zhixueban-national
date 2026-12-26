from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
)
from os_agent_system.modules.learning.inheritance_rechecks import (
    cancel_uncompleted_rechecks_for_superseded_disposition,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecheckAssignment,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceRecord,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
)


@dataclass(frozen=True)
class MasteryInheritanceReviewGroup:
    review_key: str
    course_id: str
    source_content_version_id: str
    source_content_version_label: str
    target_content_version_id: str
    target_content_version_label: str
    source_knowledge_point_source_id: str | None
    target_knowledge_point_source_id: str
    target_knowledge_point_name: str
    reason_code: str
    rule_version: str
    affected_learner_count: int


@dataclass(frozen=True)
class MasteryInheritanceRecheckAssignmentSummary:
    due_at: datetime
    eligible_learner_count: int
    assigned_learner_count: int
    completed_learner_count: int
    cancelled_learner_count: int
    cancellation_reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class MasteryInheritanceReviewDispositionHistoryEntry:
    action: str
    note: str | None
    status: str
    decided_at: datetime
    recheck_assignment: MasteryInheritanceRecheckAssignmentSummary | None


@dataclass(frozen=True)
class MasteryInheritanceReviewDispositionHistory:
    review_key: str
    source_content_version_label: str
    target_content_version_label: str
    target_knowledge_point_name: str
    reason_code: str
    dispositions: tuple[MasteryInheritanceReviewDispositionHistoryEntry, ...]


@dataclass(frozen=True)
class MasteryInheritanceContentRevisionHandoff:
    review_key: str
    course_id: str
    source_content_version_id: str
    source_content_version_label: str
    revision_base_content_version_id: str
    revision_base_content_version_label: str
    source_knowledge_point_source_id: str | None
    target_knowledge_point_source_id: str
    target_knowledge_point_name: str
    reason_code: str
    rule_version: str
    note: str | None
    decided_at: datetime
    status: str


def count_pending_mastery_inheritance_reviews_by_course(
    db: Session,
    *,
    course_ids: list[str],
) -> dict[str, int]:
    """Count unacknowledged review-required records per course, in one batch.

    Equals ``{course_id: len(load_pending_mastery_inheritance_reviews(...))}``
    without the per-group ContentVersion/KnowledgePoint lookups that
    ``_review_group`` performs, because only the count is needed here.
    """
    if not course_ids:
        return {}
    records = list(
        db.scalars(
            select(MasteryInheritanceRecord)
            .where(
                MasteryInheritanceRecord.course_id.in_(course_ids),
                MasteryInheritanceRecord.status == "review_required",
            )
            .order_by(
                MasteryInheritanceRecord.target_content_version_id,
                MasteryInheritanceRecord.target_knowledge_point_source_id,
                MasteryInheritanceRecord.reason_code,
                MasteryInheritanceRecord.rule_version,
                MasteryInheritanceRecord.id,
            )
        )
    )
    groups: dict[str, tuple[MasteryInheritanceRecord, int]] = {}
    for record in records:
        key = mastery_inheritance_review_key(record)
        representative, count = groups.get(key, (record, 0))
        groups[key] = (representative, count + 1)
    active_binding_ids = _active_binding_ids_by_course_version(
        db,
        course_ids=course_ids,
    )
    acknowledged_keys = {
        (review_key, binding_id)
        for review_key, binding_id in db.execute(
            select(
                MasteryInheritanceReview.review_key,
                MasteryInheritanceReview.course_path_binding_id,
            ).where(MasteryInheritanceReview.course_id.in_(course_ids))
        )
    }
    counts: dict[str, int] = {}
    for review_key, (record, _count) in groups.items():
        binding_id = active_binding_ids.get(
            (record.course_id, record.target_content_version_id)
        )
        if binding_id is None or (review_key, binding_id) in acknowledged_keys:
            continue
        counts[record.course_id] = counts.get(record.course_id, 0) + 1
    return counts


def load_pending_mastery_inheritance_reviews(
    db: Session,
    *,
    course_id: str,
) -> list[MasteryInheritanceReviewGroup]:
    records = list(
        db.scalars(
            select(MasteryInheritanceRecord)
            .where(
                MasteryInheritanceRecord.course_id == course_id,
                MasteryInheritanceRecord.status == "review_required",
            )
            .order_by(
                MasteryInheritanceRecord.target_content_version_id,
                MasteryInheritanceRecord.target_knowledge_point_source_id,
                MasteryInheritanceRecord.reason_code,
                MasteryInheritanceRecord.rule_version,
                MasteryInheritanceRecord.id,
            )
        )
    )
    groups: dict[str, tuple[MasteryInheritanceRecord, int]] = {}
    for record in records:
        key = mastery_inheritance_review_key(record)
        representative, count = groups.get(key, (record, 0))
        groups[key] = (representative, count + 1)
    active_binding_ids = _active_binding_ids_by_course_version(
        db,
        course_ids=[course_id],
    )
    acknowledged_keys = {
        (review_key, binding_id)
        for review_key, binding_id in db.execute(
            select(
                MasteryInheritanceReview.review_key,
                MasteryInheritanceReview.course_path_binding_id,
            ).where(MasteryInheritanceReview.course_id == course_id)
        )
    }
    return [
        _review_group(db, record, review_key, count)
        for review_key, (record, count) in groups.items()
        if (
            (binding_id := active_binding_ids.get(
                (record.course_id, record.target_content_version_id)
            ))
            is not None
            and (review_key, binding_id) not in acknowledged_keys
        )
    ]


def acknowledge_mastery_inheritance_review(
    db: Session,
    *,
    course_id: str,
    course_path_binding_id: str,
    review_key: str,
    reviewer_user_id: str,
    note: str | None,
) -> MasteryInheritanceReview:
    existing = db.scalar(
        select(MasteryInheritanceReview).where(
            MasteryInheritanceReview.course_id == course_id,
            MasteryInheritanceReview.review_key == review_key,
            MasteryInheritanceReview.course_path_binding_id == course_path_binding_id,
        )
    )
    if existing is not None:
        if (
            existing.course_path_binding_id != course_path_binding_id
            or _current_target_binding_id(
                db,
                course_id=course_id,
                target_content_version_id=existing.target_content_version_id,
            )
            != course_path_binding_id
        ):
            raise ValueError("mastery inheritance review generation is not current")
        return existing
    group = next(
        (
            candidate
            for candidate in load_pending_mastery_inheritance_reviews(
                db,
                course_id=course_id,
            )
            if candidate.review_key == review_key
        ),
        None,
    )
    if group is None:
        raise LookupError("mastery inheritance review not found")
    if (
        _current_target_binding_id(
            db,
            course_id=group.course_id,
            target_content_version_id=group.target_content_version_id,
        )
        != course_path_binding_id
    ):
        raise ValueError("mastery inheritance review generation is not current")
    reviewed_at = utc_now()
    review = MasteryInheritanceReview(
        review_key=review_key,
        course_id=group.course_id,
        course_path_binding_id=course_path_binding_id,
        source_content_version_id=group.source_content_version_id,
        target_content_version_id=group.target_content_version_id,
        source_knowledge_point_source_id=group.source_knowledge_point_source_id,
        target_knowledge_point_source_id=group.target_knowledge_point_source_id,
        reason_code=group.reason_code,
        rule_version=group.rule_version,
        status="acknowledged",
        reviewed_by_user_id=reviewer_user_id,
        note=note,
        reviewed_at=reviewed_at,
    )
    db.add(review)
    db.add(
        AuditEvent(
            actor_user_id=reviewer_user_id,
            action="learning.mastery_inheritance.review_acknowledged",
            outcome="succeeded",
            resource_type="mastery_inheritance_review",
            resource_id=review.id,
            request_id=new_id(),
            details={
                "course_id": group.course_id,
                "source_content_version_id": group.source_content_version_id,
                "target_content_version_id": group.target_content_version_id,
                "source_knowledge_point_source_id": (
                    group.source_knowledge_point_source_id
                ),
                "target_knowledge_point_source_id": (
                    group.target_knowledge_point_source_id
                ),
                "reason_code": group.reason_code,
                "rule_version": group.rule_version,
                "affected_learner_count": group.affected_learner_count,
            },
        )
    )
    db.flush()
    return review


def load_current_mastery_inheritance_review_disposition(
    db: Session,
    *,
    course_id: str,
    review_key: str,
) -> tuple[MasteryInheritanceReview, MasteryInheritanceReviewDisposition | None]:
    review = db.scalar(
        select(MasteryInheritanceReview).where(
            MasteryInheritanceReview.course_id == course_id,
            MasteryInheritanceReview.review_key == review_key,
        )
    )
    if review is None:
        raise LookupError("mastery inheritance review not found")
    disposition = db.scalar(
        select(MasteryInheritanceReviewDisposition)
        .where(MasteryInheritanceReviewDisposition.review_id == review.id)
        .order_by(
            MasteryInheritanceReviewDisposition.decided_at.desc(),
            MasteryInheritanceReviewDisposition.id.desc(),
        )
    )
    return review, disposition


def load_mastery_inheritance_disposition_history(
    db: Session,
    *,
    course_id: str,
) -> list[MasteryInheritanceReviewDispositionHistory]:
    """Read course-scoped, aggregate-only history for teacher governance.

    Batches all per-review lookups (dispositions, content versions, target
    points, recheck assignment runs) into ``IN`` queries so the query volume
    scales with the number of distinct referenced objects, not with the number
    of reviews.
    """
    reviews = list(
        db.scalars(
            select(MasteryInheritanceReview)
            .where(MasteryInheritanceReview.course_id == course_id)
            .order_by(MasteryInheritanceReview.reviewed_at, MasteryInheritanceReview.id)
        )
    )
    if not reviews:
        return []
    review_ids = [review.id for review in reviews]
    dispositions = list(
        db.scalars(
            select(MasteryInheritanceReviewDisposition)
            .where(MasteryInheritanceReviewDisposition.review_id.in_(tuple(review_ids)))
            .order_by(
                MasteryInheritanceReviewDisposition.decided_at,
                MasteryInheritanceReviewDisposition.id,
            )
        )
    )
    dispositions_by_review: dict[str, list[MasteryInheritanceReviewDisposition]] = (
        defaultdict(list)
    )
    for disposition in dispositions:
        dispositions_by_review[disposition.review_id].append(disposition)

    version_id_set: set[str] = set()
    target_point_keys: set[tuple[str, str]] = set()
    for review in reviews:
        version_id_set.add(review.source_content_version_id)
        version_id_set.add(review.target_content_version_id)
        target_point_keys.add(
            (
                review.target_content_version_id,
                review.target_knowledge_point_source_id,
            )
        )
    versions = {
        version.id: version
        for version in db.scalars(
            select(ContentVersion).where(ContentVersion.id.in_(tuple(version_id_set)))
        )
    }
    target_points: dict[tuple[str, str], KnowledgePoint] = {}
    if target_point_keys:
        for point in db.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id.in_(
                    tuple({key[0] for key in target_point_keys})
                ),
                KnowledgePoint.source_id.in_(
                    tuple({key[1] for key in target_point_keys})
                ),
            )
        ):
            target_points[(point.content_version_id, point.source_id)] = point

    disposition_ids = [disposition.id for disposition in dispositions]
    runs = list(
        db.scalars(
            select(MasteryInheritanceRecheckAssignmentRun).where(
                MasteryInheritanceRecheckAssignmentRun.review_disposition_id.in_(
                    tuple(disposition_ids)
                )
            )
        )
    )
    run_by_disposition = {
        run.review_disposition_id: run for run in runs
    }
    run_ids = [run.id for run in runs]
    status_counts_by_run: dict[str, dict[str, int]] = defaultdict(dict)
    cancellation_codes_by_run: dict[str, tuple[str, ...]] = {}
    if run_ids:
        for run_id, assignment_status, count in db.execute(
            select(
                MasteryInheritanceRecheckAssignment.assignment_run_id,
                MasteryInheritanceRecheckAssignment.status,
                func.count(MasteryInheritanceRecheckAssignment.id),
            )
            .where(
                MasteryInheritanceRecheckAssignment.assignment_run_id.in_(
                    tuple(run_ids)
                )
            )
            .group_by(
                MasteryInheritanceRecheckAssignment.assignment_run_id,
                MasteryInheritanceRecheckAssignment.status,
            )
        ).all():
            status_counts_by_run[run_id][assignment_status] = count
        cancellation_codes_by_run = {
            run_id: tuple(reason_codes)
            for run_id, reason_codes in _load_cancellation_codes_by_run(
                db,
                run_ids,
            ).items()
        }

    history: list[MasteryInheritanceReviewDispositionHistory] = []
    for review in reviews:
        review_dispositions = dispositions_by_review.get(review.id, ())
        if not review_dispositions:
            continue
        source = versions.get(review.source_content_version_id)
        target = versions.get(review.target_content_version_id)
        if source is None or target is None:
            continue
        target_point = target_points.get(
            (
                review.target_content_version_id,
                review.target_knowledge_point_source_id,
            )
        )
        history.append(
            MasteryInheritanceReviewDispositionHistory(
                review_key=review.review_key,
                source_content_version_label=source.label,
                target_content_version_label=target.label,
                target_knowledge_point_name=(
                    target_point.name
                    if target_point is not None
                    else review.target_knowledge_point_source_id
                ),
                reason_code=review.reason_code,
                dispositions=tuple(
                    _disposition_history_entry(
                        db,
                        disposition=disposition,
                        status=(
                            "current"
                            if disposition.id == review_dispositions[-1].id
                            else "superseded"
                        ),
                        run_by_disposition=run_by_disposition,
                        status_counts_by_run=status_counts_by_run,
                        cancellation_codes_by_run=cancellation_codes_by_run,
                    )
                    for disposition in review_dispositions
                ),
            )
        )
    return history


def _load_cancellation_codes_by_run(
    db: Session,
    run_ids: list[str],
) -> dict[str, list[str]]:
    """Group distinct cancellation reason codes per assignment run id."""
    grouped: dict[str, list[str]] = defaultdict(list)
    for run_id, reason_code in db.execute(
        select(
            MasteryInheritanceRecheckAssignment.assignment_run_id,
            MasteryInheritanceRecheckAssignment.cancellation_reason_code,
        )
        .where(
            MasteryInheritanceRecheckAssignment.assignment_run_id.in_(
                tuple(run_ids)
            ),
            MasteryInheritanceRecheckAssignment.cancellation_reason_code.is_not(
                None
            ),
        )
        .distinct()
        .order_by(
            MasteryInheritanceRecheckAssignment.assignment_run_id,
            MasteryInheritanceRecheckAssignment.cancellation_reason_code,
        )
    ).all():
        if reason_code is not None:
            grouped[run_id].append(reason_code)
    return dict(grouped)


def count_ready_content_revision_handoffs_by_course(
    db: Session,
    *,
    courses: list[Course],
) -> dict[str, int]:
    """Count ``ready_for_source_package`` handoffs per course, in one batch.

    Matches the semantics of
    ``sum(1 for handoff in load_mastery_inheritance_content_revision_handoffs(...)
    if handoff.status == "ready_for_source_package")`` using batched
    ``IN (...)`` lookups instead of a per-review query loop.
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
    course_by_id = {course.id: course for course in courses}
    version_ids = {
        version_id
        for review in reviews
        for version_id in (
            review.source_content_version_id,
            review.target_content_version_id,
        )
    }
    versions = {
        version.id: version
        for version in db.scalars(
            select(ContentVersion).where(ContentVersion.id.in_(version_ids))
        )
    }
    points = {
        (point.content_version_id, point.source_id): point
        for point in db.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id.in_(
                    {review.target_content_version_id for review in reviews}
                )
            )
        )
    }
    active_binding_ids = {
        (course_id, content_version_id): binding_id
        for binding_id, course_id, content_version_id in db.execute(
            select(
                CoursePathContentBinding.id,
                CoursePathContentBinding.course_id,
                CoursePathContentBinding.content_version_id,
            )
            .join(Course, Course.id == CoursePathContentBinding.course_id)
            .where(
                CoursePathContentBinding.course_id.in_(course_ids),
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
                Course.current_content_version_id
                == CoursePathContentBinding.content_version_id,
            )
        ).all()
    }
    counts: dict[str, int] = {course_id: 0 for course_id in course_ids}
    for review in reviews:
        the_disposition = latest_by_review.get(review.id)
        if the_disposition is None or the_disposition.action != "content_revision":
            continue
        source = versions.get(review.source_content_version_id)
        base = versions.get(review.target_content_version_id)
        if source is None or base is None:
            continue
        course = course_by_id.get(review.course_id)
        if course is None:
            continue
        current_binding_id = active_binding_ids.get((review.course_id, base.id))
        if (
            current_binding_id is not None
            and review.course_path_binding_id == current_binding_id
            and the_disposition.course_path_binding_id == current_binding_id
        ):
            target_point = points.get(
                (review.target_content_version_id, review.target_knowledge_point_source_id)
            )
            if target_point is not None:
                counts[review.course_id] = counts.get(review.course_id, 0) + 1
    return counts


def load_mastery_inheritance_content_revision_handoffs(
    db: Session,
    *,
    course_id: str,
) -> list[MasteryInheritanceContentRevisionHandoff]:
    """Derive current course-scoped content-revision handoffs without writing."""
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
    handoffs: list[MasteryInheritanceContentRevisionHandoff] = []
    for review in reviews:
        disposition = db.scalar(
            select(MasteryInheritanceReviewDisposition)
            .where(MasteryInheritanceReviewDisposition.review_id == review.id)
            .order_by(
                MasteryInheritanceReviewDisposition.decided_at.desc(),
                MasteryInheritanceReviewDisposition.id.desc(),
            )
        )
        if disposition is None or disposition.action != "content_revision":
            continue
        current_binding_id = _current_target_binding_id(
            db,
            course_id=course_id,
            target_content_version_id=review.target_content_version_id,
        )
        if (
            current_binding_id is None
            or review.course_path_binding_id != current_binding_id
            or disposition.course_path_binding_id != current_binding_id
        ):
            continue
        source = db.get(ContentVersion, review.source_content_version_id)
        base = db.get(ContentVersion, review.target_content_version_id)
        if source is None or base is None:
            continue
        target_point = db.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == review.target_content_version_id,
                KnowledgePoint.source_id == review.target_knowledge_point_source_id,
            )
        )
        handoffs.append(
            MasteryInheritanceContentRevisionHandoff(
                review_key=review.review_key,
                course_id=review.course_id,
                source_content_version_id=source.id,
                source_content_version_label=source.label,
                revision_base_content_version_id=base.id,
                revision_base_content_version_label=base.label,
                source_knowledge_point_source_id=(
                    review.source_knowledge_point_source_id
                ),
                target_knowledge_point_source_id=(
                    review.target_knowledge_point_source_id
                ),
                target_knowledge_point_name=(
                    target_point.name
                    if target_point is not None
                    else review.target_knowledge_point_source_id
                ),
                reason_code=review.reason_code,
                rule_version=review.rule_version,
                note=disposition.note,
                decided_at=disposition.decided_at,
                status=(
                    "ready_for_source_package"
                    if course.current_content_version_id == base.id
                    else "stale_target_not_current"
                ),
            )
        )
    return handoffs


def _disposition_history_entry(
    db: Session,
    *,
    disposition: MasteryInheritanceReviewDisposition,
    status: str,
    run_by_disposition: dict[str, MasteryInheritanceRecheckAssignmentRun] | None = None,
    status_counts_by_run: dict[str, dict[str, int]] | None = None,
    cancellation_codes_by_run: dict[str, tuple[str, ...]] | None = None,
) -> MasteryInheritanceReviewDispositionHistoryEntry:
    if run_by_disposition is None:
        run_by_disposition = {}
    if status_counts_by_run is None:
        status_counts_by_run = {}
    if cancellation_codes_by_run is None:
        cancellation_codes_by_run = {}
    assignment_run = run_by_disposition.get(disposition.id)
    recheck_assignment: MasteryInheritanceRecheckAssignmentSummary | None = None
    if assignment_run is not None:
        status_counts = status_counts_by_run.get(assignment_run.id, {})
        cancellation_reason_codes = cancellation_codes_by_run.get(
            assignment_run.id,
            (),
        )
        recheck_assignment = MasteryInheritanceRecheckAssignmentSummary(
            due_at=assignment_run.due_at,
            eligible_learner_count=assignment_run.eligible_learner_count,
            assigned_learner_count=assignment_run.assigned_learner_count,
            completed_learner_count=status_counts.get("completed", 0),
            cancelled_learner_count=status_counts.get("cancelled", 0),
            cancellation_reason_codes=cancellation_reason_codes,
        )
    return MasteryInheritanceReviewDispositionHistoryEntry(
        action=disposition.action,
        note=disposition.note,
        status=status,
        decided_at=disposition.decided_at,
        recheck_assignment=recheck_assignment,
    )


def append_mastery_inheritance_review_disposition(
    db: Session,
    *,
    course_id: str,
    course_path_binding_id: str,
    review_key: str,
    reviewer_user_id: str,
    client_event_id: str,
    action: str,
    note: str | None,
    supersedes_disposition_id: str | None,
) -> tuple[MasteryInheritanceReviewDisposition, bool]:
    review = db.scalar(
        select(MasteryInheritanceReview)
        .where(
            MasteryInheritanceReview.course_id == course_id,
            MasteryInheritanceReview.review_key == review_key,
            MasteryInheritanceReview.course_path_binding_id == course_path_binding_id,
        )
        .with_for_update()
    )
    if review is None:
        raise LookupError("mastery inheritance review not found")
    if (
        review.course_path_binding_id != course_path_binding_id
        or _current_target_binding_id(
            db,
            course_id=course_id,
            target_content_version_id=review.target_content_version_id,
        )
        != course_path_binding_id
    ):
        raise ValueError("mastery inheritance review generation is not current")
    existing = db.scalar(
        select(MasteryInheritanceReviewDisposition).where(
            MasteryInheritanceReviewDisposition.review_id == review.id,
            MasteryInheritanceReviewDisposition.client_event_id == client_event_id,
        )
    )
    if existing is not None:
        if (
            existing.action == action
            and existing.note == note
            and existing.supersedes_disposition_id == supersedes_disposition_id
        ):
            return existing, True
        raise ValueError("mastery inheritance disposition event conflicts")
    current = db.scalar(
        select(MasteryInheritanceReviewDisposition)
        .where(MasteryInheritanceReviewDisposition.review_id == review.id)
        .order_by(
            MasteryInheritanceReviewDisposition.decided_at.desc(),
            MasteryInheritanceReviewDisposition.id.desc(),
        )
        .with_for_update()
    )
    if current is None and supersedes_disposition_id is not None:
        raise ValueError("mastery inheritance disposition has no current record")
    if current is not None and supersedes_disposition_id != current.id:
        raise ValueError("mastery inheritance disposition current record changed")
    disposition = MasteryInheritanceReviewDisposition(
        review_id=review.id,
        course_id=course_id,
        course_path_binding_id=course_path_binding_id,
        client_event_id=client_event_id,
        action=action,
        note=note,
        supersedes_disposition_id=supersedes_disposition_id,
        decided_by_user_id=reviewer_user_id,
    )
    db.add(disposition)
    db.flush()
    if current is not None and current.action == "student_recheck":
        cancel_uncompleted_rechecks_for_superseded_disposition(
            db,
            superseded_disposition_id=current.id,
            actor_user_id=reviewer_user_id,
        )
    db.add(
        AuditEvent(
            actor_user_id=reviewer_user_id,
            action="learning.mastery_inheritance.disposition_recorded",
            outcome="succeeded",
            resource_type="mastery_inheritance_review_disposition",
            resource_id=disposition.id,
            request_id=new_id(),
            details={
                "course_id": course_id,
                "review_key": review_key,
                "action": action,
                "supersedes_disposition_id": supersedes_disposition_id,
            },
        )
    )
    return disposition, False


def _current_target_binding_id(
    db: Session,
    *,
    course_id: str,
    target_content_version_id: str,
) -> str | None:
    """Return only the exact active course-current target generation.

    A NULL result is deliberately retained as legacy/non-current provenance;
    it is never interpreted as a current binding by recheck readers.
    """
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


def _active_binding_ids_by_course_version(
    db: Session,
    *,
    course_ids: list[str],
) -> dict[tuple[str, str], str]:
    if not course_ids:
        return {}
    return {
        (course_id, content_version_id): binding_id
        for binding_id, course_id, content_version_id in db.execute(
            select(
                CoursePathContentBinding.id,
                CoursePathContentBinding.course_id,
                CoursePathContentBinding.content_version_id,
            )
            .join(Course, Course.id == CoursePathContentBinding.course_id)
            .where(
                CoursePathContentBinding.course_id.in_(course_ids),
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
                Course.current_content_version_id
                == CoursePathContentBinding.content_version_id,
            )
        )
    }


def mastery_inheritance_review_key(record: MasteryInheritanceRecord) -> str:
    return _review_key(
        course_id=record.course_id,
        source_content_version_id=record.source_content_version_id,
        target_content_version_id=record.target_content_version_id,
        source_knowledge_point_source_id=record.source_knowledge_point_source_id,
        target_knowledge_point_source_id=record.target_knowledge_point_source_id,
        reason_code=record.reason_code,
        rule_version=record.rule_version,
    )


def _review_group(
    db: Session,
    record: MasteryInheritanceRecord,
    review_key: str,
    affected_learner_count: int,
) -> MasteryInheritanceReviewGroup:
    source = db.get(ContentVersion, record.source_content_version_id)
    target = db.get(ContentVersion, record.target_content_version_id)
    if source is None or target is None:
        raise LookupError("mastery inheritance version provenance is unavailable")
    target_point = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == record.target_content_version_id,
            KnowledgePoint.source_id == record.target_knowledge_point_source_id,
        )
    )
    return MasteryInheritanceReviewGroup(
        review_key=review_key,
        course_id=record.course_id,
        source_content_version_id=record.source_content_version_id,
        source_content_version_label=source.label,
        target_content_version_id=record.target_content_version_id,
        target_content_version_label=target.label,
        source_knowledge_point_source_id=record.source_knowledge_point_source_id,
        target_knowledge_point_source_id=record.target_knowledge_point_source_id,
        target_knowledge_point_name=(
            target_point.name
            if target_point is not None
            else record.target_knowledge_point_source_id
        ),
        reason_code=record.reason_code,
        rule_version=record.rule_version,
        affected_learner_count=affected_learner_count,
    )


def _review_key(
    *,
    course_id: str,
    source_content_version_id: str,
    target_content_version_id: str,
    source_knowledge_point_source_id: str | None,
    target_knowledge_point_source_id: str,
    reason_code: str,
    rule_version: str,
) -> str:
    payload = {
        "course_id": course_id,
        "source_content_version_id": source_content_version_id,
        "target_content_version_id": target_content_version_id,
        "source_knowledge_point_source_id": source_knowledge_point_source_id,
        "target_knowledge_point_source_id": target_knowledge_point_source_id,
        "reason_code": reason_code,
        "rule_version": rule_version,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
