from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from test_learning_record_api import _fixture_user_id
from test_learning_workflow_api import _add_course_reusing_current_content_version

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import CoursePathContentBinding, KnowledgePoint
from os_agent_system.modules.learning.models import ReviewSchedule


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


def _seed_due_rows_for_courses(
    database: Database,
    *,
    user_id: str,
    content_version_id: str,
    course_ids: list[str],
) -> None:
    due_at = datetime(2026, 8, 16, 8, tzinfo=UTC)
    with database.session_factory.begin() as session:
        binding_ids = dict(
            session.execute(
                select(
                    CoursePathContentBinding.course_id,
                    CoursePathContentBinding.id,
                ).where(
                    CoursePathContentBinding.course_id.in_(course_ids),
                    CoursePathContentBinding.path_type == "course_current",
                    CoursePathContentBinding.status == "active",
                )
            ).tuples().all()
        )
        assert set(binding_ids) == set(course_ids)
        for course_id in course_ids:
            session.add(
                ReviewSchedule(
                    user_id=user_id,
                    course_id=course_id,
                    content_version_id=content_version_id,
                    course_path_binding_id=binding_ids[course_id],
                    knowledge_point_source_id="KP-01-001",
                    due_at=due_at,
                    interval_days=1,
                    status="scheduled",
                    algorithm_version="review-ladder-v1",
                )
            )


def test_review_schedules_across_courses_query_schedule_table_once(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """N5: cross-course review-schedules read is course-count independent."""
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert point is not None
        point.name = "进程状态"

    other_course_id = _add_course_reusing_current_content_version(database, seeded_ids)
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    _seed_due_rows_for_courses(
        database,
        user_id=user_id,
        content_version_id=seeded_ids["content_version_id"],
        course_ids=[seeded_ids["course_id"], other_course_id],
    )

    counter = _SqlCounter(database.engine)
    response = client.get("/api/v1/learning/review-schedules")

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert sorted({item["course_id"] for item in body["items"]}) == sorted(
        [seeded_ids["course_id"], other_course_id]
    )
    # Course count (2) must not multiply the schedule-table query volume.
    assert counter.count("review_schedules") == 1, (
        f"expected 1 batched review_schedules query, got "
        f"{counter.count('review_schedules')} for 2 courses"
    )
