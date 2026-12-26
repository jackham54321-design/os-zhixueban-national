from __future__ import annotations

from typing import Any

from sqlalchemy import event, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import User
from os_agent_system.modules.learning.grading_reviews import (
    apply_authoritative_question_score,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    ReviewSchedule,
    StageAttempt,
)


def _single_attempt(
    *,
    session_id: str,
    user_id: str,
    course_id: str,
    content_version_id: str,
    stage_attempt_id: str,
) -> QuestionAttempt:
    return QuestionAttempt(
        session_id=session_id,
        user_id=user_id,
        course_id=course_id,
        content_version_id=content_version_id,
        stage_attempt_id=stage_attempt_id,
        stage_source_id="STG-01-1",
        question_source_id="Q-0001",
        knowledge_point_source_ids=[
            "KP-01-001",
            "KP-01-002",
            "KP-99-001",
        ],
        response="A",
        confidence=0.9,
        correct=True,
        score=1.0,
        scoring_method="server_normalized_exact",
        scoring_version="normalized-exact-v1",
        scoring_evidence={"authority": "server_content"},
        review_status="not_required",
        client_event_id="cli-event-written",
        result_snapshot={},
    )


def test_write_path_mastery_and_review_are_batched(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """写路径 N+1 守门: public authoritative scorer 及其内部 review
    schedule 更新必须以一次批量 IN 查询取全部 MasteryState /
    ReviewSchedule, 而不是按 knowledge_point 逐条 SELECT。
    """
    course_id = seeded_ids["course_id"]
    content_version_id = seeded_ids["content_version_id"]

    with database.session_factory.begin() as db:
        user = db.scalar(select(User))
        assert user is not None

        session = LearningSession(
            user_id=user.id,
            course_id=course_id,
            content_version_id=content_version_id,
            status="active",
        )
        db.add(session)
        db.flush()

        stage_attempt = StageAttempt(
            session_id=session.id,
            user_id=user.id,
            course_id=course_id,
            content_version_id=content_version_id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            question_source_ids=["Q-0001"],
            attempt_number=1,
            random_seed=1,
        )
        db.add(stage_attempt)
        db.flush()

        attempt = _single_attempt(
            session_id=session.id,
            user_id=user.id,
            course_id=course_id,
            content_version_id=content_version_id,
            stage_attempt_id=stage_attempt.id,
        )
        db.add(attempt)
        db.flush()

        counts: dict[str, int] = {"mastery": 0, "review": 0}

        def _counter(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if not statement.lstrip().upper().startswith("SELECT"):
                return
            if "FROM mastery_states" in statement:
                counts["mastery"] += 1
            if "FROM review_schedules" in statement:
                counts["review"] += 1

        event.listen(database.engine, "before_cursor_execute", _counter)
        try:
            apply_authoritative_question_score(
                db,
                learning_session=session,
                attempt=attempt,
                performance=1.0,
                wrong_answer_reason="",
            )
        finally:
            event.remove(database.engine, "before_cursor_execute", _counter)

        # 3 个 knowledge_point -> 修复前逐条查询各 3 次; 批量化后各 1 次。
        assert counts["mastery"] == 1, f"MasteryState 查询应批量(1 次), 实际 {counts['mastery']} 次"
        assert counts["review"] == 1, f"ReviewSchedule 查询应批量(1 次), 实际 {counts['review']} 次"

        # 功能正确性: 3 个 MasteryState 行已创建/更新, 3 个 ReviewSchedule 行已落。
        db.flush()
        mastery_rows = list(
            db.scalars(
                select(MasteryState).where(MasteryState.user_id == user.id)
            )
        )
        assert {row.knowledge_point_source_id for row in mastery_rows} == {
            "KP-01-001",
            "KP-01-002",
            "KP-99-001",
        }
        assert all(row.evidence_count == 1 for row in mastery_rows)
        assert all(row.mastery > 0.0 for row in mastery_rows)

        review_rows = list(
            db.scalars(
                select(ReviewSchedule).where(ReviewSchedule.user_id == user.id)
            )
        )
        assert {row.knowledge_point_source_id for row in review_rows} == {
            "KP-01-001",
            "KP-01-002",
            "KP-99-001",
        }
        assert all(row.status == "scheduled" for row in review_rows)
