# Chinese punctuation below is intentional test input.
# ruff: noqa: RUF001
from dataclasses import replace

import pytest

from os_agent_system.modules.learning.school_final_bank import load_school_final_bank
from os_agent_system.modules.qa.course_agent_context import (
    collect_school_context,
    school_search_candidates,
)
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage
from os_agent_system.modules.qa.course_agent_graph import (
    GraphEdge,
    GraphNode,
    KnowledgeGraph,
    expand_graph_selection,
    load_school_graph,
    verify_graph_selection,
)
from os_agent_system.modules.qa.course_agent_retrieval import (
    BM25Index,
    PreparedSelection,
    RetrievalDocument,
)


def test_known_banker_relation_cannot_displace_prevention_and_avoidance_evidence() -> None:
    documents = school_search_candidates()
    graph = load_school_graph(documents)
    graph = replace(
        graph,
        edges=(*graph.edges, GraphEdge(
            "DIAGNOSTIC-ONLY", "problem:banker", "essential:deadlock-basics", "review_link",
            "diagnostic-only:not-written-to-course-data",
        )),
    )
    query = (
        "银行家算法与资源有序分配有什么区别？分别属于哪类死锁处理方法？"
        "请说明两者起作用的环节。"
    )
    baseline = PreparedSelection(
        "a" * 64, "b" * 64, ("problem:banker", "essential:deadlock-handling")
    )
    candidate = expand_graph_selection(baseline, graph, query, limit=2, documents=documents)
    assert candidate.keys == baseline.keys
    assert candidate.graph_paths == ()
    verify_graph_selection(candidate, graph, query)
    bank = load_school_final_bank()
    request = AgentAsk(page=AgentPage(course_id=bank.course_id, path_type="final_review",
                                     school_topic="problem:banker"), message=query)
    old = collect_school_context(request, bank=bank, selected_keys=baseline.keys)
    new = collect_school_context(request, bank=bank, selected_keys=candidate.keys)
    assert new == old
    assert any("资源有序分配" in item.text for item in new.evidence)
    assert any("银行家算法" in item.text and "避免" in item.text for item in new.evidence)


@pytest.mark.parametrize(
    "incumbent_text,target_text,expected",
    [
        ("磁盘队列响应时间", "磁盘队列响应时间", ("current", "incumbent")),
        ("完全没有相关字词", "完全没有相关字词", ("current", "incumbent")),
        ("无关内容", "磁盘队列响应时间", ("current", "target")),
    ],
)
def test_replacement_requires_strict_original_text_relevance(
    incumbent_text, target_text, expected
) -> None:
    graph = KnowledgeGraph(
        (GraphNode("current", "当前页"), GraphNode("incumbent", "原文甲"),
         GraphNode("target", "原文乙")),
        (GraphEdge("link", "current", "target", "review_link", "fixture:link"),),
    )
    docs = [RetrievalDocument("current", "当前页"),
            RetrievalDocument("incumbent", incumbent_text),
            RetrievalDocument("target", target_text)]
    base = PreparedSelection("a" * 64, "b" * 64, ("current", "incumbent"))
    result = expand_graph_selection(base, graph, "磁盘队列与响应时间的关系？",
                                    limit=2, documents=docs)
    assert result.keys == expected
    verify_graph_selection(result, graph, "磁盘队列与响应时间的关系？")


def test_named_incumbent_is_not_displaced_by_unnamed_neighbor_with_more_word_overlap() -> None:
    graph = KnowledgeGraph(
        (GraphNode("a", "当前页"), GraphNode("b", "FIFO"), GraphNode("c", "邻居")),
        (GraphEdge("ac", "a", "c", "review_link", "fixture:ac"),),
    )
    docs = [RetrievalDocument("a", "当前页"), RetrievalDocument("b", "FIFO"),
            RetrievalDocument("c", "页框与缺页次数的关系变化对比")]
    query = "FIFO与页框、缺页次数的关系怎么对比？"
    scores = BM25Index(docs).scores(query)
    assert scores["c"] > scores["b"]
    result = expand_graph_selection(PreparedSelection("a" * 64, "b" * 64, ("a", "b")),
                                    graph, query, limit=2, documents=docs)
    assert result.keys == ("a", "b")


def test_graph_cannot_score_documents_outside_its_exact_scope() -> None:
    graph = KnowledgeGraph((GraphNode("a", "当前页"),), ())
    with pytest.raises(ValueError, match="graph_selection_invalid"):
        expand_graph_selection(PreparedSelection("a" * 64, "b" * 64, ("a",)),
                               graph, "前置知识", limit=2,
                               documents=[RetrievalDocument("outside", "当前页")])
