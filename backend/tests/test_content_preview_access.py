from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.database import Database
from os_agent_system.modules.content.access import (
    ContentVersionAccessError,
    current_content_version_for_user,
    require_content_version_for_user,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    Role,
    User,
    UserRole,
)


def _approved_version(session: Session, *, suffix: str) -> ContentVersion:
    version = ContentVersion(
        label=f"preview-{suffix}",
        workbook_sha256=suffix * 64,
        assets_sha256=suffix.upper() * 64,
        source_workbook=f"/fixture/{suffix}.xlsx",
        source_assets=f"/fixture/{suffix}-assets",
        status="approved",
        validation_status="ready",
        teacher_approved=True,
    )
    session.add(version)
    session.flush()
    return version


def test_ordinary_student_cannot_select_approved_unpublished_content(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="pilot:ordinary")
        session.add(user)
        session.flush()
        version = _approved_version(session, suffix="a")
        user_id = user.id
        version_id = version.id

    with database.session_factory() as session:
        assert current_content_version_for_user(session, user_id) is None
        try:
            require_content_version_for_user(session, user_id, version_id)
        except ContentVersionAccessError as error:
            assert error.code == "content_version_not_published"
        else:
            raise AssertionError("ordinary student accessed unpublished content")


def test_exact_preview_binding_selects_only_its_approved_version(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="preview:owner")
        role = Role(code="content_previewer", name="内容预览者")
        session.add_all([user, role])
        session.flush()
        allowed = _approved_version(session, suffix="b")
        denied = _approved_version(session, suffix="c")
        session.add(
            UserRole(
                user_id=user.id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=allowed.id,
            )
        )
        user_id = user.id
        allowed_id = allowed.id
        denied_id = denied.id

    with database.session_factory() as session:
        selected = current_content_version_for_user(session, user_id)
        assert selected is not None
        assert selected.id == allowed_id
        assert require_content_version_for_user(
            session,
            user_id,
            allowed_id,
        ).id == allowed_id
        try:
            require_content_version_for_user(session, user_id, denied_id)
        except ContentVersionAccessError as error:
            assert error.code == "content_version_not_published"
        else:
            raise AssertionError("preview binding drifted to another version")

    with database.session_factory() as session:
        bindings = list(
            session.scalars(
                select(UserRole)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    UserRole.user_id == user_id,
                    Role.code == "content_previewer",
                )
            )
        )
        assert [binding.scope_id for binding in bindings] == [allowed_id]
