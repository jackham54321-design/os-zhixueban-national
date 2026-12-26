from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_school_final_quarantine import contaminate

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    Course,
    CoursePathContentBinding,
    Enrollment,
    Role,
    UserRole,
)
from os_agent_system.modules.learning.models import LearningSession, QuestionAttempt, StageAttempt
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256, load_school_final_bank

CATALOG = "/api/v1/learning/school-final-bank"


@pytest.fixture
def school_course(client: TestClient, database: Database, seeded_ids: dict[str, str]) -> str:
    bank = load_school_final_bank()
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        role_id = db.scalar(select(Role.id).where(Role.code == "student"))
        db.add(
            Course(
                id=bank.course_id,
                code="SCHOOL-LOCAL",
                title="本校期末",
                current_content_version_id=seeded_ids["content_version_id"],
            )
        )
        db.flush()
        db.add_all(
            [
                Enrollment(user_id=user_id, course_id=bank.course_id),
                UserRole(
                    user_id=user_id, role_id=role_id, scope_type="course", scope_id=bank.course_id
                ),
                CoursePathContentBinding(
                    course_id=bank.course_id,
                    path_type="course_current",
                    status="active",
                    content_version_id=seeded_ids["content_version_id"],
                ),
            ]
        )
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_local_bank_enabled": True}
    )
    return bank.course_id


def test_default_disabled_and_production_cannot_enable(
    client: TestClient, seeded_ids: dict[str, str]
) -> None:
    assert client.get(CATALOG, params={"course_id": seeded_ids["course_id"]}).status_code == 404
    with pytest.raises(ValueError, match="restricted to development/test"):
        Settings(environment="production", school_final_local_bank_enabled=True)
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"school_final_local_bank_enabled": True, "environment": "production"}
    )
    # The existing production security guard rejects this forged settings copy
    # before the local route is reached. Neither path can expose a preview bank.
    response = client.get(CATALOG, params={"course_id": seeded_ids["course_id"]})
    assert response.status_code in {404, 503}
    assert "questions" not in response.json()


def test_independent_pool_works_while_legacy_pool_stays_quarantined(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    school_course: str,
) -> None:
    contaminate(database, seeded_ids["content_version_id"])
    assert (
        client.get("/api/v1/learning/final-review", params={"course_id": school_course}).status_code
        == 409
    )
    response = client.get(CATALOG, params={"course_id": school_course})
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["counts"] == {"foundation": 25, "writing": 21, "problem": 13}
    assert catalog["bank_sha256"] == BANK_SHA256 and catalog["legacy_excluded_count"] == 89
    assert "/Users/" not in response.text and len(catalog["topics"]) == 38
    payload = {
        "course_id": school_course,
        "mode": "foundation",
        "question_count": 8,
        "random_seed": 8,
    }
    first = client.post(CATALOG + "/select", json=payload)
    assert first.status_code == 200
    assert first.json() == client.post(CATALOG + "/select", json=payload).json()
    assert {q["chapter_order"] for q in first.json()["questions"]} == set(range(1, 9))
    assert all(q["kind"] == "choice" for q in first.json()["questions"])
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(LearningSession)) == 0
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 0


@pytest.mark.parametrize("field", ["enrollment", "role", "token"])
def test_read_requires_current_course_access(
    client: TestClient, database: Database, school_course: str, field: str
) -> None:
    if field == "token":
        client.headers.pop("Authorization")
    else:
        with database.session_factory.begin() as db:
            if field == "enrollment":
                enrollment = db.scalar(
                    select(Enrollment).where(Enrollment.course_id == school_course)
                )
                enrollment.status = "inactive"
            else:
                assignment = db.scalar(select(UserRole).where(UserRole.scope_id == school_course))
                db.delete(assignment)  # pytest's temporary DB only
    response = client.get(CATALOG, params={"course_id": school_course})
    assert response.status_code in {401, 403}
    assert client.post(CATALOG + "/select", json={"course_id": school_course}).status_code in {
        401,
        403,
    }


def test_scope_and_capacity_fail_closed(
    client: TestClient, school_course: str, seeded_ids: dict[str, str]
) -> None:
    assert client.get(CATALOG, params={"course_id": seeded_ids["course_id"]}).status_code == 404
    for mode, count in [("foundation", 26), ("writing", 22), ("problem", 14)]:
        response = client.post(
            CATALOG + "/select",
            json={"course_id": school_course, "mode": mode, "question_count": count},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "school_final_verified_pool_insufficient"
    response = client.post(
        CATALOG + "/select", json={"course_id": school_course, "topic_ids": ["OS408-FAKE"]}
    )
    assert response.status_code == 409
    assert (
        client.post(
            CATALOG + "/select", json={"course_id": school_course, "question_count": True}
        ).status_code
        == 422
    )
    assert (
        client.post(
            CATALOG + "/select", json={"course_id": school_course, "source_type": "本校真题"}
        ).status_code
        == 422
    )


def test_every_topic_has_exact_bank_sources_and_complete_review_chain(
    client: TestClient, school_course: str
) -> None:
    bank = load_school_final_bank()
    for topic in bank.topics:
        original = [q for q in bank.questions if topic.id in q.topic_ids]
        mode = (
            "problem"
            if original[0].kind == "problem"
            else "writing"
            if any(q.kind == "written" for q in original)
            else "foundation"
        )
        response = client.post(
            CATALOG + "/select",
            json={
                "course_id": school_course,
                "mode": mode,
                "question_count": 1,
                "topic_ids": [topic.id],
            },
        )
        assert response.status_code == 200
        q = response.json()["questions"][0]
        expected = next(item for item in bank.questions if item.id == q["id"])
        assert q == expected.model_dump(mode="json")
        assert q["reviews"] and all(r["locator"] for r in q["sources"])
        assert (q["grading_mode"] == "objective") == (mode == "foundation")
