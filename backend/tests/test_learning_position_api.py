from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    Course,
    CoursePathContentBinding,
    Enrollment,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    StageAttempt,
)


def position_payload(
    seeded_ids: dict[str, str],
    *,
    point: str,
) -> dict[str, str]:
    return {
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
        "path_type": "beginner",
        "stage_source_id": "STG-01-1",
        "knowledge_point_source_id": point,
        "client_event_id": "position:conflict-1",
    }


def _fixture_user_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
    assert user_id is not None
    return user_id


def test_position_update_replays_once_without_test_records(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    payload = position_payload(seeded_ids, point="KP-01-001")
    payload["client_event_id"] = "position:fixture-1"
    target_url = (
        "/learn/points/KP-01-001"
        f"?courseId={seeded_ids['course_id']}&stageId=STG-01-1"
    )

    first = client.put("/api/v1/learning/position", json=payload)
    replay = client.put("/api/v1/learning/position", json=payload)

    assert first.status_code == 200
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert first.json() == {
        "path_id": first.json()["path_id"],
        "event_id": first.json()["event_id"],
        "path_type": "beginner",
        "stage_source_id": "STG-01-1",
        "knowledge_point_source_id": "KP-01-001",
        "target_url": target_url,
        "algorithm_version": "path-v1",
    }

    with database.session_factory() as session:
        path = session.scalar(select(LearningPath))
        event = session.scalar(
            select(LearningEvent).where(
                LearningEvent.event_type == "learning_position_updated"
            )
        )
        assert path is not None
        assert event is not None
        assert path.current_stage_source_id == "STG-01-1"
        assert path.current_knowledge_point_source_id == "KP-01-001"
        assert path.ordered_stage_source_ids == ["STG-01-1"]
        assert path.target == "KP-01-001"
        assert path.last_position == {"url": target_url}
        assert event.session_id is None
        assert event.payload == {
            "request": payload,
            "result": first.json(),
            "generation_binding_id": path.course_path_binding_id,
        }
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 1
        assert session.scalar(
            select(func.count()).select_from(LearningEvent).where(
                LearningEvent.event_type == "learning_position_updated"
            )
        ) == 1
        assert session.scalar(select(func.count()).select_from(LearningSession)) == 0
        assert session.scalar(select(func.count()).select_from(StageAttempt)) == 0


def test_same_event_id_with_different_point_returns_conflict(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    first_payload = position_payload(seeded_ids, point="KP-01-001")
    changed_payload = position_payload(seeded_ids, point="KP-01-002")

    assert (
        client.put("/api/v1/learning/position", json=first_payload).status_code
        == 200
    )
    conflict = client.put("/api/v1/learning/position", json=changed_payload)

    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "client_event_id_conflict"


def test_position_point_must_belong_to_the_requested_stage(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    response = client.put(
        "/api/v1/learning/position",
        json=position_payload(seeded_ids, point="KP-99-001"),
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "point_not_in_stage"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_position_rejects_a_mismatched_content_version(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    payload = position_payload(seeded_ids, point="KP-01-001")
    payload["content_version_id"] = "content-version-mismatch"

    response = client.put("/api/v1/learning/position", json=payload)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_position_generation_drift_precedes_navigation_and_writes_nothing(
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

    response = client.put(
        "/api/v1/learning/position",
        json=position_payload(seeded_ids, point="KP-99-001"),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_position_rejects_a_course_outside_the_token_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        other_course = Course(code="OS-POSITION-OTHER", title="其他课程")
        session.add(other_course)
        session.flush()
        session.add(Enrollment(user_id=user_id, course_id=other_course.id))
        other_course_id = other_course.id
    payload = position_payload(seeded_ids, point="KP-01-001")
    payload["course_id"] = other_course_id

    response = client.put("/api/v1/learning/position", json=payload)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_scope_required"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_beginner_and_final_review_positions_do_not_overwrite_each_other(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    beginner_payload = position_payload(seeded_ids, point="KP-01-001")
    beginner_payload["client_event_id"] = "position:beginner"
    final_payload = position_payload(seeded_ids, point="KP-01-002")
    final_payload["path_type"] = "final_review"
    final_payload["client_event_id"] = "position:final-review"

    beginner = client.put("/api/v1/learning/position", json=beginner_payload)
    final = client.put("/api/v1/learning/position", json=final_payload)

    assert beginner.status_code == 200
    assert final.status_code == 200
    assert final.json()["path_type"] == "final_review"
    assert final.json()["target_url"] == (
        "/learn/points/KP-01-002"
        f"?courseId={seeded_ids['course_id']}&stageId=STG-01-1"
        "&pathType=final_review"
    )
    with database.session_factory() as session:
        paths = list(
            session.scalars(select(LearningPath).order_by(LearningPath.path_type))
        )
        assert [path.path_type for path in paths] == ["beginner", "final_review"]
        assert [path.current_knowledge_point_source_id for path in paths] == [
            "KP-01-001",
            "KP-01-002",
        ]
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 2


def test_late_position_from_same_browser_session_cannot_overwrite_newer_navigation(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    browser_session_id = "00000000-0000-4000-8000-000000000777"
    newer = position_payload(seeded_ids, point="KP-01-002")
    newer["client_event_id"] = f"position:{browser_session_id}:2"
    older = position_payload(seeded_ids, point="KP-01-001")
    older["client_event_id"] = f"position:{browser_session_id}:1"

    assert client.put("/api/v1/learning/position", json=newer).status_code == 200
    late = client.put("/api/v1/learning/position", json=older)

    assert late.status_code == 200
    assert late.json()["knowledge_point_source_id"] == "KP-01-002"
    with database.session_factory() as session:
        path = session.scalar(select(LearningPath))
        assert path is not None
        assert path.current_knowledge_point_source_id == "KP-01-002"
        assert path.last_position["client_event_id"] == newer["client_event_id"]


def test_legacy_position_cannot_overwrite_an_ordered_navigation(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    browser_session_id = "00000000-0000-4000-8000-000000000778"
    ordered = position_payload(seeded_ids, point="KP-01-002")
    ordered["client_event_id"] = f"position:{browser_session_id}:2"
    legacy = position_payload(seeded_ids, point="KP-01-001")
    legacy["client_event_id"] = "position:legacy-after-ordered"

    assert client.put("/api/v1/learning/position", json=ordered).status_code == 200
    late = client.put("/api/v1/learning/position", json=legacy)

    assert late.status_code == 200
    assert late.json()["knowledge_point_source_id"] == "KP-01-002"
    with database.session_factory() as session:
        path = session.scalar(select(LearningPath))
        assert path is not None
        assert path.current_knowledge_point_source_id == "KP-01-002"
        assert path.last_position["client_event_id"] == ordered["client_event_id"]


def test_final_review_position_uses_its_independent_stage_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    client.app.state.settings.final_review_stage_source_ids = ["STG-01-2"]
    payload = position_payload(seeded_ids, point="KP-01-001")
    payload["path_type"] = "final_review"
    payload["client_event_id"] = "position:final-review-outside-scope"

    response = client.put("/api/v1/learning/position", json=payload)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "stage_not_found"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_position_rejects_an_unsupported_path_type(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    payload = position_payload(seeded_ids, point="KP-01-001")
    payload["path_type"] = "postgraduate_408"

    response = client.put("/api/v1/learning/position", json=payload)

    assert response.status_code == 422
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 0
        assert session.scalar(select(func.count()).select_from(LearningEvent)) == 0
