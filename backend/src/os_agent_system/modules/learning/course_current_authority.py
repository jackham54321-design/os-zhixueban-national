from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.security import Principal
from os_agent_system.modules.content.access import acquire_learning_path_authority_lock
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.review_qa import configure_review_qa_delta_guard
from os_agent_system.modules.learning.models import LearningSession
from os_agent_system.modules.learning.school_final_sources import school_final_pool_quarantined

CourseCurrentPathType = Literal["beginner", "final_review"]
CourseCurrentAccessMode = Literal["public", "teacher_review_online", "review_qa"]


@dataclass(frozen=True)
class CourseCurrentAuthority:
    binding_id: str
    content_version_id: str
    access_mode: CourseCurrentAccessMode
    writable: bool


class CourseCurrentGenerationChanged(RuntimeError):
    code = "content_generation_changed"


class CourseCurrentWriteDenied(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _is_public_version(version: ContentVersion) -> bool:
    return (
        version.status == "published"
        and version.validation_status == "ready"
    )


def _is_draft_version(version: ContentVersion) -> bool:
    return (
        version.status in {"staging", "approved"}
        and version.validation_status == "ready"
        and (not version.teacher_approved or version.status == "approved")
    )


def course_current_is_under_review(
    db: Session,
    *,
    course_id: str,
) -> bool:
    """Return whether a valid current-course draft exists for this course."""

    draft_binding = db.scalar(
        select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "draft",
        ).limit(1)
    )
    if draft_binding is None:
        return False
    version = db.get(ContentVersion, draft_binding.content_version_id)
    return version is not None and _is_draft_version(version)


def _has_exact_draft_preview_role(
    db: Session,
    *,
    user_id: str,
    content_version_id: str,
) -> bool:
    return db.scalar(
        select(UserRole.id)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == user_id,
            User.status == "active",
            Role.code.in_(("product_owner", "teacher", "content_previewer")),
            UserRole.scope_type == "content_version",
            UserRole.scope_id == content_version_id,
        )
        .limit(1)
    ) is not None


def _has_exact_active_qa_authorization(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    binding_id: str,
    content_version_id: str,
) -> bool:
    now = datetime.now(UTC)
    authorizations = db.scalars(
        select(ContentReviewQaAuthorization).where(
            ContentReviewQaAuthorization.user_id == user_id,
            ContentReviewQaAuthorization.course_id == course_id,
            ContentReviewQaAuthorization.course_path_binding_id == binding_id,
            ContentReviewQaAuthorization.content_version_id == content_version_id,
            ContentReviewQaAuthorization.status == "active",
        )
    )
    for authorization in authorizations:
        expires_at = authorization.expires_at
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at > now:
            return True
    return False


def resolve_course_current_authority(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    path_type: CourseCurrentPathType,
) -> CourseCurrentAuthority | None:
    """Resolve one current-generation authority shared by non-408 paths."""

    course = db.get(Course, course_id)
    if course is None:
        return None

    active_binding = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "active",
            CoursePathContentBinding.content_version_id
            == course.current_content_version_id,
        )
        .limit(1)
    )
    if active_binding is not None:
        version = db.get(ContentVersion, active_binding.content_version_id)
        if version is not None and _is_public_version(version):
            if path_type == "final_review" and school_final_pool_quarantined(db, version.id):
                return None
            return CourseCurrentAuthority(
                binding_id=active_binding.id,
                content_version_id=version.id,
                access_mode="public",
                writable=True,
            )

    draft_binding = db.scalar(
        select(CoursePathContentBinding)
        .where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "course_current",
            CoursePathContentBinding.status == "draft",
        )
        .limit(1)
    )
    if draft_binding is None:
        return None
    version = db.get(ContentVersion, draft_binding.content_version_id)
    if version is None or not _is_draft_version(version):
        return None
    if path_type == "final_review" and school_final_pool_quarantined(db, version.id):
        return None
    if _has_exact_draft_preview_role(
        db,
        user_id=user_id,
        content_version_id=version.id,
    ):
        return CourseCurrentAuthority(
            binding_id=draft_binding.id,
            content_version_id=version.id,
            access_mode="teacher_review_online",
            writable=False,
        )
    if _has_exact_active_qa_authorization(
        db,
        user_id=user_id,
        course_id=course_id,
        binding_id=draft_binding.id,
        content_version_id=version.id,
    ):
        return CourseCurrentAuthority(
            binding_id=draft_binding.id,
            content_version_id=version.id,
            access_mode="review_qa",
            writable=True,
        )
    return None


def require_session_generation_authority(
    db: Session,
    *,
    learning_session: LearningSession,
    principal: Principal,
    path_type: CourseCurrentPathType,
) -> CourseCurrentAuthority:
    """Require the exact current binding before a non-408 learning write."""

    acquire_learning_path_authority_lock(
        db,
        course_id=learning_session.course_id,
        path_type=path_type,
        shared=True,
    )
    authority = resolve_course_current_authority(
        db,
        user_id=principal.user_id,
        course_id=learning_session.course_id,
        path_type=path_type,
    )
    if (
        authority is None
        or not authority.writable
        or learning_session.user_id != principal.user_id
        or learning_session.course_path_binding_id != authority.binding_id
        or learning_session.content_version_id != authority.content_version_id
    ):
        raise CourseCurrentGenerationChanged()
    return authority


def require_course_current_write_authority(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    path_type: CourseCurrentPathType,
    binding_id: str | None = None,
) -> CourseCurrentAuthority:
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type=path_type,
    )
    authority = resolve_course_current_authority(
        db,
        user_id=user_id,
        course_id=course_id,
        path_type=path_type,
    )
    if authority is None:
        raise CourseCurrentWriteDenied("content_generation_changed")
    if not authority.writable:
        raise CourseCurrentWriteDenied("teacher_review_read_only")
    if (
        authority.content_version_id != content_version_id
        or (binding_id is not None and authority.binding_id != binding_id)
    ):
        raise CourseCurrentWriteDenied("content_generation_changed")
    if authority.access_mode == "review_qa":
        configure_review_qa_delta_guard(
            db,
            user_id=user_id,
            course_id=course_id,
            course_path_binding_id=authority.binding_id,
            content_version_id=authority.content_version_id,
            event_type=None,
        )
    return authority
