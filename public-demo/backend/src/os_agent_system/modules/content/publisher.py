from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.access import acquire_learning_path_authority_lock
from os_agent_system.modules.content.approval import _runtime_parameter_states_are_canonical
from os_agent_system.modules.content.governance import GOVERNANCE_REPORT_KEY
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.release_policy import (
    content_redistribution_rights_verified,
    is_exam_408_path_content_version,
    is_original_408_content_version,
    is_wangdao_408_content_version,
)
from os_agent_system.modules.content.revision_handoffs import (
    ContentRevisionHandoffBindingBlocked,
    ContentRevisionHandoffConsumptionBlocked,
    consume_content_revision_handoffs_for_publish,
    require_current_content_revision_handoff_for_publish,
)
from os_agent_system.modules.learning.inheritance_rechecks import (
    cancel_uncompleted_rechecks_for_replaced_course_version,
)
from os_agent_system.modules.release.assessment import (
    ReleaseAuthorizationBlocked,
    ReleaseAuthorizationEvidence,
    validate_release_authorization,
)
from os_agent_system.modules.release.models import ReleaseConsumption


@dataclass(frozen=True)
class ReleaseBlocker:
    code: str
    message: str


class ContentReleaseBlocked(RuntimeError):
    def __init__(self, blockers: list[ReleaseBlocker]) -> None:
        super().__init__("content version cannot be published")
        self.blockers = blockers


@dataclass(frozen=True)
class CoursePathReleasePreflight:
    version: ContentVersion
    course: Course
    active_binding: CoursePathContentBinding | None
    authorization: ReleaseAuthorizationEvidence


@dataclass(frozen=True)
class CoursePathRollbackPreflight:
    target_version: ContentVersion
    course: Course
    active_binding: CoursePathContentBinding
    authorization: ReleaseAuthorizationEvidence
    reason: str


@dataclass(frozen=True)
class CoursePathDisablePreflight:
    active_version: ContentVersion
    course: Course
    active_binding: CoursePathContentBinding
    authorization: ReleaseAuthorizationEvidence
    reason: str


def _require_privileged_actor(db: Session, actor_id: str) -> User:
    actor = db.get(User, actor_id)
    if actor is None or actor.status != "active":
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "publisher_not_active",
                    "publisher must be an active local user",
                )
            ]
        )
    privileged_role = db.scalar(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == actor_id,
            Role.code == "admin",
            UserRole.scope_type == "system",
            UserRole.scope_id.is_(None),
        )
    )
    if privileged_role is None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "publisher_not_authorized",
                    "publisher must hold a system-scoped admin role",
                )
            ]
        )
    return actor


def _content_release_blockers(
    db: Session,
    version: ContentVersion,
) -> list[ReleaseBlocker]:
    blockers: list[ReleaseBlocker] = []
    if version.validation_status != "ready":
        blockers.append(
            ReleaseBlocker(
                "validation_not_ready",
                f"validation status is {version.validation_status}",
            )
        )
    # A signed owner release may precede teacher review. Never manufacture
    # teacher_approved=True to make a validated pending-review course usable.
    if not _runtime_parameter_states_are_canonical(db, version.id):
        blockers.append(
            ReleaseBlocker(
                "runtime_parameters_not_canonical",
                "runtime parameters must be canonical before publication, "
                "independent of teacher review",
            )
        )
    if not content_redistribution_rights_verified(version):
        blockers.append(
            ReleaseBlocker(
                "content_redistribution_rights_unverified",
                "content redistribution or ownership rights are not verified",
            )
        )
    governance = (version.validation_report or {}).get(GOVERNANCE_REPORT_KEY)
    if isinstance(governance, dict) and governance.get("status") != "passed":
        blockers.append(
            ReleaseBlocker(
                "content_governance_failed",
                "automatic content governance has not passed",
            )
        )
    if version.status not in {"staging", "approved", "published"}:
        blockers.append(
            ReleaseBlocker(
                "invalid_lifecycle_state",
                f"content lifecycle state is {version.status}",
            )
        )
    current_materialization = content_materialization_sha256(db, version.id)
    if (
        version.materialization_sha256 is None
        or version.materialization_sha256 != current_materialization
    ):
        blockers.append(
            ReleaseBlocker(
                "content_materialization_mismatch",
                "database content no longer matches its approved digest",
            )
        )
    return blockers


