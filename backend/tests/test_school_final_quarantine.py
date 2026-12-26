from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import ContentVersion, Enrollment, Question
from os_agent_system.modules.learning.course_current_authority import (
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.learning.school_final_sources import (
    NETWORK_PAPER_NAMES,
    NETWORK_REFERENCE_SOURCE_TYPE,
    corrected_school_source_type,
    school_final_pool_quarantined,
)


def contaminate(database: Database, version_id: str, *, corrected_label: bool = False) -> None:
    with database.session_factory.begin() as session:
        session.add(
            Question(
                content_version_id=version_id,
                source_id="OLD-NETWORK",
                source_type=NETWORK_REFERENCE_SOURCE_TYPE if corrected_label else "本校期末真题",
                chapter="引论",
                question_type="选择题",
                prompt="网络参考题",
                standard_answer="A",
                review_status="approved",
                raw_data={"来源文件": "/original/" + NETWORK_PAPER_NAMES[0] + "\uff1b王道.pdf"},
            )
        )


def test_source_identity_corrects_both_papers_in_mixed_references_without_changing_data() -> None:
    for filename in NETWORK_PAPER_NAMES:
        raw = {"来源文件": "老师课件.pptx\uff1b/original/" + filename + "\uff1b王道.pdf"}
        assert corrected_school_source_type("本校期末真题", raw) == NETWORK_REFERENCE_SOURCE_TYPE
        assert raw["来源文件"].endswith("王道.pdf")
    assert (
        corrected_school_source_type("本校老师自测题", {"来源文件": "操作系统作业及答案.docx"})
        == "本校老师自测题"
    )


def test_changing_old_label_alone_does_not_unquarantine_a_shared_version(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    contaminate(database, seeded_ids["content_version_id"], corrected_label=True)
    with database.session_factory() as session:
        user_id = session.scalar(select(Enrollment.user_id))
        assert user_id is not None
        assert school_final_pool_quarantined(session, seeded_ids["content_version_id"])
        assert (
            resolve_course_current_authority(
                session,
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                path_type="final_review",
            )
            is None
        )
        assert (
            resolve_course_current_authority(
                session, user_id=user_id, course_id=seeded_ids["course_id"], path_type="beginner"
            )
            is not None
        )


def test_api_blocks_final_pool_and_session_but_preserves_beginner(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    contaminate(database, seeded_ids["content_version_id"])
    response = client.get(
        "/api/v1/learning/final-review", params={"course_id": seeded_ids["course_id"]}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "school_final_legacy_pool_isolated"
    for stage in ["FINAL-REVIEW", "FINAL-REVIEW-CHAPTER-1"]:
        response = client.post(
            "/api/v1/learning/sessions", json={**seeded_ids, "stage_source_id": stage}
        )
        assert response.status_code == 409
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningSession)) == 0
        assert session.scalar(select(func.count()).select_from(StageAttempt)) == 0
    response = client.post(
        "/api/v1/learning/sessions", json={**seeded_ids, "stage_source_id": "STG-01-1"}
    )
    assert response.status_code == 201


@pytest.mark.parametrize("stage", ["FINAL-REVIEW", "FINAL-REVIEW-CHAPTER-1"])
def test_unpinned_beginner_session_cannot_bypass_quarantined_final_assembly(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    stage: str,
) -> None:
    contaminate(database, seeded_ids["content_version_id"])
    response = client.post("/api/v1/learning/sessions", json=seeded_ids)
    assert response.status_code == 201
    session_id = response.json()["id"]
    response = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_id,
            "stage_source_id": stage,
            "chapter_order": 1,
            "question_count": 20,
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_generation_changed"
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(StageAttempt)) == 0


def test_unpublished_content_is_not_misreported_as_quarantined(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "staging"
    response = client.get(
        "/api/v1/learning/final-review", params={"course_id": seeded_ids["course_id"]}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_version_not_published"


def test_quarantine_does_not_disclose_status_to_an_inactive_enrollment(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    contaminate(database, seeded_ids["content_version_id"])
    with database.session_factory.begin() as session:
        enrollment = session.scalar(select(Enrollment))
        assert enrollment is not None
        enrollment.status = "inactive"
    response = client.get(
        "/api/v1/learning/final-review", params={"course_id": seeded_ids["course_id"]}
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "active_enrollment_required"


def test_existing_final_history_remains_readable_after_quarantine(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        user_id = session.scalar(select(Enrollment.user_id))
        assert user_id is not None
        old_session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            stage_source_id="FINAL-REVIEW",
        )
        session.add(old_session)
        session.flush()
        attempt = StageAttempt(
            session_id=old_session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            path_type="final_review",
            stage_source_id="FINAL-REVIEW",
            blueprint_source_id="FINAL-REVIEW-V2",
            attempt_number=1,
            random_seed=8,
            question_source_ids=["Q-0001"],
            score=0.75,
            core_score=0.75,
            passed=True,
            completed_at=datetime.now(UTC),
        )
        session.add(attempt)
        session.flush()
        attempt_id = attempt.id
    contaminate(database, seeded_ids["content_version_id"])
    response = client.get("/api/v1/learning/history", params={"course_id": seeded_ids["course_id"]})
    assert response.status_code == 200
    row = next(row for row in response.json()["attempts"] if attempt_id in row["detail_url"])
    assert row["score"] == 0.75 and row["path_type"] == "final_review"
    with database.session_factory() as session:
        persisted = session.get(StageAttempt, attempt_id)
        assert (
            persisted is not None
            and persisted.score == 0.75
            and persisted.question_source_ids == ["Q-0001"]
        )
