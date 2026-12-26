# Chinese punctuation is intentional in these course fixtures.
# ruff: noqa: RUF001
from dataclasses import replace

import pytest

from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_contract import (
    AgentCandidate,
    AgentEvidence,
    AgentPage,
    AgentParagraph,
    AgentResource,
)
from os_agent_system.modules.qa.course_agent_graph import (
    GraphEdge,
    GraphNode,
    KnowledgeGraph,
    add_relation_evidence,
    prepare_relation_selection,
    relation_snapshot,
    resolve_relation_resource_labels,
    restore_relation_selection,
    verify_relation_selection,
)
from os_agent_system.modules.qa.course_agent_retrieval import PreparedSelection


def curriculum():
    return KnowledgeGraph(
        tuple(
            GraphNode(key, title)
            for key, title in [("a", "进程"), ("b", "互斥"), ("c", "信号量"), ("d", "另一直接依据")]
        ),
        (
            GraphEdge("ab", "a", "b", "recommended_before", "approved:ab"),
            GraphEdge("bc", "b", "c", "prerequisite", "approved:bc"),
        ),
    )


def prepared():
    return PreparedSelection("a" * 64, "b" * 64, ("c", "d"))


def choose():
    return prepare_relation_selection(
        prepared(), curriculum(), "先学哪些前置知识？", current="c", path_type="beginner"
    )


def test_original_sources_never_displaced_even_for_unselected_prerequisites():
    result = choose()
    assert result.keys == prepared().keys
    assert result.graph_paths == (("c", "bc", "b", "ab", "a"),)
    verify_relation_selection(
        result, curriculum(), "先学哪些前置知识？", current="c", path_type="beginner"
    )
    assert restore_relation_selection(prepared(), relation_snapshot(result)) == result


@pytest.mark.parametrize(
    "path_type,query,current",
    [
        ("exam_408", "先学哪些前置知识？", "c"),
        ("beginner", "计算可用资源数", "c"),
        ("beginner", "先学哪些前置知识？", None),
        ("final_review", "先学哪些前置知识？", "c"),
    ],
)
def test_unaccepted_routes_ordinary_questions_and_unanchored_requests_stay_identical(
    path_type, query, current
):
    original = prepared()
    assert (
        prepare_relation_selection(
            original, curriculum(), query, current=current, path_type=path_type
        )
        == original
    )


def test_no_semantic_hits_are_not_filled_with_a_graph_guess():
    original = replace(prepared(), keys=())
    assert (
        prepare_relation_selection(
            original, curriculum(), "先学什么？", current="c", path_type="beginner"
        )
        == original
    )


def test_source_kind_or_selection_tampering_is_rejected():
    result = choose()
    changed = replace(
        curriculum(),
        edges=(replace(curriculum().edges[0], kind="prerequisite"), curriculum().edges[1]),
    )
    with pytest.raises(ValueError):
        verify_relation_selection(result, changed, "先学什么？", current="c", path_type="beginner")
    with pytest.raises(ValueError):
        verify_relation_selection(
            replace(result, graph_paths=(("c", "bc", "b"),)),
            curriculum(),
            "先学什么？",
            current="c",
            path_type="beginner",
        )


@pytest.mark.parametrize("value", [True, 1, "2", [], {}])
def test_relation_metadata_version_is_strict(value):
    snapshot = relation_snapshot(choose())
    snapshot["version"] = value
    with pytest.raises(ValueError):
        restore_relation_selection(prepared(), snapshot)


def test_review_links_keep_their_type_and_deduplicate_only_the_same_target():
    g = replace(
        curriculum(),
        edges=(
            GraphEdge("ca", "c", "a", "review_link", "author:1"),
            GraphEdge("ca2", "c", "a", "review_link", "author:2"),
        ),
    )
    result = prepare_relation_selection(
        prepared(), g, "按课程回看安排关联哪一页？", current="c", path_type="final_review"
    )
    assert result.keys == prepared().keys and result.graph_paths == (("c", "ca", "a"),)


def test_display_resource_ids_resolve_without_changing_citations_or_links():
    original = AgentCandidate(
        schema_version="course-agent-v1",
        paragraphs=[
            AgentParagraph(
                kind="supplement", text="先回看 L07，再回来。X_L07 不替换。", evidence_ids=[]
            )
        ],
        resource_ids=["L07"],
        suggestions=["回看L07确认前置知识"],
    )
    resources = [AgentResource(id="L07", title="同步与互斥", url="/learn/points/a", kind="lesson")]
    updated, changed = resolve_relation_resource_labels(original, resources, [])
    assert changed and "《同步与互斥》" in updated.paragraphs[0].text
    assert "X_L07" in updated.paragraphs[0].text
    assert (
        updated.resource_ids == original.resource_ids and updated.paragraphs[0].evidence_ids == []
    )
    assert original.suggestions == ["回看L07确认前置知识"] and resources[0].url == "/learn/points/a"


def test_display_substitution_cannot_bypass_code_citation_guard():
    original = AgentCandidate(
        schema_version="course-agent-v1",
        paragraphs=[AgentParagraph(kind="course", text="回看L01。", evidence_ids=["E001"])],
        resource_ids=["L01"],
        suggestions=[],
    )
    evidence = [
        AgentEvidence(
            id="E001",
            label="课序",
            text="本课程提供一个回看入口",
            source="课程",
            url="/learn",
            version="v1",
        )
    ]
    resource = AgentResource(id="L01", title="unbacked_api()", url="/learn/points/a", kind="lesson")
    updated, changed = resolve_relation_resource_labels(original, [resource], evidence)
    assert not changed and updated == original


def test_full_evidence_budget_never_drops_original_material():
    # Use the actual authored final-review graph so URL/source construction is real.
    from os_agent_system.modules.qa.course_agent_context import school_search_candidates
    from os_agent_system.modules.qa.course_agent_graph import load_school_graph

    g = load_school_graph(school_search_candidates())
    original = PreparedSelection("a" * 64, "b" * 64, ("essential:deadlock-handling",))
    selected = prepare_relation_selection(
        original, g, "按本课回看安排先看哪里？", current=original.keys[0], path_type="final_review"
    )
    context = AgentContext()
    context.add("原文", "字" * 24000, "课程", "/learn", "v1")
    before = list(context.evidence)
    add_relation_evidence(
        context,
        selected,
        g,
        page=AgentPage(course_id="course", path_type="final_review", school_topic=original.keys[0]),
        candidates=None,
        version_label="v1",
    )
    assert context.evidence == before and len(context.evidence[0].text) == 24000
    assert len(context.resources) <= 12
