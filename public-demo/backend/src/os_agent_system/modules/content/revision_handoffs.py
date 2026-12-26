from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.access import acquire_learning_path_authority_lock
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentRevisionHandoffBinding,
    ContentRevisionHandoffConsumption,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
)


@dataclass(frozen=True)
class HandoffBindingBlocker:
    code: str
    message: str


class ContentRevisionHandoffBindingBlocked(RuntimeError):
    def __init__(self, blockers: list[HandoffBindingBlocker]) -> None:
        super().__init__("content revision handoff cannot be bound")
        self.blockers = blockers


@dataclass(frozen=True)
class ContentRevisionHandoffBindingResult:
    binding_id: str
    review_disposition_id: str
    revision_base_content_version_id: str
    replayed: bool


def _blocked(*blockers: HandoffBindingBlocker) -> ContentRevisionHandoffBindingBlocked:
    return ContentRevisionHandoffBindingBlocked(list(blockers))


def _current_disposition(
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


def _current_course_current_binding_id(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
) -> str | None:
    return db.scalar(
        select(CoursePathContentBinding.id)
        .join(Course, Course.id == CoursePathContentBinding.course_id)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.content_version_id == content_version_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
            Course.current_content_version_id == content_version_id,
        )
        .limit(1)
    )


def _require_content_author(db: Session, operator_user_id: str) -> User:
    operator = db.get(User, operator_user_id)
    if operator is None or operator.status != "active":
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_operator_unauthorized",
                "operator must be an active content_author",
            )
        )
    authorized = db.scalar(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == operator_user_id,
            Role.code == "content_author",
            UserRole.scope_type == "system",
            UserRole.scope_id.is_(None),
        )
    )
    if authorized is None:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_operator_unauthorized",
                "operator must hold a system-scoped content_author role",
            )
        )
    return operator


def bind_staged_content_revision_handoff(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
    review_key: str,
    operator_user_id: str,
) -> ContentRevisionHandoffBindingResult:
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="course_current",
    )
    course = db.get(Course, course_id)
    if course is None:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_course_not_found",
                "course does not exist",
            )
        )
    review = db.scalar(
        select(MasteryInheritanceReview).where(
            MasteryInheritanceReview.course_id == course_id,
            MasteryInheritanceReview.review_key == review_key,
        )
    )
    if review is None:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_review_not_found",
                "review key is not a current course review",
            )
        )
    disposition = _current_disposition(db, review_id=review.id)
    if disposition is None or disposition.action != "content_revision":
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_disposition_not_current",
                "current disposition is not content_revision",
            )
        )
    if (
        disposition.course_id != course.id
        or review.course_id != course.id
        or review.target_content_version_id != course.current_content_version_id
        or course.current_content_version_id is None
    ):
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_base_not_current",
                "course current version is not the revision baseline",
            )
        )

    current_binding_id = _current_course_current_binding_id(
        db,
        course_id=course.id,
        content_version_id=review.target_content_version_id,
    )
    if (
        current_binding_id is None
        or review.course_path_binding_id != current_binding_id
        or disposition.course_path_binding_id != current_binding_id
    ):
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_generation_not_current",
                "review and disposition must match the active course generation",
            )
        )

    candidate = db.get(ContentVersion, content_version_id)
    if candidate is None:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_candidate_not_found",
                "candidate content version does not exist",
            )
        )
    if candidate.id == review.target_content_version_id:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_candidate_same_as_base",
                "candidate version must differ from the revision baseline",
            )
        )
    blockers: list[HandoffBindingBlocker] = []
    if candidate.status != "staging":
        blockers.append(
            HandoffBindingBlocker(
                "revision_handoff_candidate_not_staging",
                f"candidate lifecycle state is {candidate.status}",
            )
        )
    if candidate.validation_status != "ready":
        blockers.append(
            HandoffBindingBlocker(
                "revision_handoff_candidate_not_ready",
                f"candidate validation status is {candidate.validation_status}",
            )
        )
    live_digest = content_materialization_sha256(db, candidate.id)
    base = db.get(ContentVersion, review.target_content_version_id)
    if (
        candidate.materialization_sha256 is None
        or candidate.materialization_sha256 != live_digest
        or base is None
        or base.materialization_sha256 is None
        or candidate.materialization_sha256 == base.materialization_sha256
    ):
        blockers.append(
            HandoffBindingBlocker(
                "revision_handoff_candidate_unchanged",
                "candidate materialization is missing, stale, or identical to baseline",
            )
        )
    if blockers:
        raise ContentRevisionHandoffBindingBlocked(blockers)

    operator = _require_content_author(db, operator_user_id)
    existing = db.scalar(
        select(ContentRevisionHandoffBinding).where(
            ContentRevisionHandoffBinding.review_disposition_id == disposition.id,
            ContentRevisionHandoffBinding.content_version_id == candidate.id,
        )
    )
    if existing is not None:
        if (
            existing.course_id != course.id
            or existing.revision_base_content_version_id
            != review.target_content_version_id
            or existing.bound_by_user_id != operator.id
        ):
            raise _blocked(
                HandoffBindingBlocker(
                    "revision_handoff_context_conflict",
                    "existing binding does not match this course, baseline, or operator",
                )
            )
        return ContentRevisionHandoffBindingResult(
            binding_id=existing.id,
            review_disposition_id=existing.review_disposition_id,
            revision_base_content_version_id=(
                existing.revision_base_content_version_id
            ),
            replayed=True,
        )

    binding = ContentRevisionHandoffBinding(
        review_disposition_id=disposition.id,
        course_id=course.id,
        revision_base_content_version_id=review.target_content_version_id,
        content_version_id=candidate.id,
        bound_by_user_id=operator.id,
    )
    db.add(binding)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=operator.id,
            action="content.revision_handoff_bound",
            outcome="succeeded",
            resource_type="content_revision_handoff_binding",
            resource_id=binding.id,
            request_id=new_id(),
            details={
                "course_id": course.id,
                "review_key": review.review_key,
                "review_disposition_id": disposition.id,
                "revision_base_content_version_id": (
                    review.target_content_version_id
                ),
                "content_version_id": candidate.id,
            },
        )
    )
    db.flush()
    return ContentRevisionHandoffBindingResult(
        binding_id=binding.id,
        review_disposition_id=binding.review_disposition_id,
        revision_base_content_version_id=binding.revision_base_content_version_id,
        replayed=False,
    )


