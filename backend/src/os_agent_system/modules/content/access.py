from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal, cast

from sqlalchemy import or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.database_api import ReviewBindingResult
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.release_policy import (
    is_original_408_content_version,
)


class ContentVersionAccessError(LookupError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PreviewBindingBlocker:
    code: str
    message: str


class PreviewBindingBlocked(RuntimeError):
    def __init__(self, blockers: list[PreviewBindingBlocker]) -> None:
        super().__init__("course path cannot be bound for online teacher review")
        self.blockers = blockers


def acquire_learning_path_authority_lock(
    db: Session,
    *,
    course_id: str,
    path_type: str,
    shared: bool = False,
) -> None:
    """Keep path changes exclusive while permitting independent shared readers."""

    if db.get_bind().dialect.name != "postgresql":
        return
    authority_scope = (
        "exam_408" if path_type == "exam_408" else "course_current"
    )
    lock_function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    db.execute(
        text(f"SELECT {lock_function}(hashtextextended(:authority_key, 0))"),
        {
            "authority_key": (
                f"os-agent:learning-path-authority:{course_id}:{authority_scope}"
            )
        },
    )


def _is_release_ready(version: ContentVersion) -> bool:
    # Publication is the owner's release decision. Teacher review is truthful,
    # independent metadata and may happen after a validated course is published.
    return version.validation_status == "ready" and (
        version.status == "published" or version.teacher_approved
    )


def require_exam_408_generation_binding(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
    binding_id: str | None = None,
) -> str:
    """Keep a write on the exact active 408 generation, including same-version restores."""
    acquire_learning_path_authority_lock(db, course_id=course_id, path_type="exam_408")
    current_id = db.scalar(select(CoursePathContentBinding.id).where(
        CoursePathContentBinding.course_id == course_id,
        CoursePathContentBinding.path_type == "exam_408",
        CoursePathContentBinding.content_version_id == content_version_id,
        CoursePathContentBinding.status == "active",
    ))
    if current_id is None or (binding_id is not None and current_id != binding_id):
        raise ContentVersionAccessError("content_generation_changed")
    return current_id


def bind_course_current_teacher_review(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
    actor_user_id: str,
    request_id: str,
) -> ReviewBindingResult:
    """Bind a course-current candidate and verify the actual staged row digest."""
    from os_agent_system.modules.content.database_api import (
        ContentDatabaseError,
        bind_course_current_review,
    )
    from os_agent_system.modules.content.materialization import content_materialization_sha256

    # A failed read-back must undo both binding and audit, even if a caller
    # catches the domain error and keeps using its enclosing transaction.
    try:
        with db.begin_nested():
            result = bind_course_current_review(
                db, course_id=course_id, content_version_id=content_version_id,
                actor_user_id=actor_user_id, request_id=request_id,
            )
            expected = db.scalar(select(ContentVersion.materialization_sha256).where(
                ContentVersion.id == content_version_id
            ))
            if expected != content_materialization_sha256(db, content_version_id):
                raise PreviewBindingBlocked([PreviewBindingBlocker(
                    "content_materialization_mismatch",
                    "staged content changed after its validated digest was bound",
                )])
            return result
    except ContentDatabaseError as error:
        raise PreviewBindingBlocked([PreviewBindingBlocker(error.code, error.code)]) from error
    except DBAPIError as error:
        raise PreviewBindingBlocked([PreviewBindingBlocker(
            "content_review_database_unavailable",
            "review binding could not be verified; no binding was retained",
        )]) from error


def _has_exact_preview_binding(
    db: Session,
    user_id: str,
    content_version_id: str,
) -> bool:
    binding_id = db.scalar(
        select(UserRole.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == user_id,
            Role.code == "content_previewer",
            UserRole.scope_type == "content_version",
            UserRole.scope_id == content_version_id,
        )
        .limit(1)
    )
    return binding_id is not None


def _is_teacher_review_ready(version: ContentVersion) -> bool:
    return (
        version.validation_status == "ready"
        and version.status in {"staging", "approved"}
        and (not version.teacher_approved or version.status == "approved")
        and is_original_408_content_version(version)
    )


def learning_path_access_mode(version: ContentVersion, path_type: str) -> str:
    if path_type == "exam_408" and _is_teacher_review_ready(version):
        return "teacher_review_online"
    return "public"


def bind_course_path_teacher_review(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
    actor_user_id: str,
    request_id: str | None = None,
) -> CoursePathContentBinding:
    """Bind one validation-ready original version as the exact online-review draft."""

    if db.get_bind().dialect.name == "postgresql":
        from os_agent_system.modules.content.database_api import (
            ContentDatabaseError,
            bind_course_current_review,
        )
        stable_request = request_id or hashlib.sha256(
            f"{course_id}:{content_version_id}:{actor_user_id}".encode()
        ).hexdigest()[:36]
        try:
            with db.begin_nested():
                result = bind_course_current_review(
                    db, course_id=course_id, content_version_id=content_version_id,
                    actor_user_id=actor_user_id, request_id=stable_request, exam_408=True,
                )
                binding = db.get(CoursePathContentBinding, result.binding_id)
                if binding is None:
                    raise ContentDatabaseError("content_review_database_unavailable")
                return binding
        except ContentDatabaseError as error:
            raise PreviewBindingBlocked([PreviewBindingBlocker(error.code, error.code)]) from error

    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="exam_408",
    )
    blockers: list[PreviewBindingBlocker] = []
    actor = db.get(User, actor_user_id)
    if actor is None or actor.status != "active":
        blockers.append(
            PreviewBindingBlocker(
                "preview_binder_not_active",
                "preview binder must be an active local user",
            )
        )
    else:
        admin_role = db.scalar(
            select(UserRole.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == actor_user_id,
                Role.code == "admin",
                UserRole.scope_type == "system",
                UserRole.scope_id.is_(None),
            )
            .limit(1)
        )
        if admin_role is None:
            blockers.append(
                PreviewBindingBlocker(
                    "preview_binder_not_authorized",
                    "preview binder must hold the system admin role",
                )
            )
    course = db.get(Course, course_id)
    if course is None:
        blockers.append(
            PreviewBindingBlocker(
                "preview_course_missing",
                "preview course does not exist",
            )
        )
    elif course.status != "active":
        blockers.append(
            PreviewBindingBlocker(
                "preview_course_inactive",
                "preview course must be active",
            )
        )
    version = db.get(ContentVersion, content_version_id)
    if version is None:
        blockers.append(
            PreviewBindingBlocker(
                "preview_content_version_missing",
                "preview content version does not exist",
            )
        )
    elif not _is_teacher_review_ready(version):
        blockers.append(
            PreviewBindingBlocker(
                "preview_content_version_not_ready",
                (
                    "preview content must be a validation-ready, unapproved "
                    "original exam-408 content package"
                ),
            )
        )
    if blockers:
        raise PreviewBindingBlocked(blockers)

    existing = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "draft",
        )
        .with_for_update()
        .limit(1)
    )
    if existing is not None and existing.content_version_id == content_version_id:
        return existing
    if existing is not None:
        existing.status = "retired"
        db.flush()

    binding = CoursePathContentBinding(
        course_id=course_id,
        path_type="exam_408",
        content_version_id=content_version_id,
        status="draft",
        bound_by_user_id=actor_user_id,
    )
    db.add(binding)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action="content.path_teacher_review_bind",
            outcome="succeeded",
            resource_type="course_path_content_binding",
            resource_id=binding.id,
            request_id=new_id(),
            details={
                "course_id": course_id,
                "path_type": "exam_408",
                "content_version_id": content_version_id,
                "previous_draft_binding_id": existing.id if existing else None,
                "teacher_approved": False,
            },
        )
    )
    return binding


