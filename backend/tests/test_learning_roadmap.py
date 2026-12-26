from __future__ import annotations

import pytest

from os_agent_system.modules.learning.roadmap import (
    RoadmapBuildError,
    RoadmapPointInput,
    RoadmapRelationInput,
    build_stage_roadmap,
)


def point(
    source_id: str,
    position: int,
    unit: str | None = "进程基础",
    *,
    name: str | None = None,
    node_type: str = "知识点",
) -> RoadmapPointInput:
    return RoadmapPointInput(
        source_id=source_id,
        name=name or source_id,
        chapter="进程的描述与控制",
        learning_unit=unit,
        node_type=node_type,
        position=position,
    )


def relation(
    source_id: str,
    from_source_id: str,
    to_source_id: str,
    relation_type: str,
) -> RoadmapRelationInput:
    return RoadmapRelationInput(
        source_id=source_id,
        from_source_id=from_source_id,
        to_source_id=to_source_id,
        relation_type=relation_type,
    )


def test_formal_edges_win_and_position_breaks_ties() -> None:
    points = [
        point("KP-B", position=2, unit="同步"),
        point("KP-A", position=1, unit="同步"),
        point("KP-C", position=3, unit="同步"),
    ]
    relations = [relation("R-1", "KP-C", "KP-A", "前置于")]

    roadmap = build_stage_roadmap(points, relations)

    assert roadmap.ordered_source_ids == ("KP-B", "KP-C", "KP-A")
    assert [edge.kind for edge in roadmap.edges if edge.source_id == "R-1"] == [
        "formal"
    ]
    assert not any(
        edge.kind == "recommended"
        and edge.from_source_id == "KP-C"
        and edge.to_source_id == "KP-A"
        for edge in roadmap.edges
    )


def test_confusable_relation_never_changes_main_order() -> None:
    points = [point("KP-A", 1), point("KP-B", 2)]

    roadmap = build_stage_roadmap(
        points,
        [relation("R-C", "KP-B", "KP-A", "易混淆")],
    )

    assert roadmap.ordered_source_ids == ("KP-A", "KP-B")
    assert roadmap.edges[-1].kind == "confusable"


def test_unordered_adjacent_points_receive_recommended_edges() -> None:
    roadmap = build_stage_roadmap(
        [point("KP-A", 1), point("KP-B", 2), point("KP-C", 3)],
        [],
    )

    assert [
        (edge.from_source_id, edge.to_source_id, edge.kind)
        for edge in roadmap.edges
    ] == [
        ("KP-A", "KP-B", "recommended"),
        ("KP-B", "KP-C", "recommended"),
    ]


def test_explicit_recommended_edge_replaces_synthetic_adjacent_edge() -> None:
    roadmap = build_stage_roadmap(
        [point("KP-A", 1), point("KP-B", 2)],
        [relation("R-AB", "KP-A", "KP-B", "recommended")],
    )

    assert [
        (edge.source_id, edge.from_source_id, edge.to_source_id, edge.kind)
        for edge in roadmap.edges
    ] == [("R-AB", "KP-A", "KP-B", "recommended")]


def test_duplicate_explicit_recommended_edges_keep_one_deterministic_source() -> None:
    roadmap = build_stage_roadmap(
        [point("KP-A", 1), point("KP-B", 2)],
        [
            relation("R-Z", "KP-A", "KP-B", "recommended"),
            relation("R-A", "KP-A", "KP-B", "recommended"),
        ],
    )

    assert [
        (edge.source_id, edge.from_source_id, edge.to_source_id, edge.kind)
        for edge in roadmap.edges
    ] == [("R-A", "KP-A", "KP-B", "recommended")]


def test_formal_cycle_fails_closed() -> None:
    with pytest.raises(RoadmapBuildError, match="formal_relation_cycle"):
        build_stage_roadmap(
            [point("KP-A", 1), point("KP-B", 2)],
            [
                relation("R-1", "KP-A", "KP-B", "学习先于"),
                relation("R-2", "KP-B", "KP-A", "前置于"),
            ],
        )


def test_same_facts_always_produce_the_same_unique_main_route() -> None:
    points = [point("KP-C", 3), point("KP-A", 1), point("KP-B", 2)]
    relations = [relation("R-1", "KP-A", "KP-C", "学习先于")]

    first = build_stage_roadmap(points, relations)
    second = build_stage_roadmap(list(reversed(points)), list(reversed(relations)))

    assert first == second
    assert len(first.ordered_source_ids) == len(set(first.ordered_source_ids)) == 3
    assert set(first.ordered_source_ids) == {"KP-A", "KP-B", "KP-C"}


def test_contains_relation_names_a_segment_without_becoming_a_formal_edge() -> None:
    points = [
        point(
            "KP-TOPIC",
            1,
            name="进程状态",
            node_type="章节主题",
        ),
        point("KP-A", 2),
        point("KP-B", 3),
    ]
    relations = [
        relation("R-C1", "KP-TOPIC", "KP-A", "包含"),
        relation("R-C2", "KP-TOPIC", "KP-B", "包含"),
    ]

    roadmap = build_stage_roadmap(points, relations)

    assert len(roadmap.segments) == 1
    assert roadmap.segments[0].title == "进程状态"
    assert tuple(point.source_id for point in roadmap.segments[0].points) == (
        "KP-TOPIC",
        "KP-A",
        "KP-B",
    )
    assert [edge.kind for edge in roadmap.edges if edge.source_id.startswith("R-")] == [
        "contains",
        "contains",
    ]


def test_repeated_segment_titles_stay_as_separate_contiguous_segments() -> None:
    roadmap = build_stage_roadmap(
        [
            point("KP-A", 1, unit="主题甲"),
            point("KP-B", 2, unit="主题乙"),
            point("KP-C", 3, unit="主题甲"),
        ],
        [relation("R-BC", "KP-B", "KP-C", "前置于")],
    )

    assert roadmap.ordered_source_ids == ("KP-A", "KP-B", "KP-C")
    assert tuple(segment.key for segment in roadmap.segments) == (
        "segment-1",
        "segment-2",
        "segment-3",
    )
    assert tuple(segment.title for segment in roadmap.segments) == (
        "主题甲",
        "主题乙",
        "主题甲",
    )


def test_duplicate_points_and_outside_relations_fail_closed() -> None:
    with pytest.raises(RoadmapBuildError, match="duplicate_point_source_id"):
        build_stage_roadmap([point("KP-A", 1), point("KP-A", 2)], [])

    with pytest.raises(RoadmapBuildError, match="relation_endpoint_outside_stage"):
        build_stage_roadmap(
            [point("KP-A", 1)],
            [relation("R-OUT", "KP-A", "KP-OUT", "前置于")],
        )
