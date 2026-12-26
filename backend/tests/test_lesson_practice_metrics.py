from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from test_lesson_checkpoints import _payload

from os_agent_system.modules.content.models import Enrollment, Role, UserRole
from os_agent_system.modules.learning.models import LearningEvent


def test_metrics_are_course_scoped_and_exclude_qa_and_keep_generations_separate(
    client, database, seeded_ids
):
    context = _payload(database, seeded_ids)
    endpoint = "/api/v1/teacher/lesson-practice-metrics"
    params = {"course_id": seeded_ids["course_id"]}
    assert client.get(endpoint, params=params).status_code == 403
    with database.session_factory.begin() as db:
        enrollment = db.scalar(select(Enrollment))
        teacher = Role(code="teacher", name="教师")
        db.add(teacher)
        db.flush()
        db.add(
            UserRole(
                user_id=enrollment.user_id,
                role_id=teacher.id,
                scope_type="course",
                scope_id=seeded_ids["course_id"],
            )
        )
        for role, correct in (
            ("concept", True),
            ("transfer", False),
            ("transfer", True),
            ("delayed_review", True),
        ):
            db.add(
                LearningEvent(
                    user_id=enrollment.user_id,
                    event_type="checkpoint_attempted",
                    client_event_id=f"checkpoint:{uuid4()}",
                    occurred_at=datetime.now(UTC) - timedelta(hours=25),
                    payload={
                        **context,
                        "knowledge_point_source_id": "KP-01-029",
                        "result": {
                            "practice_role": role,
                            "correct": correct,
                            "independent": role == "transfer" and correct,
                            "delayed_review_passed": role == "delayed_review",
                        },
                    },
                )
            )
        db.add(
            LearningEvent(
                user_id=enrollment.user_id,
                event_type="checkpoint_attempted",
                client_event_id=f"checkpoint:{uuid4()}",
                payload={
                    **context,
                    "course_path_binding_id": str(uuid4()),
                    "result": {"practice_role": "transfer", "correct": False},
                },
            )
        )
    result = client.get(endpoint, params=params)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["first_lesson_started_count"] == data["first_lesson_completed_count"] == 1
    assert data["points"][0]["wrong_attempt_count"] == 1
    assert data["points"][0]["delayed_due_count"] == 1
    assert data["points"][0]["independent_transfer_count"] == 1
    assert client.get(endpoint, params={"course_id": str(uuid4())}).status_code == 403
    with database.session_factory.begin() as db:
        db.scalar(select(Enrollment)).cohort_code = "QA-learning-product"
    data = client.get(endpoint, params=params).json()
    assert data["first_lesson_started_count"] == 0
    assert data["points"] == []