def publish_content_version(
    db: Session,
    content_version_id: str,
    publisher_id: str | None,
    *,
    course_id: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> ContentVersion:
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="beginner",
    )
    version = db.get(ContentVersion, content_version_id)
    if version is None:
        raise LookupError(f"content version does not exist: {content_version_id}")

    blockers = _content_release_blockers(db, version)
    if is_exam_408_path_content_version(version):
        blockers.append(
            ReleaseBlocker(
                "path_specific_content_requires_path_publish",
                "exam 408 content must be published through its path binding",
            )
        )
    if blockers:
        raise ContentReleaseBlocked(blockers)

    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"course does not exist: {course_id}")
    if course.current_content_version_id == version.id:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "content_version_already_current",
                    "content version is already the course current version",
                )
            ]
        )

    if authorization_path is None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_authorization_missing",
                    "a current production release authorization file is required",
                )
            ]
        )
    try:
        authorization = validate_release_authorization(
            authorization_path,
            version,
            course_id=course.id,
            now=now,
            require_live_runtime=require_live_runtime,
        )
    except ReleaseAuthorizationBlocked as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(blocker.code, blocker.message)
                for blocker in error.blockers
            ]
        ) from error

    if (
        publisher_id is not None
        and publisher_id != authorization.publisher_user_id
    ):
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "publisher_identity_mismatch",
                    "requested publisher does not match the release authorization",
                )
            ]
        )
    bound_publisher_id = authorization.publisher_user_id
    _require_privileged_actor(db, bound_publisher_id)
    try:
        require_current_content_revision_handoff_for_publish(
            db,
            content_version_id=version.id,
            course_id=course.id,
        )
    except ContentRevisionHandoffBindingBlocked as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(blocker.code, blocker.message)
                for blocker in error.blockers
            ]
        ) from error

    existing_consumption = db.scalar(
        select(ReleaseConsumption)
        .where(
            or_(
                ReleaseConsumption.release_id == authorization.release_id,
                ReleaseConsumption.authorization_file_sha256
                == authorization.authorization_file_sha256,
            )
        )
        .limit(1)
    )
    if existing_consumption is not None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_authorization_replayed",
                    "release authorization has already been consumed",
                )
            ]
        )

    try:
        with db.begin_nested():
            previous_content_version_id = course.current_content_version_id
            validation_report = dict(version.validation_report or {})
            validation_report["release_authorization"] = {
                "release_id": authorization.release_id,
                "approved_by": authorization.approved_by,
                "approved_at": authorization.approved_at.isoformat(),
                "expires_at": authorization.expires_at.isoformat(),
                "authorization_file_sha256": (
                    authorization.authorization_file_sha256
                ),
            }
            version.validation_report = validation_report
            version.status = "published"
            version.published_by = bound_publisher_id
            version.published_at = now or utc_now()
            course.current_content_version_id = version.id
            cancel_uncompleted_rechecks_for_replaced_course_version(
                db,
                course_id=course.id,
                current_content_version_id=version.id,
                actor_user_id=bound_publisher_id,
            )
            release_consumption = ReleaseConsumption(
                release_id=authorization.release_id,
                authorization_file_sha256=(
                    authorization.authorization_file_sha256
                ),
                content_version_id=version.id,
                approved_by=authorization.approved_by,
                publisher_id=bound_publisher_id,
                consumed_at=version.published_at,
            )
            db.add(release_consumption)
            db.flush()
            try:
                consume_content_revision_handoffs_for_publish(
                    db,
                    content_version_id=version.id,
                    course_id=course.id,
                    release_consumption_id=release_consumption.id,
                    consumed_by_user_id=bound_publisher_id,
                )
            except ContentRevisionHandoffConsumptionBlocked as error:
                raise ContentReleaseBlocked(
                    [
                        ReleaseBlocker(blocker.code, blocker.message)
                        for blocker in error.blockers
                    ]
                ) from error
            db.add(
                AuditEvent(
                    actor_user_id=bound_publisher_id,
                    action="content.publish",
                    outcome="succeeded",
                    resource_type="content_version",
                    resource_id=version.id,
                    request_id=new_id(),
                    details={
                        "course_id": course.id,
                        "previous_content_version_id": previous_content_version_id,
                        "release_id": authorization.release_id,
                        "authorization_file_sha256": (
                            authorization.authorization_file_sha256
                        ),
                    },
                )
            )
            db.flush()
    except IntegrityError as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_database_conflict",
                    "release state changed concurrently; re-check before retrying",
                )
            ]
        ) from error
    return version


