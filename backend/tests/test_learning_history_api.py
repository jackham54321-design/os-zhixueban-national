from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Question,
    User,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import LearningSession, QuestionAttempt, StageAttempt


def _history_row_counts(database: Database) -> dict[str, int]:
    with database.session_factory() as session:
        return {
            "sessions": session.scalar(select(func.count()).select_from(LearningSession))
            or 0,
            "attempts": session.scalar(select(func.count()).select_from(StageAttempt))
            or 0,
        }


def _seed_cross_version_attempt_history(
    database: Database,
    seeded_ids: dict[str, str],
) -> tuple[str, str, str]:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(AccessToken.user_id).where(AccessToken.label == "pytest")
        )
        assert student_id is not None
        old_version = ContentVersion(
            label="test-v0",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/test-v0.xlsx",
            source_assets="/fixture/test-v0-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        other_student = User(display_name="其他学生")
        session.add_all([old_version, other_student])
        session.flush()
        current_binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.content_version_id == seeded_ids["content_version_id"],
                CoursePathContentBinding.status == "active",
            )
        )
        assert current_binding_id is not None
        started_at = datetime(2026, 8, 16, 9, tzinfo=UTC)
        old_session = LearningSession(
            user_id=student_id,
            course_id=seeded_ids["course_id"],
            content_version_id=old_version.id,
            stage_source_id="STG-01-1",
        )
        current_session = LearningSession(
            user_id=student_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=current_binding_id,
            stage_source_id="STG-01-1",
        )
        other_session = LearningSession(
            user_id=other_student.id,
            course_id=seeded_ids["course_id"],
            content_version_id=old_version.id,
            stage_source_id="STG-01-1",
        )
        session.add_all([old_session, current_session, other_session])
        session.flush()
        old_attempt = StageAttempt(
            session_id=old_session.id,
            user_id=student_id,
            course_id=old_session.course_id,
            content_version_id=old_version.id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-0001"],
            score=0.4,
            core_score=0.4,
            passed=False,
            started_at=started_at,
            completed_at=started_at + timedelta(minutes=5),
        )
        current_attempt = StageAttempt(
            session_id=current_session.id,
            user_id=student_id,
            course_id=current_session.course_id,
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=current_binding_id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=2,
            question_source_ids=["Q-0001"],
            score=1.0,
            core_score=1.0,
            passed=True,
            started_at=started_at + timedelta(days=1),
            completed_at=started_at + timedelta(days=1, minutes=5),
        )
        other_attempt = StageAttempt(
            session_id=other_session.id,
            user_id=other_student.id,
            course_id=other_session.course_id,
            content_version_id=old_version.id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=3,
            question_source_ids=["Q-0001"],
            score=0.0,
            core_score=0.0,
            passed=False,
            started_at=started_at + timedelta(days=2),
            completed_at=started_at + timedelta(days=2, minutes=5),
        )
        session.add_all([old_attempt, current_attempt, other_attempt])
        session.flush()
        return old_attempt.id, current_attempt.id, other_attempt.id


def test_history_remains_readable_when_review_mode_has_no_public_pointer(
    client: TestClient, database: Database, seeded_ids: dict[str, str]
) -> None:
    _seed_cross_version_attempt_history(database, seeded_ids)
    with database.session_factory.begin() as db:
        course = db.get(Course, seeded_ids["course_id"])
        assert course is not None
        course.current_content_version_id = None
    before = _history_row_counts(database)
    response = client.get("/api/v1/learning/history", params={"course_id": seeded_ids["course_id"]})
    assert response.status_code == 200
    assert len(response.json()["attempts"]) == 2
    assert response.json()["current_content_version_id"] == ""
    assert all(not row["content_version_is_current"] for row in response.json()["attempts"])
    assert _history_row_counts(database) == before


