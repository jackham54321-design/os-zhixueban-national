from __future__ import annotations

from typing import Any

from sqlalchemy import event, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    User,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    QuestionAttempt,
    StageAttempt,
)

THREE_QUESTIONS = ["Q-0001", "Q-0002", "Q-9999"]


def _single_attempt(
    *,
    session_id: str,
    user_id: str,
    course_id: str,
    content_version_id: str,
    stage_attempt_id: str,
    question_source_id: str,
    client_event_id: str,
    score: float,
    correct: bool,
) -> QuestionAttempt:
    return QuestionAttempt(
        session_id=session_id,
        user_id=user_id,
        course_id=course_id,
        content_version_id=content_version_id,
        stage_attempt_id=stage_attempt_id,
        stage_source_id="STG-01-1",
        question_source_id=question_source_id,
        knowledge_point_source_ids=[question_source_id],
        response="fixture-answer",
        confidence=0.9,
        correct=correct,
        score=score,
        scoring_method="server_normalized_exact",
        scoring_version="normalized-exact-v1",
        scoring_evidence={"authority": "server_content"},
        review_status="not_required",
        client_event_id=client_event_id,
        result_snapshot={"score": score},
    )


def _seed_stage(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    question_source_ids: list[str] = THREE_QUESTIONS,
) -> tuple[str, str, str]:
    """构造一个待评估的 stage_attempt 及其已评分 attempt 集合。

    返回 (session_id, stage_attempt_id, user_id)。
    """
    course_id = seeded_ids["course_id"]
    content_version_id = seeded_ids["content_version_id"]
    with database.session_factory.begin() as db:
        user = db.scalar(select(User))
        binding = db.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.content_version_id == content_version_id,
                CoursePathContentBinding.status == "active",
            )
        )
        assert user is not None and binding is not None

        session = LearningSession(
            user_id=user.id,
            course_id=course_id,
            content_version_id=content_version_id,
            course_path_binding_id=binding.id,
            status="active",
        )
        db.add(session)
        db.flush()

        stage_attempt = StageAttempt(
            session_id=session.id,
            user_id=user.id,
            course_id=course_id,
            content_version_id=content_version_id,
            course_path_binding_id=binding.id,
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            question_source_ids=question_source_ids,
            attempt_number=1,
            random_seed=1,
        )
        db.add(stage_attempt)
        db.flush()

        for idx, question_source_id in enumerate(question_source_ids):
            correct = idx % 2 == 0
            db.add(
                _single_attempt(
                    session_id=session.id,
                    user_id=user.id,
                    course_id=course_id,
                    content_version_id=content_version_id,
                    stage_attempt_id=stage_attempt.id,
                    question_source_id=question_source_id,
                    client_event_id=f"ns-eval-{question_source_id}",
                    score=1.0 if correct else 0.0,
                    correct=correct,
                )
            )
        db.flush()
        return str(session.id), str(stage_attempt.id), str(user.id)


def _evaluate(client: Any, session_id: str, stage_attempt_id: str) -> Any:
    return client.post(
        "/api/v1/stages/evaluate",
        json={"session_id": session_id, "stage_attempt_id": stage_attempt_id},
    )