def _active_course_path_binding(
    db: Session,
    *,
    course_id: str,
    path_type: str,
    lock: bool,
) -> CoursePathContentBinding | None:
    query = select(CoursePathContentBinding).where(
        CoursePathContentBinding.course_id == course_id,
        CoursePathContentBinding.path_type == path_type,
        CoursePathContentBinding.status == "active",
    )
    if lock:
        query = query.with_for_update()
    return db.scalar(query)


def _path_release_authorization(
    db: Session,
    version: ContentVersion,
    publisher_id: str | None,
    *,
    course_id: str,
    path_type: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    operation: str,
    reason: str | None = None,
    require_live_runtime: bool = False,
) -> ReleaseAuthorizationEvidence:
    if authorization_path is None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_authorization_missing",
                    "a current production release authorization file is required",
                )
            ]
        )
    try:
        authorization = validate_release_authorization(
            authorization_path,
            version,
            course_id=course_id,
            now=now,
            expected_operation=operation,
            expected_path_type=path_type,
            expected_reason=reason,
            require_live_runtime=require_live_runtime,
        )
    except ReleaseAuthorizationBlocked as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(blocker.code, blocker.message)
                for blocker in error.blockers
            ]
        ) from error
    if (
        publisher_id is not None
        and publisher_id != authorization.publisher_user_id
    ):
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "publisher_identity_mismatch",
                    "requested publisher does not match the release authorization",
                )
            ]
        )
    bound_publisher_id = authorization.publisher_user_id
    _require_privileged_actor(db, bound_publisher_id)
    existing_consumption = db.scalar(
        select(ReleaseConsumption)
        .where(
            or_(
                ReleaseConsumption.release_id == authorization.release_id,
                ReleaseConsumption.authorization_file_sha256
                == authorization.authorization_file_sha256,
            )
        )
        .limit(1)
    )
    if existing_consumption is not None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_authorization_replayed",
                    "release authorization has already been consumed",
                )
            ]
        )
    return authorization


def _course_path_publish_preflight(
    db: Session,
    content_version_id: str,
    publisher_id: str | None,
    *,
    course_id: str,
    path_type: str,
    authorization_path: Path | None,
    now: datetime | None,
    lock_active_binding: bool,
    require_live_runtime: bool,
) -> CoursePathReleasePreflight:
    if lock_active_binding:
        acquire_learning_path_authority_lock(
            db,
            course_id=course_id,
            path_type=path_type,
        )
    blockers: list[ReleaseBlocker] = []
    if path_type != "exam_408":
        blockers.append(
            ReleaseBlocker(
                "unsupported_content_path",
                "only the exam_408 path has an independent content binding",
            )
        )
    version = db.get(ContentVersion, content_version_id)
    if version is None:
        raise LookupError(f"content version does not exist: {content_version_id}")
    blockers.extend(_content_release_blockers(db, version))
    if is_wangdao_408_content_version(version):
        blockers.append(
            ReleaseBlocker(
                "wangdao_408_route_retired",
                (
                    "the Wangdao 408 publication route is retired; "
                    "only original 408 content is accepted"
                ),
            )
        )
    elif not is_original_408_content_version(version):
        blockers.append(
            ReleaseBlocker(
                "path_content_package_invalid",
                "exam_408 path publication requires an original 408 content package",
            )
        )
    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"course does not exist: {course_id}")
    if course.status != "active":
        blockers.append(
            ReleaseBlocker(
                "release_course_inactive",
                "path content can be published only to an active course",
            )
        )
    active_binding = (
        _active_course_path_binding(
            db,
            course_id=course.id,
            path_type=path_type,
            lock=lock_active_binding,
        )
        if path_type == "exam_408"
        else None
    )
    if (
        active_binding is not None
        and active_binding.content_version_id == version.id
    ):
        blockers.append(
            ReleaseBlocker(
                "content_path_version_already_active",
                "content version is already active for this course path",
            )
        )
    if blockers:
        raise ContentReleaseBlocked(blockers)
    authorization = _path_release_authorization(
        db,
        version,
        publisher_id,
        course_id=course.id,
        path_type=path_type,
        authorization_path=authorization_path,
        now=now,
        operation="publish_course_path",
        require_live_runtime=require_live_runtime,
    )
    return CoursePathReleasePreflight(
        version=version,
        course=course,
        active_binding=active_binding,
        authorization=authorization,
    )


