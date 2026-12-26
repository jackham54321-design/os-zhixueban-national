from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import ForeignKeyConstraint, select
from test_exam_408_api import _create_distinct_exam_408_version, _exam_binding_id

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import CoursePathContentBinding, Enrollment
from os_agent_system.modules.learning.models import (
    LearningPath,
    LearningSession,
    StageAttempt,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/d8f0a2c4e6b8_bind_sessions_to_course_path.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "bind_sessions_to_course_path",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_learning_session_model_binds_one_course_path_generation() -> None:
    column = LearningSession.__table__.c.course_path_binding_id

    assert column.nullable is True
    assert column.type.length == 36
    assert column.index is True
    foreign_keys = [
        constraint
        for constraint in LearningSession.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    ]
    assert any(
        tuple(element.target_fullname for element in constraint.elements)
        == ("course_path_content_bindings.id",)
        for constraint in foreign_keys
    )


def test_binding_generation_migration_extends_the_current_unique_head() -> None:
    migration = _migration_module()

    assert migration.revision == "d8f0a2c4e6b8"
    assert migration.down_revision == "c7e9a1b3d5f7"


def test_exam408_session_never_revives_after_binding_recreation(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    content = _create_distinct_exam_408_version(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = [
        content["stage_source_id"]
    ]
    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": content["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": content["stage_source_id"],
            "knowledge_point_source_id": content["point_source_id"],
            "client_event_id": "position:binding-generation",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert position.status_code == 200

    session_payload = {
        "course_id": seeded_ids["course_id"],
        "content_version_id": content["content_version_id"],
        "learning_path_id": position.json()["path_id"],
        "stage_source_id": content["stage_source_id"],
    }
    first_session = client.post("/api/v1/learning/sessions", json=session_payload)
    assert first_session.status_code == 201
    first_binding_id = first_session.json()["course_path_binding_id"]
    first_assembly = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": first_session.json()["id"],
            "stage_source_id": content["stage_source_id"],
        },
    )
    assert first_assembly.status_code == 200

    with database.session_factory.begin() as session:
        first_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.id == first_binding_id
            )
        )
        assert first_binding is not None
        first_binding.status = "retired"
        second_binding = CoursePathContentBinding(
            course_id=seeded_ids["course_id"],
            path_type="exam_408",
            content_version_id=content["content_version_id"],
            status="active",
        )
        session.add(second_binding)
        session.flush()
        second_binding_id = second_binding.id

    stale_first = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": first_session.json()["id"],
            "stage_source_id": content["stage_source_id"],
        },
    )
    assert stale_first.status_code == 409
    assert stale_first.json()["detail"]["code"] == (
        "exam_408_session_generation_changed"
    )

    stale_path = client.post("/api/v1/learning/sessions", json=session_payload)
    assert stale_path.status_code == 409
    assert stale_path.json()["detail"]["code"] == "content_generation_changed"
    position_payload = {
        "course_id": seeded_ids["course_id"],
        "content_version_id": content["content_version_id"],
        "path_type": "exam_408", "stage_source_id": content["stage_source_id"],
        "knowledge_point_source_id": content["point_source_id"],
        "client_event_id": "position:binding-generation-2",
        "course_path_binding_id": second_binding_id,
    }
    second_position = client.put("/api/v1/learning/position", json=position_payload)
    assert second_position.status_code == 200
    session_payload["learning_path_id"] = second_position.json()["path_id"]
    second_session = client.post("/api/v1/learning/sessions", json=session_payload)
    assert second_session.status_code == 201
    assert second_session.json()["id"] != first_session.json()["id"]
    assert second_session.json()["course_path_binding_id"] == second_binding_id

    with database.session_factory.begin() as session:
        second_binding = session.get(CoursePathContentBinding, second_binding_id)
        assert second_binding is not None
        second_binding.status = "retired"
        third_binding = CoursePathContentBinding(
            course_id=seeded_ids["course_id"],
            path_type="exam_408",
            content_version_id=content["content_version_id"],
            status="active",
        )
        session.add(third_binding)
        session.flush()
        third_binding_id = third_binding.id

    stale_second = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": second_session.json()["id"],
            "stage_source_id": content["stage_source_id"],
        },
    )
    assert stale_second.status_code == 409
    assert stale_second.json()["detail"]["code"] == (
        "exam_408_session_generation_changed"
    )
    assert client.post("/api/v1/learning/sessions", json=session_payload).status_code == 409
    third_position = client.put("/api/v1/learning/position", json={
        **position_payload, "client_event_id": "position:binding-generation-3",
        "course_path_binding_id": third_binding_id,
    })
    assert third_position.status_code == 200
    session_payload["learning_path_id"] = third_position.json()["path_id"]
    third_session = client.post("/api/v1/learning/sessions", json=session_payload)
    assert third_session.status_code == 201
    assert third_session.json()["course_path_binding_id"] == third_binding_id


