from __future__ import annotations

from sqlalchemy.orm import Session

from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)
from os_agent_system.modules.learning.models import LearningPath, LearningSession

DEFAULT_PATH_TYPE = "beginner"
ALLOWED_PATH_TYPES = frozenset({"beginner", "final_review", "exam_408"})


def resolve_session_path_type(
    db: Session,
    learning_session: LearningSession,
) -> str:
    if learning_session.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
        return "final_review"
    if (
        learning_session.stage_source_id is not None
        and learning_session.stage_source_id.startswith(
            FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
        )
    ):
        return "final_review"
    if learning_session.learning_path_id is None:
        return DEFAULT_PATH_TYPE
    path = db.get(LearningPath, learning_session.learning_path_id)
    if path is None or path.path_type not in ALLOWED_PATH_TYPES:
        return DEFAULT_PATH_TYPE
    return path.path_type
