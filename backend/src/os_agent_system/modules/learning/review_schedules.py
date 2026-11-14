from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning.domain import (
    REVIEW_LADDER_VERSION,
    next_review_interval_days,
)
from os_agent_system.modules.learning.models import (
    QuestionAttempt,
    ReviewSchedule,
    StageAttempt,
)
from os_agent_system.modules.learning.schemas import (
    LearningReviewScheduleItemRead,
    LearningReviewScheduleListRead,
)

MAX_DUE_REVIEW_ITEMS = 20
AUTHORITATIVE_REVIEW_PERFORMANCE = 0.6


def load_due_review_schedules_for_courses(
    db: Session,
    *,
    user_id: str,
    courses: list[Course],
    content_versions: dict[str, ContentVersion],
    stage_source_ids: tuple[str, ...],
    course_path_binding_ids: dict[str, str] | None = None,
) -> LearningReviewScheduleListRead:
    """Load due review schedules across many courses in one query.

    Equivalent to calling ``load_due_review_schedules`` per course and merging,
    but batches the ``ReviewSchedule`` scan into a single ``IN`` query instead
    of one query per course. Course/version semantics and item ordering are
    preserved: current rows for each course's current version are returned with
    learning URLs, stale-version rows are returned without URLs as
    ``target_version_not_current``.
    """
    if not courses or not content_versions:
        return LearningReviewScheduleListRead(
            items=[],
            algorithm_version=REVIEW_LADDER_VERSION,
        )
    now = utc_now()
    query = select(ReviewSchedule).where(
        ReviewSchedule.user_id == user_id,
        ReviewSchedule.course_id.in_(tuple(course.id for course in courses)),
        ReviewSchedule.status == "scheduled",
        ReviewSchedule.due_at <= now,
    )
    rows = list(
        db.scalars(
            query.order_by(
                ReviewSchedule.due_at,
                ReviewSchedule.knowledge_point_source_id,
                ReviewSchedule.id,
            )
        )
    )
    if not rows:
        return LearningReviewScheduleListRead(
            items=[],
            algorithm_version=REVIEW_LADDER_VERSION,
        )
    rows_by_course: dict[str, list[ReviewSchedule]] = defaultdict(list)
    for row in rows:
        rows_by_course[row.course_id].append(row)
    # Collect every stale content_version_id referenced by any course's rows.
    stale_version_ids: set[str] = set()
    for course in courses:
        current_version = content_versions.get(course.id)
        if current_version is None:
            continue
        for row in rows_by_course.get(course.id, ()):
            if row.content_version_id != current_version.id or (
                course_path_binding_ids is not None
                and (course.id not in course_path_binding_ids
                     or row.course_path_binding_id != course_path_binding_ids[course.id])
            ):
                stale_version_ids.add(row.content_version_id)
    stale_versions: dict[str, ContentVersion] = {}
    if stale_version_ids:
        stale_versions = {
            version.id: version
            for version in db.scalars(
                select(ContentVersion).where(
                    ContentVersion.id.in_(tuple(stale_version_ids))
                )
            )
        }
    items: list[LearningReviewScheduleItemRead] = []
    for course in courses:
        current_version = content_versions.get(course.id)
        if current_version is None:
            continue
        course_rows = rows_by_course.get(course.id, ())
        if not course_rows:
            continue
        current_rows = [
            row
            for row in course_rows
            if row.content_version_id == current_version.id
            and (course_path_binding_ids is None or (
                course.id in course_path_binding_ids
                and row.course_path_binding_id == course_path_binding_ids[course.id]
            ))
        ]
        stale_rows = [
            row
            for row in course_rows
            if row not in current_rows
        ]
        items.extend(
            _items_for_version(
                db,
                course=course,
                content_version=current_version,
                rows=current_rows,
                stage_source_ids=stage_source_ids,
                is_current=True,
            )
        )
        stale_by_version: dict[str, list[ReviewSchedule]] = defaultdict(list)
        for row in stale_rows:
            stale_by_version[row.content_version_id].append(row)
        for version_id, version_rows in stale_by_version.items():
            version = stale_versions.get(version_id)
            if version is None:
                continue
            items.extend(
                _items_for_version(
                    db,
                    course=course,
                    content_version=version,
                    rows=version_rows,
                    stage_source_ids=(),
                    is_current=False,
                )
            )
    items.sort(
        key=lambda item: (
            item.due_at,
            item.course_title,
            item.knowledge_point_source_id,
        )
    )
    return LearningReviewScheduleListRead(
        items=items[:MAX_DUE_REVIEW_ITEMS],
        algorithm_version=REVIEW_LADDER_VERSION,
    )


