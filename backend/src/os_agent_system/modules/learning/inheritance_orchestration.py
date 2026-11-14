from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.inheritance import (
    VersionInheritanceError,
    derive_mastery_for_target_version,
)
from os_agent_system.modules.learning.models import MasteryInheritanceRun, MasteryState


@dataclass(frozen=True)
class MasteryInheritanceBatchResult:
    run_id: str
    eligible_learner_count: int
    inherited_count: int
    review_required_count: int
    preserved_count: int
    replayed: bool


def run_mastery_inheritance_for_current_course(
    db: Session,
    *,
    actor_id: str,
    course_id: str,
    source_content_version_id: str,
    target_content_version_id: str,
    rule_version: str,
) -> MasteryInheritanceBatchResult:
    """Explicitly derive one course's safe target-version baseline once.

    This is deliberately not called by publish or ordinary learning requests.
    It accepts only an active, system-scoped administrator and records aggregate
    operator evidence without placing learner identifiers in audit details.
    """
    if source_content_version_id == target_content_version_id:
        raise VersionInheritanceError("source and target content versions must differ")
    if not rule_version:
        raise VersionInheritanceError("inheritance rule version is required")
    _require_system_admin_actor(db, actor_id)
    course = db.scalar(
        select(Course).where(Course.id == course_id).with_for_update()
    )
    if course is None:
        raise VersionInheritanceError("course does not exist")
    if course.current_content_version_id != target_content_version_id:
        raise VersionInheritanceError("target content version is not the course current version")
    source = db.get(ContentVersion, source_content_version_id)
    target = db.get(ContentVersion, target_content_version_id)
    if source is None:
        raise VersionInheritanceError("source content version does not exist")
    if target is None:
        raise VersionInheritanceError("target content version does not exist")
    if source.status != "published":
        raise VersionInheritanceError("source content version is not readable")
    if target.status != "published":
        raise VersionInheritanceError("target content version is not published")

    existing = db.scalar(
        select(MasteryInheritanceRun).where(
            MasteryInheritanceRun.course_id == course_id,
            MasteryInheritanceRun.source_content_version_id
            == source_content_version_id,
            MasteryInheritanceRun.target_content_version_id
            == target_content_version_id,
            MasteryInheritanceRun.rule_version == rule_version,
        )
    )
    if existing is not None:
        return _batch_result(existing, replayed=True)

    learner_ids = tuple(
        db.scalars(
            select(Enrollment.user_id)
            .join(User, User.id == Enrollment.user_id)
            .join(
                MasteryState,
                (MasteryState.user_id == Enrollment.user_id)
                & (MasteryState.course_id == Enrollment.course_id),
            )
            .where(
                Enrollment.course_id == course_id,
                Enrollment.status == "active",
                User.status == "active",
                MasteryState.content_version_id == source_content_version_id,
                MasteryState.course_path_binding_id.is_(None),
            )
            .distinct()
            .order_by(Enrollment.user_id)
        )
    )
    run = MasteryInheritanceRun(
        course_id=course_id,
        source_content_version_id=source_content_version_id,
        target_content_version_id=target_content_version_id,
        rule_version=rule_version,
        actor_user_id=actor_id,
        eligible_learner_count=len(learner_ids),
        status="running",
    )
    db.add(run)
    db.flush()

    inherited_count = 0
    review_required_count = 0
    preserved_count = 0
    for learner_id in learner_ids:
        result = derive_mastery_for_target_version(
            db,
            user_id=learner_id,
            course_id=course_id,
            source_content_version_id=source_content_version_id,
            target_content_version_id=target_content_version_id,
            rule_version=rule_version,
        )
        inherited_count += len(result.inherited_target_source_ids)
        review_required_count += len(result.review_required_target_source_ids)
        preserved_count += len(result.preserved_target_source_ids)

    run.inherited_count = inherited_count
    run.review_required_count = review_required_count
    run.preserved_count = preserved_count
    run.status = "completed"
    run.completed_at = utc_now()
    db.add(
        AuditEvent(
            actor_user_id=actor_id,
            action="learning.mastery_inheritance.run",
            outcome="succeeded",
            resource_type="mastery_inheritance_run",
            resource_id=run.id,
            request_id=new_id(),
            details={
                "course_id": course_id,
                "source_content_version_id": source_content_version_id,
                "target_content_version_id": target_content_version_id,
                "rule_version": rule_version,
                "eligible_learner_count": len(learner_ids),
                "inherited_count": inherited_count,
                "review_required_count": review_required_count,
                "preserved_count": preserved_count,
            },
        )
    )
    db.flush()
    return _batch_result(run, replayed=False)


def _require_system_admin_actor(db: Session, actor_id: str) -> User:
    actor = db.get(User, actor_id)
    if actor is None or actor.status != "active":
        raise VersionInheritanceError("actor must be an active local user")
    admin_role = db.scalar(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == actor_id,
            Role.code == "admin",
            UserRole.scope_type == "system",
            UserRole.scope_id.is_(None),
        )
    )
    if admin_role is None:
        raise VersionInheritanceError("actor must hold a system-scoped admin role")
    return actor


def _batch_result(
    run: MasteryInheritanceRun,
    *,
    replayed: bool,
) -> MasteryInheritanceBatchResult:
    return MasteryInheritanceBatchResult(
        run_id=run.id,
        eligible_learner_count=run.eligible_learner_count,
        inherited_count=run.inherited_count,
        review_required_count=run.review_required_count,
        preserved_count=run.preserved_count,
        replayed=replayed,
    )