def test_student_history_keeps_own_old_version_attempt_after_pointer_switch_without_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    old_attempt_id, current_attempt_id, other_attempt_id = (
        _seed_cross_version_attempt_history(database, seeded_ids)
    )
    before = _history_row_counts(database)

    response = client.get(
        "/api/v1/learning/history",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["course_id"] == seeded_ids["course_id"]
    assert body["current_content_version_id"] == seeded_ids["content_version_id"]
    assert [item["detail_url"] for item in body["attempts"]] == [
        (
            "/learn/history/attempt?courseId="
            f"{seeded_ids['course_id']}&sessionId="
            f"{body['attempts'][0]['detail_url'].split('sessionId=')[1].split('&')[0]}"
            f"&attemptId={current_attempt_id}"
        ),
        (
            "/learn/history/attempt?courseId="
            f"{seeded_ids['course_id']}&sessionId="
            f"{body['attempts'][1]['detail_url'].split('sessionId=')[1].split('&')[0]}"
            f"&attemptId={old_attempt_id}"
        ),
    ]
    assert "session_id" not in body["attempts"][0]
    assert "stage_attempt_id" not in body["attempts"][0]
    assert body["attempts"][0] == {
        "detail_url": (
            "/learn/history/attempt?courseId="
            f"{seeded_ids['course_id']}&sessionId="
            f"{body['attempts'][0]['detail_url'].split('sessionId=')[1].split('&')[0]}"
            f"&attemptId={current_attempt_id}"
        ),
        "stage_source_id": "STG-01-1",
        "path_type": "beginner",
        "chapter": "STG-01-1",
        "status": "completed",
        "content_version_id": seeded_ids["content_version_id"],
        "content_version_label": "test-v1",
        "content_version_is_current": True,
        "attempt_number": 1,
        "question_count": 1,
        "score": 1.0,
        "passed": True,
        "weak_chapters": [],
        "completed_at": "2026-08-17T09:05:00Z",
    }
    assert body["attempts"][1]["content_version_label"] == "test-v0"
    assert body["attempts"][1]["content_version_is_current"] is False
    assert other_attempt_id not in str(body)
    assert _history_row_counts(database) == before


def test_history_detail_marks_a1_noncurrent_after_same_version_a2_binding(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _, current_attempt_id, _ = _seed_cross_version_attempt_history(database, seeded_ids)
    with database.session_factory.begin() as session:
        current_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert current_binding is not None
        current_binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )

    history = client.get(
        "/api/v1/learning/history", params={"course_id": seeded_ids["course_id"]}
    )

    assert history.status_code == 200
    item = next(
        item
        for item in history.json()["attempts"]
        if item["detail_url"].endswith(current_attempt_id)
    )
    assert item["content_version_is_current"] is False
    session_id = item["detail_url"].split("sessionId=")[1].split("&")[0]
    detail = client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/{current_attempt_id}"
    )
    assert detail.status_code == 200
    assert detail.json()["content_version_is_current"] is False


