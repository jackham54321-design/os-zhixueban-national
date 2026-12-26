from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import Enrollment
from os_agent_system.modules.learning.models import LearningEvent, LearningPath


def _fixture_user_id(database: Database) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(select(Enrollment.user_id))
    assert user_id is not None
    return user_id


def test_learning_paths_are_unique_per_path_type(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    try:
        paths = [
            LearningPath(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                path_type="beginner",
                current_stage_source_id="STG-01-1",
                current_knowledge_point_source_id="KP-01-001",
                last_position={"url": "/learn/points/KP-01-001"},
            ),
            LearningPath(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                path_type="final_review",
                current_stage_source_id="STG-01-1",
                current_knowledge_point_source_id="KP-01-002",
                last_position={"url": "/learn/points/KP-01-002"},
            ),
        ]
    except TypeError as error:
        pytest.fail(f"learning path cannot store navigation position: {error}")

    try:
        with database.session_factory.begin() as session:
            session.add_all(paths)
    except IntegrityError as error:
        pytest.fail(f"path types overwrite the same uniqueness scope: {error}")

    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningPath)) == 2


def test_navigation_event_does_not_require_a_test_session(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database)
    try:
        with database.session_factory.begin() as session:
            session.add(
                LearningEvent(
                    session_id=None,
                    user_id=user_id,
                    event_type="learning_position_updated",
                    client_event_id="navigation:model-1",
                    payload={"knowledge_point_source_id": "KP-01-001"},
                )
            )
    except IntegrityError as error:
        pytest.fail(f"navigation event still requires a test session: {error}")

    with database.session_factory() as session:
        event = session.scalar(
            select(LearningEvent).where(
                LearningEvent.user_id == user_id,
                LearningEvent.client_event_id == "navigation:model-1",
            )
        )
        assert event is not None
        assert event.session_id is None
