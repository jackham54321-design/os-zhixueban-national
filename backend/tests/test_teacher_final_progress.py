from __future__ import annotations

from datetime import timedelta

from os_agent_system.core.types import utc_now
from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank
from os_agent_system.modules.learning.school_final_progress import EVENT_TYPE, TOPIC_EVENT_TYPE
from os_agent_system.modules.learning.teacher_final_progress import summarize_final_progress


def event(kind: str, course: str, payload: dict, offset: int = 0) -> LearningEvent:
    return LearningEvent(
        id=f"event-{offset}", user_id="synthetic-student", event_type=kind,
        occurred_at=utc_now() + timedelta(seconds=offset),
        payload={"course_id": course, "bank_sha256": BANK_SHA256, **payload},
    )


def test_explicit_completion_and_checked_questions_have_distinct_meanings() -> None:
    bank = load_school_final_bank()
    first, second = bank.questions[:2]
    topic = bank.topics[0].id
    base = {"question_ids": [first.id], "responses": {first.id: {"answer": "A", "checked": True}}}
    new_paper = {
        "question_ids": [second.id],
        "responses": {second.id: {"answer": "B", "checked": False}},
    }
    events = [
        event(EVENT_TYPE, bank.course_id, {"snapshot": base}, 1),
        event(EVENT_TYPE, bank.course_id, {"snapshot": base}, 2),
        event(EVENT_TYPE, bank.course_id, {"snapshot": new_paper}, 3),
        event(
            TOPIC_EVENT_TYPE, bank.course_id,
            {"topic_id": topic, "revision": 1, "completed": True}, 4,
        ),
        event(
            TOPIC_EVENT_TYPE, bank.course_id,
            {"topic_id": topic, "revision": 2, "completed": False}, 5,
        ),
    ]
    result = summarize_final_progress(events, course_id=bank.course_id, bank=bank)
    assert result.topic_total == 38 and result.completed_topic_ids == ()
    assert result.answered_questions == 2 and result.checked_questions == 1
    assert result.has_saved_practice and not result.has_unreadable_records
    assert "A" not in repr(result) and "B" not in repr(result)


def test_missing_historical_and_invalid_data_do_not_become_false_completion() -> None:
    bank = load_school_final_bank()
    empty = summarize_final_progress([], course_id=bank.course_id, bank=bank)
    assert empty.completed_topic_ids == () and empty.last_activity_at is None
    assert not empty.has_saved_practice and not empty.has_unreadable_records
    events = [
        event(EVENT_TYPE, bank.course_id, {"bank_sha256": "0" * 64, "snapshot": {}}, 1),
        event(
            EVENT_TYPE, bank.course_id,
            {"snapshot": {"question_ids": [], "responses": "bad"}}, 2,
        ),
        event(TOPIC_EVENT_TYPE, "different-course", {"topic_id": bank.topics[0].id,
              "revision": 1, "completed": True}, 3),
    ]
    result = summarize_final_progress(events, course_id=bank.course_id, bank=bank)
    assert result.has_older_bank_records and result.has_unreadable_records
    assert result.completed_topic_ids == () and result.checked_questions == 0