def test_history_final_review_entries_expose_student_safe_summary_facts(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(AccessToken.user_id).where(AccessToken.label == "pytest")
        )
        assert student_id is not None
        diagnostic_session = LearningSession(
            user_id=student_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            stage_source_id="FINAL-REVIEW",
            current_chapter="全课程综合诊断",
        )
        practice_session = LearningSession(
            user_id=student_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            stage_source_id="FINAL-REVIEW-CHAPTER-01",
            current_chapter="进程管理按章刷题",
        )
        session.add_all([diagnostic_session, practice_session])
        session.flush()
        completed_at = datetime(2026, 9, 3, 9, tzinfo=UTC)
        session.add_all(
            [
                StageAttempt(
                    session_id=diagnostic_session.id,
                    user_id=student_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    path_type="final_review",
                    stage_source_id="FINAL-REVIEW",
                    blueprint_source_id="FINAL-REVIEW-V3",
                    attempt_number=1,
                    random_seed=1,
                    question_source_ids=["Q-0001", "Q-0002"],
                    score=0.5,
                    core_score=0.5,
                    passed=False,
                    weak_knowledge_point_source_ids=["KP-01-001", "KP-01-002"],
                    completed_at=completed_at,
                ),
                StageAttempt(
                    session_id=practice_session.id,
                    user_id=student_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    path_type="final_review",
                    stage_source_id="FINAL-REVIEW-CHAPTER-01",
                    blueprint_source_id="FINAL-REVIEW-CHAPTER-V3",
                    attempt_number=1,
                    random_seed=2,
                    question_source_ids=["Q-0001"],
                    score=1.0,
                    core_score=1.0,
                    passed=True,
                    weak_knowledge_point_source_ids=["KP-01-001"],
                    completed_at=completed_at + timedelta(minutes=1),
                ),
            ]
        )

    response = client.get(
        "/api/v1/learning/history",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    final_attempts = [
        item for item in response.json()["attempts"] if item["path_type"] == "final_review"
    ]
    final_summaries = [
        (item["chapter"], item["question_count"], item["score"])
        for item in final_attempts
    ]
    assert final_summaries == [
        ("进程管理按章刷题", 1, 1.0),
        ("全课程综合诊断", 2, 0.5),
    ]
    assert [item["weak_chapters"] for item in final_attempts] == [["进程管理"], ["进程管理"]]
    assert "KP-01-001" not in str(final_attempts)

    detail_url = final_attempts[0]["detail_url"]
    practice_session_id = detail_url.split("sessionId=")[1].split("&")[0]
    practice_attempt_id = detail_url.split("attemptId=")[1]
    detail = client.get(
        "/api/v1/learning/sessions/"
        f"{practice_session_id}/stage-attempts/{practice_attempt_id}"
    )

    assert detail.status_code == 200, detail.text
    assert detail.json()["blueprint_source_id"] == "FINAL-REVIEW-CHAPTER-V3"
    assert detail.json()["question_count"] == 1
    assert detail.json()["score"] == 1.0
    assert detail.json()["weak_chapters"] == ["进程管理"]


def test_history_remains_readable_without_current_generation_binding(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding is not None
        binding.status = "retired"

    response = client.get(
        "/api/v1/learning/history",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("source_status", "readable"),
    [
        ("资料驱动生成，自动核验通过", True),
        ("资料驱动生成，自动核验通过（非教师签字）", True),  # noqa: RUF001 - exact legacy value
        ("题干、答案与解析已核验", True),
        ("draft", False),
    ],
)
def test_owned_old_beginner_replay_reads_legacy_source_status_without_reapproving(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    source_status: str,
    readable: bool,
) -> None:
    old_id, _current_id, foreign_id = _seed_cross_version_attempt_history(database, seeded_ids)
    with database.session_factory.begin() as db:
        old = db.get(StageAttempt, old_id)
        assert old is not None
        question = db.scalar(select(Question).where(
            Question.content_version_id == seeded_ids["content_version_id"],
            Question.source_id == "Q-0001",
        ))
        assert question is not None
        values = {
            column.name: getattr(question, column.name)
            for column in Question.__table__.columns
            if column.name not in {"id", "content_version_id", "review_status"}
        }
        old_question = Question(**values, content_version_id=old.content_version_id,
                                review_status=source_status)
        db.add(old_question)
        old.completed_at = None
        old.score = None
        old.passed = None
        answer = QuestionAttempt(
            session_id=old.session_id, user_id=old.user_id, course_id=old.course_id,
            content_version_id=old.content_version_id, stage_attempt_id=old.id,
            stage_source_id=old.stage_source_id, question_source_id="Q-0001",
            response="A", correct=True, score=1, scoring_method="deterministic",
            scoring_version="fixture", client_event_id="legacy-replay-fixture",
            result_snapshot={},
        )
        db.add(answer)
        db.flush()
        question_id, answer_id, session_id = old_question.id, answer.id, old.session_id
    before = _history_row_counts(database)
    path = f"/api/v1/learning/sessions/{session_id}/stage-attempts/{old_id}"
    for _ in range(2):
        result = client.get(path)
        assert result.status_code == (200 if readable else 409), result.text
        if readable:
            assert result.json()["content_version_is_current"] is False
            assert result.json()["questions"][0]["response"] == "A"
            assert result.json()["question_count"] == 1
    assert client.get(
        f"/api/v1/learning/sessions/{session_id}/stage-attempts/{foreign_id}"
    ).status_code == 404
    blocked_practice = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": session_id, "stage_source_id": "STG-01-1"},
    )
    assert blocked_practice.status_code == 409
    assert _history_row_counts(database) == before
    with database.session_factory() as db:
        preserved_question = db.get(Question, question_id)
        preserved_answer = db.get(QuestionAttempt, answer_id)
        assert preserved_question is not None and preserved_question.review_status == source_status
        assert preserved_answer is not None and preserved_answer.response == "A"
        assert db.scalar(select(func.count()).select_from(QuestionAttempt).where(
            QuestionAttempt.stage_attempt_id == old_id
        )) == 1


def test_current_beginner_replay_does_not_admit_legacy_source_status(
    client: TestClient, database: Database, seeded_ids: dict[str, str]
) -> None:
    _old_id, current_id, _foreign_id = _seed_cross_version_attempt_history(database, seeded_ids)
    with database.session_factory.begin() as db:
        current = db.get(StageAttempt, current_id)
        question = db.scalar(select(Question).where(
            Question.content_version_id == seeded_ids["content_version_id"],
            Question.source_id == "Q-0001",
        ))
        assert current is not None and question is not None
        question.review_status = "题干、答案与解析已核验"
        session_id = current.session_id
    result = client.get(f"/api/v1/learning/sessions/{session_id}/stage-attempts/{current_id}")
    assert result.status_code == 409
    assert result.json()["detail"]["code"] == "stage_attempt_question_missing"
