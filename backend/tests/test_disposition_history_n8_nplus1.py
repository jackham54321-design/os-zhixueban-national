from __future__ import annotations

from typing import Any

from sqlalchemy import event, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import ContentVersion, Course
from os_agent_system.modules.learning.inheritance_reviews import (
    load_mastery_inheritance_disposition_history,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
)


class _SqlCounter:
    def __init__(self, engine: Any) -> None:
        self.statements: list[str] = []
        event.listen(engine, "before_cursor_execute", self._on_execute)

    def _on_execute(
        self, conn: Any, cursor: Any, statement: str, *args: Any, **kwargs: Any
    ) -> None:
        self.statements.append(statement)

    def reset(self) -> None:
        self.statements = []

    def count(self, table: str) -> int:
        needle = f"from {table}"
        return sum(1 for statement in self.statements if needle in statement.lower())


def _seed_review_with_disposition(
    database: Database,
    *,
    course: Course,
    content_version_id: str,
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
        review = MasteryInheritanceReview(
            review_key=f"history-review-{source_label}-001",
            course_id=course.id,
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
                client_event_id=f"history-event-{source_label}-001",
                action="content_revision",
                note=None,
                decided_by_user_id=None,
            )
        )


def test_disposition_history_query_volume_is_review_count_independent(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """N8: disposition-history read keeps query volume flat for N reviews."""
    with database.session_factory.begin() as session:
        course = session.scalar(select(Course).where(Course.code == "OS-TEST"))
        assert course is not None

    _seed_review_with_disposition(
        database,
        course=course,
        content_version_id=seeded_ids["content_version_id"],
        source_label="hist-c1",
    )
    _seed_review_with_disposition(
        database,
        course=course,
        content_version_id=seeded_ids["content_version_id"],
        source_label="hist-c2",
    )

    counter = _SqlCounter(database.engine)
    with database.session_factory.begin() as session:
        history = load_mastery_inheritance_disposition_history(
            session,
            course_id=course.id,
        )

    assert len(history) == 2
    assert {entry.review_key for entry in history} == {
        "history-review-hist-c1-001",
        "history-review-hist-c2-001",
    }
    # The dispositions table must be scanned once (IN batch), not once per review.
    assert counter.count("mastery_inheritance_review_dispositions") == 1, (
        f"expected 1 batched dispositions query, got "
        f"{counter.count('mastery_inheritance_review_dispositions')} for 2 reviews"
    )