def check_course_path_content_version(
    db: Session,
    content_version_id: str,
    publisher_id: str | None,
    *,
    course_id: str,
    path_type: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> CoursePathReleasePreflight:
    return _course_path_publish_preflight(
        db,
        content_version_id,
        publisher_id,
        course_id=course_id,
        path_type=path_type,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=False,
        require_live_runtime=require_live_runtime,
    )


def publish_course_path_content_version(
    db: Session,
    content_version_id: str,
    publisher_id: str | None,
    *,
    course_id: str,
    path_type: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> ContentVersion:
    preflight = _course_path_publish_preflight(
        db,
        content_version_id,
        publisher_id,
        course_id=course_id,
        path_type=path_type,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=True,
        require_live_runtime=require_live_runtime,
    )
    version = preflight.version
    course = preflight.course
    active_binding = preflight.active_binding
    authorization = preflight.authorization
    bound_publisher_id = authorization.publisher_user_id

    released_at = now or utc_now()
    previous_content_version_id = (
        active_binding.content_version_id if active_binding is not None else None
    )
    try:
        with db.begin_nested():
            if active_binding is not None:
                active_binding.status = "retired"
            validation_report = dict(version.validation_report or {})
            validation_report["path_release_authorization"] = {
                "release_id": authorization.release_id,
                "course_id": course.id,
                "path_type": path_type,
                "approved_by": authorization.approved_by,
                "approved_at": authorization.approved_at.isoformat(),
                "expires_at": authorization.expires_at.isoformat(),
                "authorization_file_sha256": (
                    authorization.authorization_file_sha256
                ),
            }
            version.validation_report = validation_report
            if version.status != "published":
                version.status = "published"
                version.published_by = bound_publisher_id
                version.published_at = released_at
            db.flush()
            binding = CoursePathContentBinding(
                course_id=course.id,
                path_type=path_type,
                content_version_id=version.id,
                status="active",
                bound_at=released_at,
                bound_by_user_id=bound_publisher_id,
            )
            consumption = ReleaseConsumption(
                release_id=authorization.release_id,
                authorization_file_sha256=(
                    authorization.authorization_file_sha256
                ),
                content_version_id=version.id,
                approved_by=authorization.approved_by,
                publisher_id=bound_publisher_id,
                consumed_at=released_at,
            )
            db.add_all([binding, consumption])
            db.flush()
            db.add(
                AuditEvent(
                    actor_user_id=bound_publisher_id,
                    action="content.path_publish",
                    outcome="succeeded",
                    resource_type="course_path_content_binding",
                    resource_id=binding.id,
                    request_id=new_id(),
                    details={
                        "course_id": course.id,
                        "path_type": path_type,
                        "content_version_id": version.id,
                        "previous_content_version_id": previous_content_version_id,
                        "course_current_content_version_id": (
                            course.current_content_version_id
                        ),
                        "release_id": authorization.release_id,
                        "authorization_file_sha256": (
                            authorization.authorization_file_sha256
                        ),
                    },
                )
            )
            db.flush()
    except IntegrityError as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_database_conflict",
                    "release state changed concurrently; re-check before retrying",
                )
            ]
        ) from error
    return version


