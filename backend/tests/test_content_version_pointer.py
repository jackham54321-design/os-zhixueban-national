from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from os_agent_system.core.database import Database
from os_agent_system.modules.content.access import (
    content_version_for_learning_path,
    current_content_version_for_user,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)


def _published_version(session: Session, *, suffix: str) -> ContentVersion:
    version = ContentVersion(
        label=f"course-version-{suffix}",
        workbook_sha256=suffix * 64,
        assets_sha256=suffix.upper() * 64,
        source_workbook=f"/fixture/{suffix}.xlsx",
        source_assets=f"/fixture/{suffix}-assets",
        status="published",
        validation_status="ready",
        teacher_approved=True,
    )
    session.add(version)
    session.flush()
    return version


def test_current_content_version_uses_the_course_pointer(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="pointer:student")
        course = Course(code="OS-POINTER", title="版本指针课程")
        session.add_all([user, course])
        session.flush()
        version = _published_version(session, suffix="a")
        course.current_content_version_id = version.id
        user_id = user.id
        course_id = course.id
        version_id = version.id

    with database.session_factory() as session:
        selected = current_content_version_for_user(
            session,
            user_id,
            course_id=course_id,
        )

    assert selected is not None
    assert selected.id == version_id


def test_course_pointer_ignores_preview_binding_for_another_version(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="pointer:preview-bound")
        course = Course(code="OS-PREVIEW-POINTER", title="预览版本指针课程")
        preview_role = Role(code="content_previewer", name="内容预览者")
        session.add_all([user, course, preview_role])
        session.flush()
        published = _published_version(session, suffix="d")
        preview_only = _published_version(session, suffix="e")
        preview_only.status = "approved"
        course.current_content_version_id = published.id
        session.add(
            UserRole(
                user_id=user.id,
                role_id=preview_role.id,
                scope_type="content_version",
                scope_id=preview_only.id,
            )
        )
        user_id = user.id
        course_id = course.id
        published_id = published.id

    with database.session_factory() as session:
        selected = current_content_version_for_user(
            session,
            user_id,
            course_id=course_id,
        )

    assert selected is not None
    assert selected.id == published_id


def test_course_keeps_old_published_version_after_pointer_moves(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        course = Course(code="OS-HISTORY", title="历史版本课程")
        session.add(course)
        session.flush()
        old_version = _published_version(session, suffix="b")
        new_version = _published_version(session, suffix="c")
        course.current_content_version_id = new_version.id

        assert old_version.status == "published"
        assert course.current_content_version_id == new_version.id


@pytest.mark.parametrize("path_type", ["beginner", "final_review"])
def test_non_408_paths_keep_using_the_course_pointer(
    database: Database,
    path_type: str,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject=f"path-pointer:{path_type}")
        course = Course(code=f"OS-PATH-{path_type}", title="普通课程路径")
        session.add_all([user, course])
        session.flush()
        base = _published_version(session, suffix="f")
        wangdao = _published_version(session, suffix="g")
        course.current_content_version_id = base.id
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="exam_408",
                content_version_id=wangdao.id,
                status="active",
            )
        )
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=base.id,
                status="active",
            )
        )
        user_id = user.id
        course_id = course.id
        base_id = base.id

    with database.session_factory() as session:
        selected = content_version_for_learning_path(
            session,
            user_id,
            course_id=course_id,
            path_type=path_type,
        )

    assert selected is not None
    assert selected.id == base_id


def test_exam_408_uses_only_the_active_path_binding(database: Database) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="path-binding:exam-408")
        course = Course(code="OS-PATH-408", title="408 路径课程")
        session.add_all([user, course])
        session.flush()
        legacy = _published_version(session, suffix="h")
        wangdao = _published_version(session, suffix="i")
        wangdao.validation_report = {
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "process_threads_pilot",
                "rights_status": "owned",
            }
        }
        course.current_content_version_id = legacy.id
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="exam_408",
                content_version_id=wangdao.id,
                status="active",
            )
        )
        user_id = user.id
        course_id = course.id
        wangdao_id = wangdao.id

    with database.session_factory() as session:
        selected = content_version_for_learning_path(
            session,
            user_id,
            course_id=course_id,
            path_type="exam_408",
        )

    assert selected is not None
    assert selected.id == wangdao_id


@pytest.mark.parametrize("binding_status", [None, "draft", "retired"])
def test_exam_408_never_falls_back_to_the_course_pointer(
    database: Database,
    binding_status: str | None,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject=f"path-no-fallback:{binding_status}")
        course = Course(code=f"OS-NO-FALLBACK-{binding_status}", title="408 失败关闭")
        session.add_all([user, course])
        session.flush()
        legacy = _published_version(session, suffix="j")
        course.current_content_version_id = legacy.id
        if binding_status is not None:
            wangdao = _published_version(session, suffix="k")
            session.add(
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="exam_408",
                    content_version_id=wangdao.id,
                    status=binding_status,
                )
            )
        user_id = user.id
        course_id = course.id

    with database.session_factory() as session:
        selected = content_version_for_learning_path(
            session,
            user_id,
            course_id=course_id,
            path_type="exam_408",
        )

    assert selected is None


def test_exam_408_draft_binding_requires_exact_preview_role(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        allowed_user = User(external_subject="path-preview:allowed")
        denied_user = User(external_subject="path-preview:denied")
        role = Role(code="content_previewer", name="内容预览者")
        course = Course(code="OS-PATH-PREVIEW", title="408 预览路径")
        session.add_all([allowed_user, denied_user, role, course])
        session.flush()
        preview = _published_version(session, suffix="l")
        preview.status = "staging"
        preview.teacher_approved = False
        preview.validation_report = {
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "process_threads_pilot",
                "rights_status": "owned",
            }
        }
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=course.id,
                    path_type="exam_408",
                    content_version_id=preview.id,
                    status="draft",
                ),
                UserRole(
                    user_id=allowed_user.id,
                    role_id=role.id,
                    scope_type="content_version",
                    scope_id=preview.id,
                ),
            ]
        )
        allowed_user_id = allowed_user.id
        denied_user_id = denied_user.id
        course_id = course.id
        preview_id = preview.id

    with database.session_factory() as session:
        allowed = content_version_for_learning_path(
            session,
            allowed_user_id,
            course_id=course_id,
            path_type="exam_408",
        )
        denied = content_version_for_learning_path(
            session,
            denied_user_id,
            course_id=course_id,
            path_type="exam_408",
        )

    assert allowed is not None
    assert allowed.id == preview_id
    assert denied is None


@pytest.mark.parametrize(
    ("validation_status", "teacher_approved"),
    [("pending", True), ("ready", False)],
)
def test_exam_408_binding_rejects_a_version_that_is_not_release_ready(
    database: Database,
    validation_status: str,
    teacher_approved: bool,
) -> None:
    with database.session_factory.begin() as session:
        user = User(
            external_subject=(
                f"path-not-ready:{validation_status}:{teacher_approved}"
            )
        )
        course = Course(
            code=f"OS-PATH-NOT-READY-{validation_status}-{teacher_approved}",
            title="408 未就绪路径",
        )
        session.add_all([user, course])
        session.flush()
        version = _published_version(session, suffix="n")
        version.validation_status = validation_status
        version.teacher_approved = teacher_approved
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="exam_408",
                content_version_id=version.id,
                status="active",
            )
        )
        user_id = user.id
        course_id = course.id

    with database.session_factory() as session:
        selected = content_version_for_learning_path(
            session,
            user_id,
            course_id=course_id,
            path_type="exam_408",
        )

    assert selected is None
