# Chinese punctuation below is intentional test input.
# ruff: noqa: RUF001
from __future__ import annotations

from dataclasses import replace

import pytest

from os_agent_system.modules.qa.course_agent_graph import (
    GraphEdge,
    GraphNode,
    KnowledgeGraph,
    expand_graph_selection,
    graph_snapshot,
    restore_graph_selection,
    verify_graph_selection,
)
from os_agent_system.modules.qa.course_agent_retrieval import PreparedSelection, RetrievalDocument


def documents(g: KnowledgeGraph) -> list[RetrievalDocument]:
    return [RetrievalDocument(node.key, node.title) for node in g.nodes]


def graph() -> KnowledgeGraph:
    return KnowledgeGraph(
        tuple(
            GraphNode(key, title)
            for key, title in [
                ("a", "进程"),
                ("b", "同步"),
                ("c", "信号量"),
                ("d", "调度"),
                ("e", "互斥"),
                ("noise", "无关词条"),
            ]
        ),
        (
            GraphEdge("ab", "a", "b", "prerequisite", "curriculum:ab"),
            GraphEdge("bc", "b", "c", "prerequisite", "curriculum:bc"),
            GraphEdge("cd", "c", "d", "recommended_before", "curriculum:cd"),
            GraphEdge("be", "b", "e", "contrasts_with", "curriculum:be"),
        ),
    )


def selected(*keys: str) -> PreparedSelection:
    return PreparedSelection("a" * 64, "b" * 64, keys)


def test_two_hop_path_preserves_strongest_sources_and_has_a_verifiable_provenance() -> None:
    g = graph()
    query = "信号量和进程有什么关系？"
    result = expand_graph_selection(
        selected("c", "noise", "d"), g, query, limit=3, documents=documents(g)
    )
    assert result.keys == ("c", "noise", "a")
    assert result.graph_paths == (("c", "bc", "b", "ab", "a"),)
    verify_graph_selection(result, g, query)
    assert restore_graph_selection(selected(*result.keys), graph_snapshot(result)) == result


def test_prerequisite_direction_is_not_reversed_and_comparison_is_not_a_dependency() -> None:
    result = expand_graph_selection(
        selected("b"), graph(), "先学哪些前置知识？", limit=3, documents=documents(graph())
    )
    assert result.keys == ("b", "a")
    assert "c" not in result.keys and "e" not in result.keys


def test_comparison_uses_only_an_existing_relation() -> None:
    result = expand_graph_selection(
        selected("b"), graph(), "同步和互斥有什么区别？", limit=3, documents=documents(graph())
    )
    assert result.keys == ("b", "e")
    assert result.graph_paths == (("b", "be", "e"),)


@pytest.mark.parametrize(
    "keys,query,limit",
    [
        (("c", "b", "noise"), "解释一下信号量", 3),
        ((), "不在课程内的两件事有什么关系？", 3),
        (("b",), "先学什么前置知识？", 1),
    ],
)
def test_ordinary_queries_no_hits_and_single_source_budgets_stay_unchanged(
    keys, query, limit
) -> None:
    result = expand_graph_selection(
        selected(*keys), graph(), query, limit=limit, documents=documents(graph())
    )
    assert result.keys == keys and result.graph_paths == ()


def test_best_neighbor_already_present_does_not_add_a_weaker_neighbor() -> None:
    result = expand_graph_selection(
        selected("c", "a"), graph(), "信号量和进程的关系", limit=3, documents=documents(graph())
    )
    assert result.keys == ("c", "a")


def test_three_hop_target_is_not_returned_and_cycles_terminate() -> None:
    g = graph()
    cyclic = replace(g, edges=(*g.edges, GraphEdge("da", "d", "a", "prerequisite", "source:da")))
    result = expand_graph_selection(
        selected("d"), g, "进程是前置知识吗？", limit=3, documents=documents(g)
    )
    assert "a" not in result.keys
    cycle_result = expand_graph_selection(
        selected("d"), cyclic, "有哪些前置知识？", limit=3, documents=documents(cyclic)
    )
    assert len(cycle_result.keys) <= 3
    verify_graph_selection(cycle_result, cyclic, "有哪些前置知识？")


def test_source_change_invalidates_even_when_nodes_and_selected_text_are_unchanged() -> None:
    g = graph()
    prepared = expand_graph_selection(
        selected("c"), g, "先学哪些前置知识？", limit=3, documents=documents(g)
    )
    revoked = replace(g, edges=tuple(edge for edge in g.edges if edge.key != "bc"))
    with pytest.raises(ValueError, match="graph_changed"):
        verify_graph_selection(prepared, revoked, "先学哪些前置知识？")


def test_graph_fingerprint_is_order_independent_and_binds_relation_kind_and_provenance() -> None:
    g = graph()
    assert (
        g.fingerprint
        == KnowledgeGraph(tuple(reversed(g.nodes)), tuple(reversed(g.edges))).fingerprint
    )
    assert (
        g.fingerprint
        != replace(
            g, edges=(replace(g.edges[0], kind="recommended_before"), *g.edges[1:])
        ).fingerprint
    )
    assert (
        g.fingerprint
        != replace(
            g, edges=(replace(g.edges[0], provenance="another-version:ab"), *g.edges[1:])
        ).fingerprint
    )


@pytest.mark.parametrize(
    "edge",
    [
        GraphEdge("x", "a", "outside", "prerequisite", "source:x"),
        GraphEdge("x", "a", "a", "prerequisite", "source:x"),
        GraphEdge("x", "a", "b", "inferred_causation", "source:x"),
        GraphEdge("x", "a", "b", "prerequisite", ""),
    ],
)
def test_invalid_graph_edges_fail_closed(edge) -> None:
    with pytest.raises(ValueError, match="graph_invalid"):
        KnowledgeGraph(graph().nodes, (edge,))


@pytest.mark.parametrize(
    "path",
    [
        ("c", "bc", "a"),
        ("c", "missing", "b"),
        ("c", "bc", "b", "bc", "c"),
        ("c", "bc", "b", "ab", "a", "anything", "noise"),
    ],
)
def test_malformed_or_fabricated_paths_are_rejected(path) -> None:
    proof = replace(
        selected("c", "a", "b"), graph_fingerprint=graph().fingerprint, graph_paths=(path,)
    )
    with pytest.raises(ValueError, match="graph_path_invalid"):
        verify_graph_selection(proof, graph(), "前置知识")


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {},
        {"version": 1},
        {"version": 1, "fingerprint": "a" * 64, "paths": "not-a-list"},
        {"version": 1, "fingerprint": "a" * 64, "paths": [["a", 2, "b"]]},
    ],
)
def test_malformed_stored_graph_proof_is_rejected(value) -> None:
    with pytest.raises(ValueError, match="graph_snapshot_invalid"):
        restore_graph_selection(selected("a"), value)
