from __future__ import annotations

from typing import Any

from sqlalchemy import event, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
    User,
)
from os_agent_system.modules.learning.inheritance import (
    register_knowledge_point_version_mapping,
)
from os_agent_system.modules.learning.inheritance_rechecks import (
    count_ready_student_rechecks_by_course,
)
from os_agent_system.modules.learning.inheritance_reviews import (
    count_pending_mastery_inheritance_reviews_by_course,
    count_ready_content_revision_handoffs_by_course,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecord,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    MasteryState,
)


def _seed_review_required_difference(
    database: Database,
    *,
    course: Course,
    content_version_id: str,
    user_id: str,
    source_label: str,
) -> None:
    with database.session_factory.begin() as session:
        digest_base = f"{source_label}://os-agent"
        source = ContentVersion(
            label=source_label,
            workbook_sha256=(digest_base + "/wb").encode().hex() * 4,
            assets_sha256=(digest_base + "/assets").encode().hex() * 4,
            source_workbook=f"/fixture/{source_label}.xlsx",
            source_assets=f"/fixture/{source_label}-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(source)
        session.flush()
        session.add(
            KnowledgePoint(
                content_version_id=source.id,
                source_id="KP-01-001",
                chapter="进程管理",
                node_type="knowledge_point",
                name="旧进程知识点",
                review_status="approved",
            )
        )
        session.add(
            MasteryState(
                user_id=user_id,
                course_id=course.id,
                content_version_id=source.id,
                knowledge_point_source_id="KP-01-001",
                mastery=0.75,
                evidence_count=2,
            )
        )
        session.flush()
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=source.id,
            target_content_version_id=content_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-01-001",
            decision="substantive_change",
            rule_version="mapping-v1",
        )
        session.add(
            MasteryInheritanceRecord(
                user_id=user_id,
                course_id=course.id,
                source_content_version_id=source.id,
                target_content_version_id=content_version_id,
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-01-001",
                status="review_required",
                reason_code="substantive_change",
                rule_version="mapping-v1",
            )
        )


class _SqlCounter:
    def __init__(self, engine: Any) -> None:
        self.count = 0
        event.listen(engine, "before_cursor_execute", self._on_execute)

    def _on_execute(self, *args: Any, **kwargs: Any) -> None:
        self.count += 1

    def reset(self) -> None:
        self.count = 0


def test_batch_pending_count_fixed_query_volume(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """Batch pending-inheritance count stays constant for N courses."""
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(User.id).where(User.display_name == "测试学生")
        )
        assert user_id is not None
        course1 = session.scalar(select(Course).where(Course.code == "OS-TEST"))
        assert course1 is not None
        course2 = Course(code="OS-TEST-2", title="第二课程")
        session.add(course2)
        session.flush()
        course2.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course2.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )

    # Seed a review-required difference for both courses (same user, same KP).
    _seed_review_required_difference(
        database,
        course=course1,
        content_version_id=seeded_ids["content_version_id"],
        user_id=user_id,
        source_label="test-v0-c1",
    )
    _seed_review_required_difference(
        database,
        course=course2,
        content_version_id=seeded_ids["content_version_id"],
        user_id=user_id,
        source_label="test-v0-c2",
    )

    counter = _SqlCounter(database.engine)
    with database.session_factory.begin() as session:
        counts = count_pending_mastery_inheritance_reviews_by_course(
            session,
            course_ids=[course1.id, course2.id],
        )

    assert counts == {course1.id: 1, course2.id: 1}
    # Records, generation identities, and acknowledged keys are each batched.
    assert counter.count <= 3, f"expected bounded batched queries, got {counter.count}"


def _seed_review_with_disposition(
    database: Database,
    *,
    course: Course,
    content_version_id: str,
    action: str,
    source_label: str,
) -> None:
    with database.session_factory.begin() as session:
        source = ContentVersion(
            label=source_label,
            workbook_sha256=(source_label + "/wb").encode().hex() * 4,
            assets_sha256=(source_label + "/assets").encode().hex() * 4,
            source_workbook=f"/fixture/{source_label}.xlsx",
            source_assets=f"/fixture/{source_label}-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(source)
        session.flush()
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == course.id,
                CoursePathContentBinding.content_version_id == content_version_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        review = MasteryInheritanceReview(
            review_key=f"review-{source_label}-001",
            course_id=course.id,
            course_path_binding_id=binding_id,
            source_content_version_id=source.id,
            target_content_version_id=content_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-01-001",
            reason_code="substantive_change",
            rule_version="mapping-v1",
            status="acknowledged",
        )
        session.add(review)
        session.flush()
        session.add(
            MasteryInheritanceReviewDisposition(
                review_id=review.id,
                course_id=course.id,
                course_path_binding_id=binding_id,
                client_event_id=f"event-{source_label}-001",
                action=action,
                note=None,
                decided_by_user_id=None,
            )
        )


def test_batch_handoff_ready_count_fixed_query_volume(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """Batch content-revision-handoff ready count stays constant for N courses."""
    with database.session_factory.begin() as session:
        course1 = session.scalar(select(Course).where(Course.code == "OS-TEST"))
        assert course1 is not None
        course2 = Course(code="OS-TEST-2", title="第二课程")
        session.add(course2)
        session.flush()
        course2.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course2.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )

    _seed_review_with_disposition(
        database,
        course=course1,
        content_version_id=seeded_ids["content_version_id"],
        action="content_revision",
        source_label="handoff-c1",
    )
    _seed_review_with_disposition(
        database,
        course=course2,
        content_version_id=seeded_ids["content_version_id"],
        action="content_revision",
        source_label="handoff-c2",
    )

    counter = _SqlCounter(database.engine)
    with database.session_factory.begin() as session:
        counts = count_ready_content_revision_handoffs_by_course(
            session,
            courses=[course1, course2],
        )

    assert counts == {course1.id: 1, course2.id: 1}
    assert counter.count <= 5, f"expected batched handoff query volume, got {counter.count}"


def test_batch_student_recheck_ready_count_fixed_query_volume(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """Batch student-recheck ready count stays constant for N courses."""
    with database.session_factory.begin() as session:
        course1 = session.scalar(select(Course).where(Course.code == "OS-TEST"))
        assert course1 is not None
        course2 = Course(code="OS-TEST-2", title="第二课程")
        session.add(course2)
        session.flush()
        course2.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course2.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )

    _seed_review_with_disposition(
        database,
        course=course1,
        content_version_id=seeded_ids["content_version_id"],
        action="student_recheck",
        source_label="recheck-c1",
    )
    _seed_review_with_disposition(
        database,
        course=course2,
        content_version_id=seeded_ids["content_version_id"],
        action="student_recheck",
        source_label="recheck-c2",
    )

    counter = _SqlCounter(database.engine)
    with database.session_factory.begin() as session:
        counts = count_ready_student_rechecks_by_course(
            session,
            courses=[course1, course2],
        )

    assert counts == {course1.id: 1, course2.id: 1}
    assert counter.count <= 6, f"expected batched recheck query volume, got {counter.count}"