def _normalize_rollback_reason(reason: str) -> str:
    normalized = reason.strip()
    if (
        not 8 <= len(normalized) <= 500
        or "\n" in normalized
        or "\r" in normalized
    ):
        raise ValueError(
            "rollback reason must be a single line of 8 to 500 characters"
        )
    return normalized


def _course_path_rollback_preflight(
    db: Session,
    *,
    target_content_version_id: str,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None,
    now: datetime | None,
    lock_active_binding: bool,
    require_live_runtime: bool,
) -> CoursePathRollbackPreflight:
    if lock_active_binding:
        acquire_learning_path_authority_lock(
            db,
            course_id=course_id,
            path_type=path_type,
        )
    normalized_reason = _normalize_rollback_reason(reason)
    blockers: list[ReleaseBlocker] = []
    if path_type != "exam_408":
        blockers.append(
            ReleaseBlocker(
                "unsupported_content_path",
                "only the exam_408 path has an independent content binding",
            )
        )
    target = db.get(ContentVersion, target_content_version_id)
    if target is None:
        raise LookupError(
            f"content version does not exist: {target_content_version_id}"
        )
    blockers.extend(_content_release_blockers(db, target))
    if is_wangdao_408_content_version(target):
        blockers.append(
            ReleaseBlocker(
                "wangdao_408_route_retired",
                "the Wangdao 408 rollback route is retired; only original 408 content is accepted",
            )
        )
    elif not is_original_408_content_version(target):
        blockers.append(
            ReleaseBlocker(
                "path_content_package_invalid",
                "exam_408 path rollback requires an original 408 content package",
            )
        )
    if target.status != "published":
        blockers.append(
            ReleaseBlocker(
                "rollback_target_not_published",
                "path rollback target must remain a published content version",
            )
        )
    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"course does not exist: {course_id}")
    if course.status != "active":
        blockers.append(
            ReleaseBlocker(
                "release_course_inactive",
                "path content can be rolled back only on an active course",
            )
        )
    active_binding = (
        _active_course_path_binding(
            db,
            course_id=course.id,
            path_type=path_type,
            lock=lock_active_binding,
        )
        if path_type == "exam_408"
        else None
    )
    if active_binding is None:
        blockers.append(
            ReleaseBlocker(
                "content_path_binding_missing",
                "course path has no active content binding to roll back",
            )
        )
    elif active_binding.content_version_id == target.id:
        blockers.append(
            ReleaseBlocker(
                "rollback_target_already_active",
                "rollback target is already active for this course path",
            )
        )
    if blockers:
        raise ContentReleaseBlocked(blockers)
    assert active_binding is not None
    authorization = _path_release_authorization(
        db,
        target,
        actor_id,
        course_id=course.id,
        path_type=path_type,
        authorization_path=authorization_path,
        now=now,
        operation="rollback_course_path",
        reason=normalized_reason,
        require_live_runtime=require_live_runtime,
    )
    return CoursePathRollbackPreflight(
        target_version=target,
        course=course,
        active_binding=active_binding,
        authorization=authorization,
        reason=normalized_reason,
    )


