"""Synthetic question payloads for legacy algorithm tests, never learner content.

Keep imported structural diversity (IDs, mappings, bands, duplicate groups) but
replace *all* prompts, answers, options, provenance and rubrics. Merely relabeling
the Internet-paper rows would falsely claim the real old pool can be reopened.
Only a newly created pytest SQLite database with no attempts is accepted.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import ContentVersion, Question, Rubric
from os_agent_system.modules.learning.models import LearningSession, QuestionAttempt, StageAttempt
from os_agent_system.modules.learning.school_final_sources import school_final_pool_quarantined


def seed_synthetic_final_pool(database: Database, version_id: str, *, tmp_path: Path) -> None:
    assert database.engine.dialect.name == "sqlite"
    database_path = Path(str(database.engine.url.database)).resolve()
    assert database_path.is_relative_to(tmp_path.resolve())
    with database.session_factory.begin() as session:
        for model in (LearningSession, StageAttempt, QuestionAttempt):
            assert session.scalar(select(func.count()).select_from(model)) == 0
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.label = "synthetic-final-algorithm-fixture"
        version.source_workbook = "synthetic-test-only.xlsx"
        version.workbook_sha256 = hashlib.sha256(
            b"synthetic-final-algorithm-fixture-v1"
        ).hexdigest()
        questions = session.scalars(
            select(Question).where(Question.content_version_id == version_id)
        ).all()
        assert questions
        for question in questions:
            question.prompt = f"合成算法测试题 {question.source_id}: 按测试规则作答。"
            if question.question_type == "填空题":
                question.prompt += "请填入合成答案: __。"
            question.options = (
                {"A": "测试正确选项", "B": "测试错误选项", "C": "测试干扰项", "D": "另一干扰项"}
                if question.question_type == "选择题" else None
            )
            question.standard_answer = (
                "A" if question.question_type == "选择题"
                else "正确" if question.question_type == "判断题" else "测试答案"
            )
            question.explanation = "仅用于测试组卷、恢复与评分协议，不是本校教学题。"
            # Preserve the algorithm's source-category balance using its fixture
            # category name; this is explicitly not a school-provenance claim.
            question.source_type = (
                "school_final_eligible" if question.source_type == "本校期末真题"
                else question.source_type
            )
            question.raw_data = {"来源文件": "synthetic-final-algorithm-fixture", "synthetic": True}
        for rubric in session.scalars(
            select(Rubric).where(Rubric.content_version_id == version_id)
        ):
            rubric.scoring_points = "按合成测试答案评分"
            rubric.key_terms = ["测试答案"]
            rubric.unacceptable_errors = []
        session.flush()
        assert not school_final_pool_quarantined(session, version_id)
