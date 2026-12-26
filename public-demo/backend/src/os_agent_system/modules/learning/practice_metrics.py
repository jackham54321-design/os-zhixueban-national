"""Course-scoped observations, not a claim of measured teaching effectiveness."""

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    User,
)
from os_agent_system.modules.learning.models import LearningEvent


class PracticePointMetric(BaseModel):
    knowledge_point_source_id: str
    path_type: str
    content_version_label: str
    learner_count: int
    transfer_attempted_count: int
    independent_transfer_count: int
    delayed_due_count: int
    delayed_attempted_count: int
    delayed_passed_count: int
    wrong_attempt_count: int


class PracticeMetricsRead(BaseModel):
    course_id: str
    first_lesson_started_count: int
    first_lesson_completed_count: int
    points: list[PracticePointMetric]
    interpretation: str = (
        "这是练习记录，不能单凭这些数值证明教学效果。需结合学生的具体卡点与内容反馈。"
    )


def lesson_practice_metrics(db: Session, course_id: str) -> PracticeMetricsRead:
    payload = LearningEvent.payload
    result = payload["result"]
    technical_user = exists(
        select(ContentReviewQaAuthorization.id).where(
            ContentReviewQaAuthorization.user_id == LearningEvent.user_id,
            ContentReviewQaAuthorization.course_id == course_id,
        )
    )
    dimensions = (
        LearningEvent.user_id,
        payload["knowledge_point_source_id"].as_string(),
        payload["path_type"].as_string(),
        ContentVersion.label,
    )
    grouped = (
        select(
            *[column.label(f"scope_{i}") for i, column in enumerate(dimensions)],
            func.min(LearningEvent.occurred_at).label("first_at"),
            func.max(
                case(
                    (
                        and_(
                            result["practice_role"].as_string() == "concept",
                            result["correct"].as_boolean().is_(True),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("concept_passed"),
            func.max(case((result["practice_role"].as_string() == "transfer", 1), else_=0)).label(
                "transfer_attempted"
            ),
            func.max(
                case(
                    (
                        and_(
                            result["practice_role"].as_string() == "transfer",
                            result["correct"].as_boolean().is_(True),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("transfer_passed"),
            func.max(
                case(
                    (
                        and_(
                            result["practice_role"].as_string() == "transfer",
                            result["independent"].as_boolean().is_(True),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("independent"),
            func.max(
                case((result["practice_role"].as_string() == "delayed_review", 1), else_=0)
            ).label("delayed_attempted"),
            func.max(
                case((result["delayed_review_passed"].as_boolean().is_(True), 1), else_=0)
            ).label("delayed_passed"),
            func.sum(case((result["correct"].as_boolean().is_(False), 1), else_=0)).label("wrong"),
        )
        .join(User, User.id == LearningEvent.user_id)
        .join(
            Enrollment,
            and_(
                Enrollment.user_id == User.id,
                Enrollment.course_id == course_id,
            ),
        )
        .join(
            CoursePathContentBinding,
            and_(
                CoursePathContentBinding.id == payload["course_path_binding_id"].as_string(),
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.content_version_id
                == payload["content_version_id"].as_string(),
                CoursePathContentBinding.status == "active",
            ),
        )
        .join(ContentVersion, ContentVersion.id == CoursePathContentBinding.content_version_id)
        .join(Course, Course.id == CoursePathContentBinding.course_id)
        .where(
            LearningEvent.event_type == "checkpoint_attempted",
            payload["course_id"].as_string() == course_id,
            User.status == "active",
            Enrollment.status == "active",
            ContentVersion.status == "published",
            ContentVersion.validation_status == "ready",
            or_(
                CoursePathContentBinding.path_type == "exam_408",
                Course.current_content_version_id == ContentVersion.id,
            ),
            ~technical_user,
            or_(
                Enrollment.cohort_code.is_(None),
                and_(
                    ~func.lower(Enrollment.cohort_code).like("qa%"),
                    ~func.lower(Enrollment.cohort_code).like("fixture%"),
                    ~func.lower(Enrollment.cohort_code).like("acceptance%"),
                ),
            ),
        )
        .group_by(*dimensions)
        .subquery()
    )
    rows = db.execute(
        select(
            grouped.c.scope_1,
            grouped.c.scope_2,
            grouped.c.scope_3,
            func.count().label("learners"),
            func.sum(grouped.c.transfer_attempted).label("transfers"),
            func.sum(grouped.c.independent).label("independent"),
            func.sum(
                case((grouped.c.first_at <= datetime.now(UTC) - timedelta(hours=24), 1), else_=0)
            ).label("due"),
            func.sum(grouped.c.delayed_attempted).label("delayed"),
            func.sum(grouped.c.delayed_passed).label("retained"),
            func.sum(grouped.c.wrong).label("wrong"),
        )
        .group_by(grouped.c.scope_1, grouped.c.scope_2, grouped.c.scope_3)
        .order_by(grouped.c.scope_2, grouped.c.scope_1)
    ).mappings()
    points = [
        PracticePointMetric(
            knowledge_point_source_id=row["scope_1"],
            path_type=row["scope_2"],
            content_version_label=row["scope_3"],
            learner_count=row["learners"],
            transfer_attempted_count=row["transfers"],
            independent_transfer_count=row["independent"],
            delayed_due_count=row["due"],
            delayed_attempted_count=row["delayed"],
            delayed_passed_count=row["retained"],
            wrong_attempt_count=row["wrong"],
        )
        for row in rows
    ]
    first = db.execute(
        select(
            func.count().label("started"),
            func.sum(
                case(
                    (and_(grouped.c.concept_passed == 1, grouped.c.transfer_passed == 1), 1),
                    else_=0,
                )
            ).label("completed"),
        ).where(grouped.c.scope_1 == "KP-01-029", grouped.c.scope_2 == "beginner")
    ).one()
    return PracticeMetricsRead(
        course_id=course_id,
        first_lesson_started_count=first.started,
        first_lesson_completed_count=first.completed or 0,
        points=points,
    )