def apply_review_schedule_for_attempt(
    db: Session,
    *,
    attempt: QuestionAttempt,
    performance: float,
) -> None:
    if performance < AUTHORITATIVE_REVIEW_PERFORMANCE:
        return
    course_path_binding_id = db.scalar(
        select(StageAttempt.course_path_binding_id).where(
            StageAttempt.id == attempt.stage_attempt_id,
            StageAttempt.session_id == attempt.session_id,
            StageAttempt.user_id == attempt.user_id,
            StageAttempt.course_id == attempt.course_id,
            StageAttempt.content_version_id == attempt.content_version_id,
        )
    )
    now = utc_now()
    rows = {
        row.knowledge_point_source_id: row
        for row in db.scalars(
            select(ReviewSchedule)
            .where(
                ReviewSchedule.user_id == attempt.user_id,
                ReviewSchedule.course_id == attempt.course_id,
                ReviewSchedule.content_version_id == attempt.content_version_id,
                ReviewSchedule.course_path_binding_id == course_path_binding_id,
                ReviewSchedule.knowledge_point_source_id.in_(
                    attempt.knowledge_point_source_ids
                ),
            )
            .with_for_update()
        )
    }
    for knowledge_point_source_id in attempt.knowledge_point_source_ids:
        row = rows.get(knowledge_point_source_id)
        interval_days = next_review_interval_days(
            None if row is None else row.interval_days
        )
        due_at = now + timedelta(days=interval_days)
        if row is None:
            db.add(
                ReviewSchedule(
                    user_id=attempt.user_id,
                    course_id=attempt.course_id,
                    content_version_id=attempt.content_version_id,
                    course_path_binding_id=course_path_binding_id,
                    knowledge_point_source_id=knowledge_point_source_id,
                    due_at=due_at,
                    interval_days=interval_days,
                    status="scheduled",
                    algorithm_version=REVIEW_LADDER_VERSION,
                )
            )
            continue
        row.due_at = due_at
        row.interval_days = interval_days
        row.status = "scheduled"
        row.algorithm_version = REVIEW_LADDER_VERSION