def check_course_path_rollback(
    db: Session,
    *,
    target_content_version_id: str,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> CoursePathRollbackPreflight:
    return _course_path_rollback_preflight(
        db,
        target_content_version_id=target_content_version_id,
        actor_id=actor_id,
        course_id=course_id,
        path_type=path_type,
        reason=reason,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=False,
        require_live_runtime=require_live_runtime,
    )


def rollback_course_path_content_version(
    db: Session,
    *,
    target_content_version_id: str,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> CoursePathContentBinding:
    preflight = _course_path_rollback_preflight(
        db,
        target_content_version_id=target_content_version_id,
        actor_id=actor_id,
        course_id=course_id,
        path_type=path_type,
        reason=reason,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=True,
        require_live_runtime=require_live_runtime,
    )
    rolled_back_at = now or utc_now()
    actor = preflight.authorization.publisher_user_id
    previous_content_version_id = preflight.active_binding.content_version_id
    try:
        with db.begin_nested():
            preflight.active_binding.status = "retired"
            binding = CoursePathContentBinding(
                course_id=preflight.course.id,
                path_type=path_type,
                content_version_id=preflight.target_version.id,
                status="active",
                bound_at=rolled_back_at,
                bound_by_user_id=actor,
            )
            consumption = ReleaseConsumption(
                release_id=preflight.authorization.release_id,
                authorization_file_sha256=(
                    preflight.authorization.authorization_file_sha256
                ),
                content_version_id=preflight.target_version.id,
                approved_by=preflight.authorization.approved_by,
                publisher_id=actor,
                consumed_at=rolled_back_at,
            )
            db.add_all([binding, consumption])
            db.flush()
            db.add(
                AuditEvent(
                    actor_user_id=actor,
                    action="content.path_rollback",
                    outcome="succeeded",
                    resource_type="course_path_content_binding",
                    resource_id=binding.id,
                    request_id=new_id(),
                    details={
                        "course_id": preflight.course.id,
                        "path_type": path_type,
                        "reason": preflight.reason,
                        "previous_content_version_id": (
                            previous_content_version_id
                        ),
                        "target_content_version_id": (
                            preflight.target_version.id
                        ),
                        "course_current_content_version_id": (
                            preflight.course.current_content_version_id
                        ),
                        "release_id": preflight.authorization.release_id,
                        "authorization_file_sha256": (
                            preflight.authorization.authorization_file_sha256
                        ),
                    },
                )
            )
            db.flush()
    except IntegrityError as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_database_conflict",
                    "release state changed concurrently; re-check before retrying",
                )
            ]
        ) from error
    return binding


def _course_path_disable_preflight(
    db: Session,
    *,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None,
    now: datetime | None,
    lock_active_binding: bool,
    require_live_runtime: bool,
) -> CoursePathDisablePreflight:
    if lock_active_binding:
        acquire_learning_path_authority_lock(
            db,
            course_id=course_id,
            path_type=path_type,
        )
    normalized_reason = _normalize_rollback_reason(reason)
    blockers: list[ReleaseBlocker] = []
    if path_type != "exam_408":
        blockers.append(
            ReleaseBlocker(
                "unsupported_content_path",
                "only the exam_408 path has an independent content binding",
            )
        )
    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"course does not exist: {course_id}")
    active_binding = (
        _active_course_path_binding(
            db,
            course_id=course.id,
            path_type=path_type,
            lock=lock_active_binding,
        )
        if path_type == "exam_408"
        else None
    )
    if active_binding is None:
        blockers.append(
            ReleaseBlocker(
                "content_path_binding_missing",
                "course path has no active content binding to disable",
            )
        )
        active_version = None
    else:
        active_version = db.get(
            ContentVersion,
            active_binding.content_version_id,
        )
        if active_version is None:
            blockers.append(
                ReleaseBlocker(
                    "content_path_version_missing",
                    "active course-path content version is missing",
                )
            )
    if blockers:
        raise ContentReleaseBlocked(blockers)
    assert active_binding is not None
    assert active_version is not None
    authorization = _path_release_authorization(
        db,
        active_version,
        actor_id,
        course_id=course.id,
        path_type=path_type,
        authorization_path=authorization_path,
        now=now,
        operation="disable_course_path",
        reason=normalized_reason,
        require_live_runtime=require_live_runtime,
    )
    return CoursePathDisablePreflight(
        active_version=active_version,
        course=course,
        active_binding=active_binding,
        authorization=authorization,
        reason=normalized_reason,
    )