def current_content_version_for_user(
    db: Session,
    user_id: str,
    *,
    course_id: str | None = None,
) -> ContentVersion | None:
    if course_id is not None:
        course = db.get(Course, course_id)
        if course is None or course.current_content_version_id is None:
            return None
        version = db.get(ContentVersion, course.current_content_version_id)
        if version is None or not _is_release_ready(version):
            return None
        if version.status == "published":
            return version
        if version.status == "approved" and _has_exact_preview_binding(
            db,
            user_id,
            version.id,
        ):
            return version
        return None
    preview_version = db.scalar(
        select(ContentVersion)
        .join(
            UserRole,
            UserRole.scope_id == ContentVersion.id,
        )
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == user_id,
            Role.code == "content_previewer",
            UserRole.scope_type == "content_version",
            ContentVersion.status.in_(("approved", "published")),
            ContentVersion.validation_status == "ready",
            or_(ContentVersion.teacher_approved.is_(True), ContentVersion.status == "published"),
        )
        .order_by(ContentVersion.created_at.desc(), ContentVersion.id)
        .limit(1)
    )
    if preview_version is not None:
        return preview_version
    return db.scalar(
        select(ContentVersion)
        .where(
            ContentVersion.status == "published",
            ContentVersion.validation_status == "ready",
        )
        .order_by(ContentVersion.created_at.desc(), ContentVersion.id)
        .limit(1)
    )


