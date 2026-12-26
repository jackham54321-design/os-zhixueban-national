from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
from scripts.original_408.build_course_v2 import WORKBOOK_NAME, build
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import CoursePathContentBinding
from os_agent_system.modules.learning.exam_training_models import ExamPracticeSubmission
from os_agent_system.modules.learning.models import QuestionAttempt, StageAttempt


def test_full_candidate_native_training_and_actual_figure_bytes(
    tmp_path: Path, client: TestClient, database: Database, seeded_ids: dict[str, str]
) -> None:
    # This published binding is only a disposable test fixture, not teacher approval.
    output = tmp_path / "candidate"
    build(output, include_exam_supplement=True)
    with database.session_factory.begin() as db:
        imported = stage_content_package(db, output / WORKBOOK_NAME, output / "assets", "fixture")
        db.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="exam_408",
                content_version_id=imported.content_version_id,
                status="active",
            )
        )
    client.app.state.settings.content_assets = output / "assets"
    prefix = "/api/v1/learning/exam-408"
    catalog_response = client.get(
        f"{prefix}/catalog", params={"course_id": seeded_ids["course_id"]}
    )
    assert catalog_response.status_code == 200
    catalog = catalog_response.json()
    assert len(catalog["questions"]) == 217
    assert [w["question_count"] for w in catalog["frequency_windows"]] == [217, 120, 60]
    assert all(
        q["standard_answer"] is None and q["reference_explanation"] is None
        for q in catalog["questions"]
    )
    assert all("reference_answer" not in part for q in catalog["questions"] for part in q["parts"])
    assert catalog["exam_feedback_enabled"] is False
    assert {q["source_id"]: q["verification_parts"] for q in catalog["questions"]
            if q["verification_parts"]} == {
        "OS408-SD-Q-TRUE-2017-46": [1], "OS408-FS-Q-TRUE-2010-45": [2],
    }

    def create(**selector):
        response = client.post(
            f"{prefix}/practice-attempts",
            json={
                "course_id": seeded_ids["course_id"],
                "content_version_id": imported.content_version_id,
                **selector,
            },
        )
        assert response.status_code == 200
        return response.json()

    for question in catalog["questions"]:
        if not question["figures"]:
            continue
        practice = create(mode="question", question_source_id=question["source_id"])
        for figure in practice["questions"][0]["figures"]:
            response = client.get(figure["asset_url"])
            assert response.status_code == 200
            assert response.headers["content-type"] == "image/png"
            assert hashlib.sha256(response.content).hexdigest() == figure["asset_sha256"]
    target = next(q for q in catalog["questions"] if (q["year"], q["number"]) == (2010, 46))
    practice = create(
        mode="year", year=2010, question_type="comprehensive", answer_status="verified"
    )
    assert len(practice["questions"]) == 2
    attempt_id = practice["id"]
    answer_url = f"{prefix}/practice-attempts/{attempt_id}/answers/{target['source_id']}/draft"
    partial = client.put(answer_url, json={"expected_revision": 0, "response": {"1": "页号5"}})
    assert partial.status_code == 200 and partial.json()["revision"] == 1
    submit_url = f"{prefix}/practice-attempts/{attempt_id}/submit"
    incomplete = client.post(
        submit_url,
        headers={"Idempotency-Key": "incomplete"},
        json={
            "expected_revision": 1,
            "question_source_ids": [target["source_id"]],
        },
    )
    assert incomplete.status_code == 422
    restored = client.get(f"{prefix}/practice-attempts/{attempt_id}").json()
    assert restored["drafts"][0]["response"] == {"1": "页号5"}
    assert all(q["standard_answer"] is None for q in restored["questions"])
    answer = {
        "1": "页号5，偏移3CAH",
        "2": "7*400H+3CAH=1FCAH",
        "3": {"response": "", "skipped": True},
    }
    assert (
        client.put(answer_url, json={"expected_revision": 1, "response": answer}).status_code == 200
    )
    submission = client.post(
        submit_url,
        headers={"Idempotency-Key": "complete"},
        json={
            "expected_revision": 2,
            "question_source_ids": [target["source_id"]],
        },
    ).json()
    assert submission["formal_score"] is None
    assert len(submission["questions"]) == 1
    assert "1FCAH" in submission["questions"][0]["standard_answer"]
    positions = submission["questions"][0]["review_positions"]
    assert {n for position in positions for n in position["parts"]} == {1, 2, 3}
    assert {p["point_source_id"] for p in positions} == {"OS408-MM-KP-02", "OS408-MM-KP-06"}
    assert all("#teaching-block-" in p["url"] for p in positions)
    restored = client.get(f"{prefix}/practice-attempts/{attempt_id}").json()
    assert (
        next(q for q in restored["questions"] if q["source_id"] != target["source_id"])[
            "standard_answer"
        ]
        is None
    )
    submission_id = submission["submission_id"]
    with database.session_factory.begin() as db:
        immutable = db.get(ExamPracticeSubmission, submission_id).result_snapshot
    assert (
        client.post(
            f"{prefix}/submissions/{submission_id}/self-review",
            json={
                "question_source_id": target["source_id"],
                "marked_comp": True,
                "note": "复习CLOCK指针",
            },
        ).status_code
        == 200
    )
    reviews = client.get(
        f"{prefix}/review-items", params={"course_id": seeded_ids["course_id"]}
    ).json()
    assert reviews["items"][0]["question_source_id"] == target["source_id"]
    assert "stageId=" in reviews["items"][0]["remediation_url"]
    retry = create(
        mode="question",
        question_source_id=target["source_id"],
        retry_of_submission_id=submission_id,
    )
    assert not retry["submissions"] and retry["questions"][0]["standard_answer"] is None
    with database.session_factory.begin() as db:
        assert db.get(ExamPracticeSubmission, submission_id).result_snapshot == immutable
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 0