def check_course_path_disable(
    db: Session,
    *,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> CoursePathDisablePreflight:
    return _course_path_disable_preflight(
        db,
        actor_id=actor_id,
        course_id=course_id,
        path_type=path_type,
        reason=reason,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=False,
        require_live_runtime=require_live_runtime,
    )


def disable_course_path(
    db: Session,
    *,
    actor_id: str | None,
    course_id: str,
    path_type: str,
    reason: str,
    authorization_path: Path | None = None,
    now: datetime | None = None,
    require_live_runtime: bool = False,
) -> CoursePathContentBinding:
    preflight = _course_path_disable_preflight(
        db,
        actor_id=actor_id,
        course_id=course_id,
        path_type=path_type,
        reason=reason,
        authorization_path=authorization_path,
        now=now,
        lock_active_binding=True,
        require_live_runtime=require_live_runtime,
    )
    disabled_at = now or utc_now()
    actor = preflight.authorization.publisher_user_id
    try:
        with db.begin_nested():
            preflight.active_binding.status = "retired"
            consumption = ReleaseConsumption(
                release_id=preflight.authorization.release_id,
                authorization_file_sha256=(
                    preflight.authorization.authorization_file_sha256
                ),
                content_version_id=preflight.active_version.id,
                approved_by=preflight.authorization.approved_by,
                publisher_id=actor,
                consumed_at=disabled_at,
            )
            db.add(consumption)
            db.flush()
            db.add(
                AuditEvent(
                    actor_user_id=actor,
                    action="content.path_disable",
                    outcome="succeeded",
                    resource_type="course_path_content_binding",
                    resource_id=preflight.active_binding.id,
                    request_id=new_id(),
                    details={
                        "course_id": preflight.course.id,
                        "path_type": path_type,
                        "content_version_id": preflight.active_version.id,
                        "reason": preflight.reason,
                        "release_id": preflight.authorization.release_id,
                        "authorization_file_sha256": (
                            preflight.authorization.authorization_file_sha256
                        ),
                    },
                )
            )
            db.flush()
    except IntegrityError as error:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "release_database_conflict",
                    "release state changed concurrently; re-check before retrying",
                )
            ]
        ) from error
    return preflight.active_binding


def rollback_content_version(
    db: Session,
    *,
    course_id: str,
    target_content_version_id: str,
    actor_id: str,
    reason: str,
    now: datetime | None = None,
) -> Course:
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="beginner",
    )
    _require_privileged_actor(db, actor_id)
    normalized_reason = reason.strip()
    if (
        not 8 <= len(normalized_reason) <= 500
        or "\n" in normalized_reason
        or "\r" in normalized_reason
    ):
        raise ValueError("rollback reason must be a single line of 8 to 500 characters")

    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"course does not exist: {course_id}")
    previous_content_version_id = course.current_content_version_id
    if previous_content_version_id is None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "course_current_content_version_missing",
                    "course has no current content version to roll back",
                )
            ]
        )
    if previous_content_version_id == target_content_version_id:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "rollback_target_already_current",
                    "rollback target is already the course current content version",
                )
            ]
        )
    previous_version = db.get(ContentVersion, previous_content_version_id)
    if previous_version is None:
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "course_current_content_version_invalid",
                    "course current content version no longer exists",
                )
            ]
        )
    target_version = db.get(ContentVersion, target_content_version_id)
    if target_version is None:
        raise LookupError(
            f"content version does not exist: {target_content_version_id}"
        )
    if is_exam_408_path_content_version(target_version):
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "path_specific_content_requires_path_rollback",
                    "exam 408 content can be restored only through its path binding",
                )
            ]
        )
    if target_version.status != "published":
        raise ContentReleaseBlocked(
            [
                ReleaseBlocker(
                    "rollback_target_not_published",
                    "rollback target must remain a published content version",
                )
            ]
        )

    consumption = db.scalar(
        select(ReleaseConsumption)
        .where(
            ReleaseConsumption.content_version_id == previous_version.id,
            ReleaseConsumption.rolled_back_at.is_(None),
        )
        .order_by(ReleaseConsumption.consumed_at.desc())
        .limit(1)
    )
    rolled_back_at = now or utc_now()
    course.current_content_version_id = target_version.id
    cancel_uncompleted_rechecks_for_replaced_course_version(
        db,
        course_id=course.id,
        current_content_version_id=target_version.id,
        actor_user_id=actor_id,
    )
    if consumption is not None:
        consumption.rolled_back_at = rolled_back_at
    db.add(
        AuditEvent(
            actor_user_id=actor_id,
            action="content.rollback",
            outcome="succeeded",
            resource_type="course",
            resource_id=course.id,
            request_id=new_id(),
            details={
                "reason": normalized_reason,
                "previous_content_version_id": previous_version.id,
                "target_content_version_id": target_version.id,
                "rolled_back_at": rolled_back_at.isoformat(),
            },
        )
    )
    db.flush()
    return course
