# ruff: noqa: RUF001
from __future__ import annotations

import pytest
from fastapi import HTTPException

from os_agent_system.modules.content.models import Question, QuestionGovernance
from os_agent_system.modules.learning.api import _score_server_side


def _question(*, question_type: str, answer: str) -> Question:
    return Question(
        content_version_id="version",
        source_id="WD408-Q-TEST",
        source_type="王道2026原书习题",
        chapter="测试",
        question_type=question_type,
        prompt="按空格顺序填写选项字母",
        standard_answer=answer,
        review_status="approved",
    )


def _governance() -> QuestionGovernance:
    return QuestionGovernance(
        content_version_id="version",
        question_id="question",
        standardized_type="multi_blank_choice",
        auto_score_eligibility="eligible",
        source_governance_status="approved",
        default_pool_eligible=True,
    )


def test_multi_blank_choice_accepts_equivalent_letter_separators() -> None:
    question = _question(question_type="multi_blank_choice", answer="B、A、C、D")

    assert _score_server_side(question, _governance(), "b, a c / d") == (
        True,
        1.0,
    )
    assert _score_server_side(question, _governance(), "B、C、A、D") == (
        False,
        0.0,
    )


def test_single_choice_keeps_exact_normalized_scoring() -> None:
    question = _question(question_type="single_choice", answer="A")

    assert _score_server_side(question, _governance(), "ａ") == (True, 1.0)


@pytest.mark.parametrize("answer,response", [
    ("F", "错误"), ("T", "正确"), ("×", "F"), ("√", "T"),
    ("错", False), ("对", True), ("False", "否"), ("True", "是"),
    ("0", "错误"), ("1", "正确"), ("Ｆ", " false "),
])
def test_judgment_equivalent_answers(answer, response):
    question = _question(question_type="判断题", answer=answer)
    assert _score_server_side(question, _governance(), response) == (True, 1.0)


@pytest.mark.parametrize("response", ["正确", "T", True, "不确定", "错误但其实正确"])
def test_judgment_does_not_accept_opposite_or_ambiguous_answers(response):
    question = _question(question_type="判断题", answer="F")
    assert _score_server_side(question, _governance(), response) == (False, 0.0)


def test_invalid_judgment_key_fails_closed():
    question = _question(question_type="判断题", answer="不确定")
    with pytest.raises(HTTPException) as error:
        _score_server_side(question, _governance(), "不确定")
    assert error.value.status_code == 409


def test_judgment_aliases_do_not_change_other_question_types():
    for question_type in ("填空题", "single_choice", "选择题"):
        question = _question(question_type=question_type, answer="F")
        question.prompt = "填写____"
        assert _score_server_side(question, _governance(), "错误") == (False, 0.0)