def load_due_review_schedules(
    db: Session,
    *,
    user_id: str,
    course: Course,
    content_version: ContentVersion,
    stage_source_ids: tuple[str, ...],
    course_path_binding_id: str | None = None,
) -> LearningReviewScheduleListRead:
    now = utc_now()
    rows = list(
        db.scalars(
            select(ReviewSchedule)
            .where(
                ReviewSchedule.user_id == user_id,
                ReviewSchedule.course_id == course.id,
                ReviewSchedule.status == "scheduled",
                ReviewSchedule.due_at <= now,
            )
            .order_by(
                ReviewSchedule.due_at,
                ReviewSchedule.knowledge_point_source_id,
                ReviewSchedule.id,
            )
        )
    )
    if not rows:
        return LearningReviewScheduleListRead(
            items=[],
            algorithm_version=REVIEW_LADDER_VERSION,
        )
    current_rows = [
        row for row in rows if row.content_version_id == content_version.id
        and row.course_path_binding_id == course_path_binding_id
    ]
    stale_rows = [
        row for row in rows if row not in current_rows
    ]
    current_items = _items_for_version(
        db,
        course=course,
        content_version=content_version,
        rows=current_rows,
        stage_source_ids=stage_source_ids,
        is_current=True,
    )
    stale_by_version: dict[str, list[ReviewSchedule]] = defaultdict(list)
    for row in stale_rows:
        stale_by_version[row.content_version_id].append(row)
    stale_versions = {
        version.id: version
        for version in db.scalars(
            select(ContentVersion).where(
                ContentVersion.id.in_(tuple(stale_by_version))
            )
        )
        if stale_by_version
    }
    stale_items: list[LearningReviewScheduleItemRead] = []
    for version_id, version_rows in stale_by_version.items():
        version = stale_versions.get(version_id)
        if version is None:
            continue
        stale_items.extend(
            _items_for_version(
                db,
                course=course,
                content_version=version,
                rows=version_rows,
                stage_source_ids=(),
                is_current=False,
            )
        )
    stale_items.sort(
        key=lambda item: (item.due_at, item.knowledge_point_source_id)
    )
    return LearningReviewScheduleListRead(
        items=(current_items + stale_items)[:MAX_DUE_REVIEW_ITEMS],
        algorithm_version=REVIEW_LADDER_VERSION,
    )


def _items_for_version(
    db: Session,
    *,
    course: Course,
    content_version: ContentVersion,
    rows: list[ReviewSchedule],
    stage_source_ids: tuple[str, ...],
    is_current: bool,
) -> list[LearningReviewScheduleItemRead]:
    if not rows:
        return []
    points_by_source, stage_by_point = _approved_points_for_version(
        db,
        content_version_id=content_version.id,
        stage_source_ids=stage_source_ids if is_current else None,
    )
    items: list[LearningReviewScheduleItemRead] = []
    for row in rows:
        named_point = points_by_source.get(row.knowledge_point_source_id)
        if named_point is None:
            continue
        stage_source_id = stage_by_point.get(row.knowledge_point_source_id)
        if is_current:
            if stage_source_id is None:
                continue
            query = urlencode({"courseId": course.id, "stageId": stage_source_id})
            target_url = f"/learn/points/{named_point.source_id}?{query}"
            unavailable_reason_code = None
        else:
            target_url = None
            unavailable_reason_code = "target_version_not_current"
        items.append(
            LearningReviewScheduleItemRead(
                course_id=course.id,
                course_title=course.title,
                content_version_label=content_version.label,
                content_version_is_current=is_current,
                knowledge_point_source_id=named_point.source_id,
                title=f"复习{named_point.name}",
                due_at=row.due_at,
                interval_days=row.interval_days,
                target_url=target_url,
                unavailable_reason_code=unavailable_reason_code,
            )
        )
    return items


def _approved_points_for_version(
    db: Session,
    *,
    content_version_id: str,
    stage_source_ids: tuple[str, ...] | None,
) -> tuple[dict[str, KnowledgePoint], dict[str, str]]:
    query = (
        select(KnowledgePoint, LearningStage)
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
            LearningStageKnowledgePoint.content_version_id == content_version_id,
            LearningStage.content_version_id == content_version_id,
            LearningStage.parameter_status == "approved",
        )
        .order_by(
            LearningStage.stage_order,
            LearningStageKnowledgePoint.position,
            KnowledgePoint.source_id,
        )
    )
    if stage_source_ids is not None:
        query = query.where(LearningStage.source_id.in_(stage_source_ids))
    point_rows = list(db.execute(query).tuples())
    stage_by_point: dict[str, str] = {}
    points_by_source: dict[str, KnowledgePoint] = {}
    for point, stage in point_rows:
        points_by_source.setdefault(point.source_id, point)
        stage_by_point.setdefault(point.source_id, stage.source_id)
    return points_by_source, stage_by_point