def require_current_content_revision_handoff_for_publish(
    db: Session,
    *,
    content_version_id: str,
    course_id: str,
) -> None:
    bindings = list(
        db.scalars(
            select(ContentRevisionHandoffBinding).where(
                ContentRevisionHandoffBinding.content_version_id == content_version_id
            )
        )
    )
    if not bindings:
        return
    course_bindings = [
        binding for binding in bindings if binding.course_id == course_id
    ]
    if not course_bindings:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_course_unbound",
                "bound candidate cannot be published to an unbound course",
            )
        )
    if len(course_bindings) != len(bindings):
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_course_unbound",
                "bound candidate cannot be published to an unbound course",
            )
        )
    course = db.get(Course, course_id)
    if course is None:
        raise _blocked(
            HandoffBindingBlocker(
                "revision_handoff_course_not_found",
                "course does not exist",
            )
        )
    blockers: list[HandoffBindingBlocker] = []
    for binding in course_bindings:
        disposition = db.get(
            MasteryInheritanceReviewDisposition,
            binding.review_disposition_id,
        )
        if disposition is None:
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_disposition_not_current",
                    "bound disposition no longer exists",
                )
            )
            continue
        review = db.get(MasteryInheritanceReview, disposition.review_id)
        if review is None:
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_disposition_not_current",
                    "bound disposition no longer has a review",
                )
            )
            continue
        current_binding_id = _current_course_current_binding_id(
            db,
            course_id=course.id,
            content_version_id=review.target_content_version_id,
        )
        if (
            current_binding_id is None
            or review.course_path_binding_id != current_binding_id
            or disposition.course_path_binding_id != current_binding_id
        ):
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_generation_not_current",
                    "review and disposition no longer match the active course generation",
                )
            )
            continue
        current = _current_disposition(db, review_id=disposition.review_id)
        if (
            current is None
            or current.id != disposition.id
            or current.action != "content_revision"
        ):
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_disposition_not_current",
                    "bound disposition is no longer the current content_revision",
                )
            )
            continue
        if (
            review.course_id != course.id
            or disposition.course_id != course.id
            or binding.course_id != course.id
            or binding.revision_base_content_version_id
            != review.target_content_version_id
            or disposition.course_id != binding.course_id
        ):
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_context_conflict",
                    "review, disposition, and binding course or baseline diverge",
                )
            )
            continue
        if course.current_content_version_id != binding.revision_base_content_version_id:
            blockers.append(
                HandoffBindingBlocker(
                    "revision_handoff_base_not_current",
                    "course current version is no longer the bound revision baseline",
                )
            )
    if blockers:
        raise ContentRevisionHandoffBindingBlocked(blockers)


@dataclass(frozen=True)
class HandoffConsumptionBlocker:
    code: str
    message: str


class ContentRevisionHandoffConsumptionBlocked(RuntimeError):
    def __init__(self, blockers: list[HandoffConsumptionBlocker]) -> None:
        super().__init__("content revision handoff cannot be consumed")
        self.blockers = blockers


def consume_content_revision_handoffs_for_publish(
    db: Session,
    *,
    content_version_id: str,
    course_id: str,
    release_consumption_id: str,
    consumed_by_user_id: str | None,
) -> list[ContentRevisionHandoffConsumption]:
    """Record append-only consumption of every handoff binding for a released
    candidate and course inside the publish transaction."""
    bindings = list(
        db.scalars(
            select(ContentRevisionHandoffBinding).where(
                ContentRevisionHandoffBinding.content_version_id
                == content_version_id,
                ContentRevisionHandoffBinding.course_id == course_id,
            )
        )
    )
    if not bindings:
        return []
    existing = db.scalars(
        select(ContentRevisionHandoffConsumption).where(
            ContentRevisionHandoffConsumption.binding_id.in_(
                [binding.id for binding in bindings]
            )
        )
    )
    if existing.first() is not None:
        raise ContentRevisionHandoffConsumptionBlocked(
            [
                HandoffConsumptionBlocker(
                    "revision_handoff_already_consumed",
                    "bound content revision handoff has already been consumed "
                    "for this release",
                )
            ]
        )

    consumed_rows: list[ContentRevisionHandoffConsumption] = []
    for binding in bindings:
        consumed = ContentRevisionHandoffConsumption(
            binding_id=binding.id,
            course_id=binding.course_id,
            content_version_id=binding.content_version_id,
            release_consumption_id=release_consumption_id,
            consumed_by_user_id=consumed_by_user_id,
        )
        db.add(consumed)
        db.add(
            AuditEvent(
                actor_user_id=consumed_by_user_id,
                action="content.revision_handoff_consumed",
                outcome="succeeded",
                resource_type="content_revision_handoff_consumption",
                resource_id=consumed.id,
                request_id=new_id(),
                details={
                    "course_id": course_id,
                    "content_version_id": content_version_id,
                    "binding_id": binding.id,
                    "release_consumption_id": release_consumption_id,
                },
            )
        )
        consumed_rows.append(consumed)
    db.flush()
    return consumed_rows
