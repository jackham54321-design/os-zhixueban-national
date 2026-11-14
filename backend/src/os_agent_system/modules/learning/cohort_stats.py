from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import ContentReviewQaAuthorization, Enrollment
from os_agent_system.modules.learning.schemas import (
    TeacherCohortStatItemRead,
    TeacherCohortStatsRead,
)


def _normalized_cohort_code(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def load_course_cohort_stats(
    db: Session, *, course_id: str, allowed_cohorts: list[str] | None = None,
) -> TeacherCohortStatsRead:
    cohort_scope = (
        Enrollment.cohort_code.in_(allowed_cohorts) if allowed_cohorts is not None else True
    )
    enrollments = list(
        db.scalars(
            select(Enrollment).where(
                Enrollment.course_id == course_id,
                Enrollment.status == "active",
                cohort_scope,
                ~select(ContentReviewQaAuthorization.id)
                .where(
                    ContentReviewQaAuthorization.course_id == course_id,
                    ContentReviewQaAuthorization.user_id == Enrollment.user_id,
                )
                .exists(),
            )
        )
    )
    counts: dict[str | None, int] = {}
    for enrollment in enrollments:
        key = _normalized_cohort_code(enrollment.cohort_code)
        counts[key] = counts.get(key, 0) + 1
    cohorts = [
        TeacherCohortStatItemRead(cohort_code=code, enrolled_count=count)
        for code, count in counts.items()
    ]
    cohorts.sort(
        key=lambda item: (item.cohort_code is None, item.cohort_code or "")
    )
    return TeacherCohortStatsRead(
        course_id=course_id,
        total_active_enrollments=sum(item.enrolled_count for item in cohorts),
        cohorts=cohorts,
    )
