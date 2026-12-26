from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qa_browser_app import (
    ASSETS,
    QA1_BROWSER_TOKEN,
    V19_APPROVAL,
    V19_WORKBOOK,
    BrowserScriptedGateway,
    create_browser_app,
)
from sqlalchemy import select
from synthetic_final_pool import seed_synthetic_final_pool

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    Question,
    QuestionKnowledgePoint,
)
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {QA1_BROWSER_TOKEN}"}


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_synthetic_v19_shape_full_course_final_review_includes_subjective_types(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "real-v19-full-course-final-review.db"
    monkeypatch.setenv("OS_AGENT_QA1_BROWSER_DB", str(database_path))
    application = create_browser_app()
    database = application.state.database

    seed_synthetic_final_pool(
        database, application.state.qa_browser_fixture["content_version_id"], tmp_path=tmp_path
    )

    with TestClient(application) as client:
        fixture = application.state.qa_browser_fixture
        overview = client.get(
            "/api/v1/learning/overview",
            headers=_headers(),
        )
        assert overview.status_code == 200
        assert overview.json()[0]["available_paths"] == [
            "beginner",
            "final_review",
        ]

        review = client.get(
            "/api/v1/learning/final-review",
            params={"course_id": fixture["course_id"]},
            headers=_headers(),
        )
        assert review.status_code == 200
        assert review.json()["algorithm_version"] == "final-review-v2"
        assert review.json()["diagnosis"] == {
            "status": "needs_diagnosis",
            "required_stage_count": 8,
            "completed_stage_count": 0,
        }
        assert len(review.json()["anchors"]) == 8
        assert [action["kind"] for action in review.json()["actions"]] == [
            "start_diagnosis"
        ]
        assert review.json()["actions"][0]["stage_source_id"] == (
            FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        )

        created = client.post(
            "/api/v1/learning/sessions",
            headers=_headers(),
            json={
                "course_id": fixture["course_id"],
                "content_version_id": fixture["content_version_id"],
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                "current_chapter": "全课程期末诊断",
            },
        )
        assert created.status_code == 201
        session_id = created.json()["id"]
        assembled = client.post(
            "/api/v1/stages/assemble",
            headers=_headers(),
            json={
                "session_id": session_id,
                "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            },
        )
        assert assembled.status_code == 200
        assembly = assembled.json()
        assert assembly["blueprint_source_id"] == FINAL_REVIEW_BLUEPRINT_SOURCE_ID
        assert assembly["question_count"] >= 24
        assert len(set(assembly["question_source_ids"])) == assembly["question_count"]

        with database.session_factory() as session:
            questions = list(
                session.scalars(
                    select(Question).where(
                        Question.source_id.in_(assembly["question_source_ids"])
                    )
                )
            )
            answers_by_id = {
                question.source_id: question.standard_answer
                for question in questions
            }
            question_type_by_id = {
                question.source_id: question.question_type
                for question in questions
            }
            chapter_rows = list(
                session.execute(
                    select(Question.source_id, KnowledgePoint.chapter_order)
                    .join(
                        QuestionKnowledgePoint,
                        QuestionKnowledgePoint.question_id == Question.id,
                    )
                    .join(
                        KnowledgePoint,
                        KnowledgePoint.id
                        == QuestionKnowledgePoint.knowledge_point_id,
                    )
                    .where(
                        Question.source_id.in_(assembly["question_source_ids"]),
                        QuestionKnowledgePoint.is_primary.is_(True),
                    )
                ).tuples()
            )

        # 期末卷只含三种正式题型，且三种都存在(含主观题)
        selected_types = {
            question_type_by_id[source_id]
            for source_id in assembly["question_source_ids"]
        }
        assert {"选择题", "综合题", "简答题"} <= selected_types
        assert not ({"判断题", "填空题", "名词解释题"} & selected_types)
        # 每题归属唯一章节，八章均覆盖
        chapter_by_question = {
            question_id: chapter_order
            for question_id, chapter_order in chapter_rows
        }
        assert set(chapter_by_question) == set(
            assembly["question_source_ids"]
        )
        assert set(chapter_by_question.values()) == set(range(1, 9))

        # 可自动判分客观题样例提交:仍走 not_required，自动判分路径保持
        objective_source_ids = [
            source_id
            for source_id in assembly["question_source_ids"]
            if answers_by_id.get(source_id)
        ]
        assert objective_source_ids
        attempted = client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            headers=_headers(),
            json={
                "client_event_id": "full-review:objective-sample",
                "stage_attempt_id": assembly["stage_attempt_id"],
                "question_source_id": objective_source_ids[0],
                "response": answers_by_id[objective_source_ids[0]],
            },
        )
        assert attempted.status_code == 201
        assert attempted.json()["review_status"] == "not_required"

    assert isinstance(application.state.model_gateway, BrowserScriptedGateway)
    # 组装与客观题样例不触发真实模型调用;主观题评分走既有 rubric 链路(不在此离线断言内)
    assert application.state.model_gateway.request_count == 0
