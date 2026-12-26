# Chinese punctuation is intentional in student-style test inputs.
# ruff: noqa: RUF001
from __future__ import annotations

import pytest
from test_course_agent_graph_integration import graph_agent as graph_agent
from test_course_agent_service import ask, key
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.modules.qa.course_agent_graph import relation_query_kind


@pytest.mark.parametrize(
    "query",
    [
        "学懂这节课之前需要掌握哪些知识？",
        "学习这部分需要具备什么基础？",
        "理解这个知识点需要哪些基础？",
        "本课要具备哪些基础才能学懂？",
    ],
)
def test_natural_prerequisite_requests_reach_the_existing_approved_path(graph_agent, query):
    service, actor, page, _gateway = graph_agent
    prepared = service._prepare_retrieval(actor, ask(page, query))
    assert prepared.keys == ("KP-01-001",)
    assert prepared.graph_paths == (("KP-01-001", "GRAPH-APPROVED", "KP-01-002"),)


@pytest.mark.parametrize(
    "query",
    [
        "请解释这节课的基础知识。",
        "这道题需要计算多少个页框？",
        "我已经理解基础概念，地址应怎么算？",
        "计算这道分页题的物理地址。",
        "请问进程间通信有哪几种方式？",
    ],
)
def test_natural_prerequisite_recognition_does_not_expand_ordinary_questions(query):
    assert relation_query_kind(query, "beginner") is None


def test_new_phrasings_do_not_expand_the_formal_course_scope():
    query = "学懂这节课之前需要掌握哪些知识？"
    assert relation_query_kind(query, "exam_408") is None
    assert relation_query_kind(query, "final_review") is None


def test_preexisting_review_intent_takes_precedence_for_historical_snapshots():
    query = "学习这部分需要具备什么基础？回看关联哪一页？"
    assert relation_query_kind(query, "beginner") == "review"


def test_natural_request_keeps_source_snapshot_replayable(graph_agent):
    service, actor, page, _gateway = graph_agent
    request = ask(page, "学懂这节课之前需要掌握哪些知识？")
    identifier = key()
    result = service.answer(actor, request, identifier)
    assert result["citations"]
    assert service.answer(actor, request, identifier) == result
