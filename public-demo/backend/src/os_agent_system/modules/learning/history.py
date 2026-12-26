from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
)
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.learning.schemas import (
    LearningHistoryAttemptRead,
    LearningHistoryRead,
)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _detail_url(*, course_id: str, session_id: str, stage_attempt_id: str) -> str:
    return "/learn/history/attempt?" + urlencode(
        {
            "courseId": course_id,
            "sessionId": session_id,
            "attemptId": stage_attempt_id,
        }
    )


def load_learning_history(
    db: Session,
    *,
    user_id: str,
    course: Course,
    current_content_version: ContentVersion | None,
) -> LearningHistoryRead:
    rows = list(
        db.execute(
            select(StageAttempt, LearningSession, ContentVersion)
            .join(LearningSession, LearningSession.id == StageAttempt.session_id)
            .join(ContentVersion, ContentVersion.id == StageAttempt.content_version_id)
            .where(
                StageAttempt.user_id == user_id,
                LearningSession.user_id == user_id,
                LearningSession.course_id == course.id,
                LearningSession.content_version_id == StageAttempt.content_version_id,
            )
            .order_by(
                StageAttempt.completed_at.desc(),
                StageAttempt.started_at.desc(),
                StageAttempt.id.desc(),
            )
        ).tuples()
    )
    active_bindings_by_path_type = {
        binding.path_type: binding
        for binding in db.scalars(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == course.id,
                CoursePathContentBinding.status == "active",
                CoursePathContentBinding.path_type.in_(("course_current", "exam_408")),
            )
        )
    }
    weak_point_pairs = {
        (attempt.content_version_id, source_id)
        for attempt, _, _ in rows
        for source_id in attempt.weak_knowledge_point_source_ids
    }
    weak_chapters_by_point = {
        (content_version_id, source_id): chapter
        for content_version_id, source_id, chapter in db.execute(
            select(
                KnowledgePoint.content_version_id,
                KnowledgePoint.source_id,
                KnowledgePoint.chapter,
            ).where(
                KnowledgePoint.content_version_id.in_(
                    {content_version_id for content_version_id, _ in weak_point_pairs}
                ),
                KnowledgePoint.source_id.in_(
                    {source_id for _, source_id in weak_point_pairs}
                ),
            )
        )
        if (content_version_id, source_id) in weak_point_pairs
    }
    return LearningHistoryRead(
        course_id=course.id,
        course_title=course.title,
        current_content_version_id=current_content_version.id if current_content_version else "",
        current_content_version_label=(
            current_content_version.label if current_content_version else ""
        ),
        attempts=[
            LearningHistoryAttemptRead(
                detail_url=_detail_url(
                    course_id=course.id,
                    session_id=learning_session.id,
                    stage_attempt_id=attempt.id,
                ),
                stage_source_id=attempt.stage_source_id,
                path_type=attempt.path_type,
                chapter=(
                    learning_session.current_chapter
                    or attempt.stage_source_id
                ),
                status=(
                    "completed"
                    if attempt.completed_at is not None
                    else "in_progress"
                ),
                content_version_id=content_version.id,
                content_version_label=content_version.label,
                content_version_is_current=(
                    (current_binding := active_bindings_by_path_type.get(
                        "exam_408" if attempt.path_type == "exam_408" else "course_current"
                    ))
                    is not None
                    and (
                        attempt.path_type == "exam_408"
                        or course.current_content_version_id == current_binding.content_version_id
                    )
                    and learning_session.course_path_binding_id == current_binding.id
                    and attempt.course_path_binding_id == current_binding.id
                    and content_version.id == current_binding.content_version_id
                ),
                attempt_number=attempt.attempt_number,
                question_count=len(attempt.question_source_ids),
                score=attempt.score,
                passed=attempt.passed,
                weak_chapters=list(
                    dict.fromkeys(
                        chapter
                        for source_id in attempt.weak_knowledge_point_source_ids
                        if (
                            chapter := weak_chapters_by_point.get(
                                (attempt.content_version_id, source_id)
                            )
                        )
                    )
                ),
                completed_at=_as_utc(attempt.completed_at),
            )
            for attempt, learning_session, content_version in rows
        ],
        algorithm_version="learning-history-v1",
    )
