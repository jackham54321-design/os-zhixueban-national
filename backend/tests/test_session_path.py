from __future__ import annotations

from os_agent_system.core.database import Database
from os_agent_system.modules.learning.models import LearningSession
from os_agent_system.modules.learning.session_path import resolve_session_path_type


def test_missing_learning_path_reference_falls_back_to_beginner(
    database: Database,
) -> None:
    learning_session = LearningSession(
        user_id="user-missing-path",
        course_id="course-missing-path",
        content_version_id="version-missing-path",
        learning_path_id="path-does-not-exist",
    )

    with database.session_factory() as session:
        assert resolve_session_path_type(session, learning_session) == "beginner"
