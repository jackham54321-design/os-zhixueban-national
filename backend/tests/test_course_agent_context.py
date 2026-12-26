from __future__ import annotations

import json

import pytest

from os_agent_system.modules.learning.school_final_bank import load_school_final_bank
from os_agent_system.modules.qa.course_agent_context import collect_school_context, static_lessons
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage


def test_current_school_lessons_are_readable_and_do_not_export_local_source_paths() -> None:
    bank = load_school_final_bank()
    lessons = static_lessons()
    assert len(lessons) == 39
    for lesson in lessons:
        request = AgentAsk(
            page=AgentPage(
                course_id=bank.course_id,
                path_type="final_review",
                school_topic=lesson["key"],
            ),
            message="解释当前知识点",
        )
        result = collect_school_context(request, bank=bank)
        assert result.evidence, lesson["key"]
        assert lesson["title"] in result.topics
        text = json.dumps([item.model_dump() for item in result.evidence], ensure_ascii=False)
        assert "/Users/" not in text
        assert "file://" not in text
        assert all(item.url.startswith("/learn/final/") for item in result.evidence)


def test_bank_answer_is_only_added_for_explicit_full_explanation() -> None:
    bank = load_school_final_bank()
    question = bank.questions[0]
    page = AgentPage(
        course_id=bank.course_id, path_type="final_review", school_question_id=question.id
    )
    hints = collect_school_context(AgentAsk(page=page, message="给我提示"), bank=bank)
    full = collect_school_context(
        AgentAsk(page=page, message="完整解析", explanation="full"), bank=bank
    )
    assert not any(
        item.label in {"教师答案记录", "依据教师资料整理的参考解"} for item in hints.evidence
    )
    assert any(question.answer in item.text for item in full.evidence)
    assert hints.evidence[0].label == "本校原题 · " + question.id


def test_unknown_current_topic_does_not_fall_back_to_a_different_lesson() -> None:
    bank = load_school_final_bank()
    with pytest.raises(ValueError, match="school_topic_not_found"):
        collect_school_context(
            AgentAsk(
                page=AgentPage(
                    course_id=bank.course_id,
                    path_type="final_review",
                    school_topic="problem:old-pool",
                ),
                message="银行家算法",
            ),
            bank=bank,
        )