def test_current_bindings_do_not_revive_legacy_null_paths_or_attempts(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    content = _create_distinct_exam_408_version(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = [content["stage_source_id"]]
    with database.session_factory.begin() as session:
        enrollment = session.scalar(
            select(Enrollment).where(Enrollment.course_id == seeded_ids["course_id"])
        )
        assert enrollment is not None
        enrollment.learning_goal = "exam_408"
        legacy_exam_path = LearningPath(
            user_id=enrollment.user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=content["content_version_id"],
            course_path_binding_id=None,
            path_type="exam_408",
            current_stage_source_id=content["stage_source_id"],
            current_knowledge_point_source_id=content["point_source_id"],
        )
        legacy_beginner_path = LearningPath(
            user_id=enrollment.user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=None,
            path_type="beginner",
            current_stage_source_id="STG-01-1",
            current_knowledge_point_source_id="KP-01-001",
        )
        session.add_all([legacy_exam_path, legacy_beginner_path])
        session.flush()
        legacy_exam_session = LearningSession(
            user_id=enrollment.user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=content["content_version_id"],
            course_path_binding_id=None,
            learning_path_id=legacy_exam_path.id,
            stage_source_id=content["stage_source_id"],
            current_chapter=None,
            last_position={},
        )
        legacy_beginner_session = LearningSession(
            user_id=enrollment.user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=None,
            learning_path_id=legacy_beginner_path.id,
            stage_source_id="STG-01-1",
            current_chapter=None,
            last_position={},
        )
        session.add_all([legacy_exam_session, legacy_beginner_session])
        session.flush()
        legacy_exam_attempt = StageAttempt(
            session_id=legacy_exam_session.id,
            user_id=enrollment.user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=content["content_version_id"],
            course_path_binding_id=None,
            path_type="exam_408",
            stage_source_id=content["stage_source_id"],
            blueprint_source_id="legacy-exam",
            attempt_number=1,
            random_seed=1,
            question_source_ids=[],
            passed=True,
        )
        session.add_all(
            [
                legacy_exam_attempt,
                StageAttempt(
                    session_id=legacy_beginner_session.id,
                    user_id=enrollment.user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=None,
                    path_type="beginner",
                    stage_source_id="STG-01-1",
                    blueprint_source_id="legacy-beginner",
                    attempt_number=1,
                    random_seed=1,
                    question_source_ids=[],
                ),
            ]
        )

    roadmap = client.get(
        f"/api/v1/learning/stages/{content['stage_source_id']}/roadmap",
        params={"course_id": seeded_ids["course_id"], "path_type": "exam_408"},
    )
    exam_overview = client.get("/api/v1/learning/overview")
    with database.session_factory.begin() as session:
        enrollment = session.scalar(
            select(Enrollment).where(Enrollment.course_id == seeded_ids["course_id"])
        )
        assert enrollment is not None
        enrollment.learning_goal = "beginner"
    beginner_overview = client.get("/api/v1/learning/overview")

    assert roadmap.status_code == 200
    # Unbound history cannot supply the identity of any current generation.
    assert roadmap.json()["stage"]["attempts_used"] == 0
    assert roadmap.json()["stage"]["latest_passed"] is None
    assert exam_overview.status_code == 200
    assert exam_overview.json()[0]["continue_target"] is None
    assert beginner_overview.status_code == 200
    assert beginner_overview.json()[0]["continue_target"] is None
