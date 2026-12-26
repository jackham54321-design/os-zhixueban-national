from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    Enrollment,
    KnowledgePoint,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.inheritance import (
    VersionInheritanceError,
    register_knowledge_point_version_mapping,
)
from os_agent_system.modules.learning.inheritance_orchestration import (
    run_mastery_inheritance_for_current_course,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecord,
    MasteryInheritanceRun,
    MasteryState,
)


def _setup_current_course(database: Database) -> dict[str, str]:
    with database.session_factory.begin() as session:
        admin = User(external_subject="admin:inheritance", status="active")
        student = User(external_subject="student:inheritance", status="active")
        outsider = User(external_subject="student:outsider", status="active")
        role = Role(code="admin", name="管理员")
        course = Course(code="OS-INHERIT", title="掌握度继承测试")
        source = ContentVersion(
            label="v1.0",
            workbook_sha256="1" * 64,
            assets_sha256="2" * 64,
            source_workbook="/fixture/v1.0.xlsx",
            source_assets="/fixture/v1.0-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        target = ContentVersion(
            label="v1.1",
            workbook_sha256="3" * 64,
            assets_sha256="4" * 64,
            source_workbook="/fixture/v1.1.xlsx",
            source_assets="/fixture/v1.1-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([admin, student, outsider, role, course, source, target])
        session.flush()
        session.add(
            UserRole(
                user_id=admin.id,
                role_id=role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        session.add(Enrollment(user_id=student.id, course_id=course.id, status="active"))
        session.add_all(
            [
                KnowledgePoint(
                    content_version_id=source.id,
                    source_id="KP-01",
                    chapter="进程管理",
                    node_type="knowledge_point",
                    name="旧知识点",
                    review_status="approved",
                ),
                KnowledgePoint(
                    content_version_id=target.id,
                    source_id="KP-01",
                    chapter="进程管理",
                    node_type="knowledge_point",
                    name="新知识点",
                    review_status="approved",
                ),
            ]
        )
        session.add_all(
            [
                MasteryState(
                    user_id=student.id,
                    course_id=course.id,
                    content_version_id=source.id,
                    knowledge_point_source_id="KP-01",
                    mastery=0.82,
                    evidence_count=3,
                ),
                MasteryState(
                    user_id=outsider.id,
                    course_id=course.id,
                    content_version_id=source.id,
                    knowledge_point_source_id="KP-01",
                    mastery=0.95,
                    evidence_count=5,
                ),
            ]
        )
        course.current_content_version_id = target.id
        session.flush()
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=source.id,
            target_content_version_id=target.id,
            source_knowledge_point_source_id="KP-01",
            target_knowledge_point_source_id="KP-01",
            decision="unchanged",
            rule_version="mapping-v1",
        )
        return {
            "admin_id": admin.id,
            "student_id": student.id,
            "outsider_id": outsider.id,
            "course_id": course.id,
            "source_id": source.id,
            "target_id": target.id,
        }


def test_system_admin_can_explicitly_run_a_replay_safe_current_course_batch(
    database: Database,
) -> None:
    ids = _setup_current_course(database)

    with database.session_factory.begin() as session:
        first = run_mastery_inheritance_for_current_course(
            session,
            actor_id=ids["admin_id"],
            course_id=ids["course_id"],
            source_content_version_id=ids["source_id"],
            target_content_version_id=ids["target_id"],
            rule_version="mastery-inheritance-v1",
        )
    with database.session_factory.begin() as session:
        replay = run_mastery_inheritance_for_current_course(
            session,
            actor_id=ids["admin_id"],
            course_id=ids["course_id"],
            source_content_version_id=ids["source_id"],
            target_content_version_id=ids["target_id"],
            rule_version="mastery-inheritance-v1",
        )

    assert first.replayed is False
    assert first.eligible_learner_count == 1
    assert first.inherited_count == 1
    assert first.review_required_count == 0
    assert replay.replayed is True
    assert replay.run_id == first.run_id
    with database.session_factory() as session:
        target = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == ids["student_id"],
                MasteryState.content_version_id == ids["target_id"],
            )
        )
        outsider_target = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == ids["outsider_id"],
                MasteryState.content_version_id == ids["target_id"],
            )
        )
        assert target is not None
        assert target.mastery == 0.82
        assert target.evidence_count == 3
        assert outsider_target is None
        assert session.scalar(select(func.count()).select_from(MasteryInheritanceRun)) == 1
        assert (
            session.scalar(select(func.count()).select_from(MasteryInheritanceRecord))
            == 1
        )
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "learning.mastery_inheritance.run"
            )
        )
        assert audit is not None
        assert audit.actor_user_id == ids["admin_id"]
        assert audit.resource_id == first.run_id
        assert audit.details == {
            "course_id": ids["course_id"],
            "source_content_version_id": ids["source_id"],
            "target_content_version_id": ids["target_id"],
            "rule_version": "mastery-inheritance-v1",
            "eligible_learner_count": 1,
            "inherited_count": 1,
            "review_required_count": 0,
            "preserved_count": 0,
        }
        assert ids["student_id"] not in json.dumps(audit.details)


def test_student_or_noncurrent_target_cannot_trigger_inheritance(
    database: Database,
) -> None:
    ids = _setup_current_course(database)

    with (
        database.session_factory.begin() as session,
        pytest.raises(VersionInheritanceError, match="system-scoped admin"),
    ):
        run_mastery_inheritance_for_current_course(
            session,
            actor_id=ids["student_id"],
            course_id=ids["course_id"],
            source_content_version_id=ids["source_id"],
            target_content_version_id=ids["target_id"],
            rule_version="mastery-inheritance-v1",
        )
    with database.session_factory.begin() as session:
        course = session.get(Course, ids["course_id"])
        assert course is not None
        course.current_content_version_id = ids["source_id"]
    with (
        database.session_factory.begin() as session,
        pytest.raises(VersionInheritanceError, match="course current version"),
    ):
        run_mastery_inheritance_for_current_course(
            session,
            actor_id=ids["admin_id"],
            course_id=ids["course_id"],
            source_content_version_id=ids["source_id"],
            target_content_version_id=ids["target_id"],
            rule_version="mastery-inheritance-v1",
        )
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(MasteryInheritanceRun)) == 0
        assert (
            session.scalar(select(func.count()).select_from(MasteryInheritanceRecord))
            == 0
        )
        assert (
            session.scalar(
                select(func.count()).where(
                    AuditEvent.action == "learning.mastery_inheritance.run"
                )
            )
            == 0
        )