def test_eval_path_scoring_context_queries_are_batched(
    database: Database,
    seeded_ids: dict[str, str],
    client: Any,
) -> None:
    """N+1 守门: 评估路径对每个 attempt 调 _question_scoring_context,
    其中 questions / question_governance / question_knowledge_points 三表
    必须各只查一次(批量 IN), 而不是按 attempt 数逐条查询。
    """
    session_id, stage_attempt_id, _user_id = _seed_stage(
        database, seeded_ids, question_source_ids=THREE_QUESTIONS
    )

    counts: dict[str, int] = {"questions": 0, "governance": 0, "mapping": 0}

    def _counter(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if not statement.lstrip().upper().startswith("SELECT"):
            return
        if "FROM questions" in statement:
            counts["questions"] += 1
        if "FROM question_governance" in statement:
            counts["governance"] += 1
        if "FROM question_knowledge_points" in statement:
            counts["mapping"] += 1

    event.listen(database.engine, "before_cursor_execute", _counter)
    try:
        response = _evaluate(client, session_id, stage_attempt_id)
    finally:
        event.remove(database.engine, "before_cursor_execute", _counter)

    assert response.status_code == 200, response.text
    # 3 题 -> 修复前每题各 3 次(逐条); 批量化后各 1 次。
    assert counts["questions"] == 1, (
        f"questions 表查询应按批量(1 次), 实际 {counts['questions']} 次"
    )
    assert counts["governance"] == 1, (
        f"question_governance 表查询应按批量(1 次), 实际 {counts['governance']} 次"
    )
    assert counts["mapping"] == 1, (
        f"question_knowledge_points 表查询应按批量(1 次), 实际 {counts['mapping']} 次"
    )


def test_eval_path_missing_question_returns_422(
    database: Database,
    seeded_ids: dict[str, str],
    client: Any,
) -> None:
    """缺 question -> 422, 批量后语义保持。"""
    session_id, stage_attempt_id, _user_id = _seed_stage(
        database, seeded_ids, question_source_ids=["Q-MISSING"]
    )
    response = _evaluate(client, session_id, stage_attempt_id)
    assert response.status_code == 422
    assert response.json()["detail"] == "question does not belong to the session content version"


def test_eval_path_missing_governance_returns_409(
    database: Database,
    seeded_ids: dict[str, str],
    client: Any,
) -> None:
    """缺 governance -> 409 question_governance_missing, 批量后语义保持。"""
    session_id, stage_attempt_id, _user_id = _seed_stage(
        database, seeded_ids, question_source_ids=["Q-MISSING-GOV"]
    )
    # 让 Q-MISSING-GOV 成为一个真实存在的题目, 但删除其 governance。
    content_version_id = seeded_ids["content_version_id"]
    with database.session_factory.begin() as db:
        question = Question(
            content_version_id=content_version_id,
            source_id="Q-MISSING-GOV",
            source_type="fixture",
            chapter="进程管理",
            question_type="single_choice",
            prompt="missing-governance",
            standard_answer="A",
            review_status="approved",
        )
        db.add(question)
        db.flush()
        db.add(
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=db.scalar(
                    select(QuestionKnowledgePoint.knowledge_point_id).where(
                        QuestionKnowledgePoint.question_id
                        == db.scalar(select(Question.id).where(Question.source_id == "Q-0001"))
                    )
                ),
                is_primary=True,
                weight=1.0,
            )
        )
    response = _evaluate(client, session_id, stage_attempt_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "question_governance_missing"


def test_eval_path_missing_mapping_returns_409(
    database: Database,
    seeded_ids: dict[str, str],
    client: Any,
) -> None:
    """缺 mapping -> 409 question_knowledge_mapping_missing, 批量后语义保持。"""
    session_id, stage_attempt_id, _user_id = _seed_stage(
        database, seeded_ids, question_source_ids=["Q-MISSING-MAP"]
    )
    content_version_id = seeded_ids["content_version_id"]
    with database.session_factory.begin() as db:
        question = Question(
            content_version_id=content_version_id,
            source_id="Q-MISSING-MAP",
            source_type="fixture",
            chapter="进程管理",
            question_type="single_choice",
            prompt="missing-mapping",
            standard_answer="A",
            review_status="approved",
        )
        db.add(question)
        db.flush()
        db.add(
            QuestionGovernance(
                content_version_id=content_version_id,
                question_id=question.id,
                standardized_type="single_choice",
                auto_score_eligibility="eligible",
                source_governance_status="approved",
                default_pool_eligible=True,
            )
        )
    response = _evaluate(client, session_id, stage_attempt_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "question_knowledge_mapping_missing"