def content_version_for_learning_path(
    db: Session,
    user_id: str,
    *,
    course_id: str,
    path_type: str,
) -> ContentVersion | None:
    if path_type != "exam_408":
        from os_agent_system.modules.learning.course_current_authority import (
            resolve_course_current_authority,
        )

        authority = resolve_course_current_authority(
            db,
            user_id=user_id,
            course_id=course_id,
            path_type=cast(Literal["beginner", "final_review"], path_type),
        )
        return (
            db.get(ContentVersion, authority.content_version_id)
            if authority is not None
            else None
        )
    draft_binding = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "draft",
        )
        .limit(1)
    )
    if draft_binding is not None:
        draft_version = db.get(ContentVersion, draft_binding.content_version_id)
        if (
            draft_version is not None
            and _is_teacher_review_ready(draft_version)
            and _has_exact_preview_binding(db, user_id, draft_version.id)
        ):
            return draft_version
    binding = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        )
        .limit(1)
    )
    if binding is None:
        return None
    version = db.get(ContentVersion, binding.content_version_id)
    if (
        version is None
        or not _is_release_ready(version)
        or not is_original_408_content_version(version)
    ):
        return None
    if version.status == "published":
        return version
    return None


def current_content_versions_for_user(
    db: Session,
    user_id: str,
    *,
    courses: list[Course],
) -> dict[str, ContentVersion]:
    """Resolve each active course's current content version in one pass.

    Mirrors ``current_content_version_for_user(course_id=...)`` semantics for a
    batch of courses that are already materialized as ``Course`` rows: published
    versions are released to everyone, approved versions additionally require an
    exact ``content_previewer`` binding for the user.
    """
    version_ids = {
        course.current_content_version_id
        for course in courses
        if course.current_content_version_id is not None
    }
    if not version_ids:
        return {}
    versions = {
        version.id: version
        for version in db.scalars(
            select(ContentVersion).where(
                ContentVersion.id.in_(tuple(version_ids))
            )
        )
        if _is_release_ready(version)
    }
    approved_version_ids = {
        version_id
        for version_id, version in versions.items()
        if version.status == "approved"
    }
    bound_version_ids: set[str] = set()
    if approved_version_ids:
        bound_rows = db.scalars(
            select(UserRole.scope_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                Role.code == "content_previewer",
                UserRole.scope_type == "content_version",
                UserRole.scope_id.in_(tuple(approved_version_ids)),
            )
        )
        bound_version_ids = {
            scope_id for scope_id in bound_rows if scope_id is not None
        }
    result: dict[str, ContentVersion] = {}
    for course in courses:
        if course.current_content_version_id is None:
            continue
        version = versions.get(course.current_content_version_id)
        if version is None:
            continue
        if (
            version.status == "published"
            or (
                version.status == "approved"
                and version.id in bound_version_ids
            )
        ):
            result[course.id] = version
    return result


def require_content_version_for_user(
    db: Session,
    user_id: str,
    content_version_id: str,
) -> ContentVersion:
    version = db.get(ContentVersion, content_version_id)
    if version is None:
        raise ContentVersionAccessError("content_version_not_found")
    if not _is_release_ready(version):
        raise ContentVersionAccessError("content_version_not_published")
    if version.status == "published":
        return version
    if version.status == "approved" and _has_exact_preview_binding(
        db,
        user_id,
        version.id,
    ):
        return version
    raise ContentVersionAccessError("content_version_not_published")


def require_current_content_version_for_user(
    db: Session,
    user_id: str,
    course_id: str,
    content_version_id: str,
) -> ContentVersion:
    requested = require_content_version_for_user(
        db,
        user_id,
        content_version_id,
    )
    current = current_content_version_for_user(
        db,
        user_id,
        course_id=course_id,
    )
    if current is None:
        raise ContentVersionAccessError("content_version_not_published")
    if current.id != requested.id:
        raise ContentVersionAccessError("content_version_not_current")
    return current


def content_access_mode(version: ContentVersion) -> str:
    return "published" if version.status == "published" else "preview"
