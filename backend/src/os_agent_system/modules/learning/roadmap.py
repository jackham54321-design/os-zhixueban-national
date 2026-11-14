from __future__ import annotations

import heapq
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

RoadmapEdgeKind = Literal["formal", "recommended", "contains", "confusable"]
SegmentKey = tuple[str, str]

FORMAL_RELATION_TYPES = frozenset(
    {"前置于", "学习先于", "formal", "recommended"}
)
SUPPORTED_RELATION_TYPES = FORMAL_RELATION_TYPES | {"包含", "易混淆"}


@dataclass(frozen=True)
class RoadmapPointInput:
    source_id: str
    name: str
    chapter: str
    learning_unit: str | None
    node_type: str
    position: int


@dataclass(frozen=True)
class RoadmapRelationInput:
    source_id: str
    from_source_id: str
    to_source_id: str
    relation_type: str


@dataclass(frozen=True)
class RoadmapPoint:
    source_id: str
    name: str
    chapter: str
    learning_unit: str | None
    position: int


@dataclass(frozen=True)
class RoadmapSegment:
    key: str
    title: str
    points: tuple[RoadmapPoint, ...]


@dataclass(frozen=True)
class RoadmapEdge:
    source_id: str
    from_source_id: str
    to_source_id: str
    kind: RoadmapEdgeKind


@dataclass(frozen=True)
class StageRoadmap:
    algorithm_version: str
    ordered_source_ids: tuple[str, ...]
    segments: tuple[RoadmapSegment, ...]
    edges: tuple[RoadmapEdge, ...]


class RoadmapBuildError(ValueError):
    code: str

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _edge_kind(relation_type: str) -> RoadmapEdgeKind:
    if relation_type in {"前置于", "学习先于", "formal"}:
        return "formal"
    if relation_type == "recommended":
        return "recommended"
    if relation_type == "包含":
        return "contains"
    if relation_type == "易混淆":
        return "confusable"
    raise RoadmapBuildError("unsupported_relation_type")


def _roadmap_point(item: RoadmapPointInput) -> RoadmapPoint:
    return RoadmapPoint(
        source_id=item.source_id,
        name=item.name,
        chapter=item.chapter,
        learning_unit=item.learning_unit,
        position=item.position,
    )


def build_stage_roadmap(
    points: Sequence[RoadmapPointInput],
    relations: Sequence[RoadmapRelationInput],
    *,
    algorithm_version: str = "roadmap-v1",
) -> StageRoadmap:
    point_by_id: dict[str, RoadmapPointInput] = {}
    for point_input in points:
        if point_input.source_id in point_by_id:
            raise RoadmapBuildError("duplicate_point_source_id")
        point_by_id[point_input.source_id] = point_input

    relation_by_id: dict[str, RoadmapRelationInput] = {}
    for relation_input in relations:
        if relation_input.source_id in relation_by_id:
            raise RoadmapBuildError("duplicate_relation_source_id")
        if (
            relation_input.from_source_id not in point_by_id
            or relation_input.to_source_id not in point_by_id
        ):
            raise RoadmapBuildError("relation_endpoint_outside_stage")
        if relation_input.relation_type not in SUPPORTED_RELATION_TYPES:
            raise RoadmapBuildError("unsupported_relation_type")
        relation_by_id[relation_input.source_id] = relation_input

    ordered_relations = sorted(
        relation_by_id.values(), key=lambda relation_input: relation_input.source_id
    )
    contains_relations = [
        relation_input
        for relation_input in ordered_relations
        if relation_input.relation_type == "包含"
    ]

    component_parent = {source_id: source_id for source_id in point_by_id}

    def find(source_id: str) -> str:
        root = source_id
        while component_parent[root] != root:
            root = component_parent[root]
        while component_parent[source_id] != source_id:
            next_source_id = component_parent[source_id]
            component_parent[source_id] = root
            source_id = next_source_id
        return root

    def union(left_id: str, right_id: str) -> None:
        left_root = find(left_id)
        right_root = find(right_id)
        if left_root == right_root:
            return
        first_root, second_root = sorted((left_root, right_root))
        component_parent[second_root] = first_root

    contains_participants: set[str] = set()
    for relation_input in contains_relations:
        contains_participants.update(
            (relation_input.from_source_id, relation_input.to_source_id)
        )
        union(relation_input.from_source_id, relation_input.to_source_id)

    contains_parents: dict[str, set[str]] = defaultdict(set)
    for relation_input in contains_relations:
        contains_parents[find(relation_input.from_source_id)].add(
            relation_input.from_source_id
        )

    group_key_by_id: dict[str, SegmentKey] = {}
    group_members: dict[SegmentKey, list[str]] = defaultdict(list)
    for source_id, point_input in point_by_id.items():
        if source_id in contains_participants:
            group_key = ("contains", find(source_id))
        else:
            group_key = ("unit", point_input.learning_unit or point_input.chapter)
        group_key_by_id[source_id] = group_key
        group_members[group_key].append(source_id)

    group_title: dict[SegmentKey, str] = {}
    group_rank: dict[SegmentKey, int] = {}
    for group_key, member_ids in group_members.items():
        group_rank[group_key] = min(point_by_id[source_id].position for source_id in member_ids)
        if group_key[0] == "contains":
            parent_ids = contains_parents[group_key[1]]
            title_source_id = min(
                parent_ids,
                key=lambda source_id: (
                    point_by_id[source_id].position,
                    point_by_id[source_id].source_id,
                ),
            )
            title_source = point_by_id[title_source_id]
            group_title[group_key] = (
                title_source.name
                or title_source.learning_unit
                or title_source.chapter
            )
        else:
            group_title[group_key] = group_key[1]

    segment_rank = {
        source_id: group_rank[group_key]
        for source_id, group_key in group_key_by_id.items()
    }
    formal_targets: dict[str, set[str]] = {
        source_id: set() for source_id in point_by_id
    }
    indegree = {source_id: 0 for source_id in point_by_id}
    explicit_learning_pairs: set[tuple[str, str]] = set()
    emitted_edge_keys: set[tuple[str, str, RoadmapEdgeKind]] = set()
    structural_edges: list[RoadmapEdge] = []
    side_edges: list[RoadmapEdge] = []

    for relation_input in ordered_relations:
        kind = _edge_kind(relation_input.relation_type)
        edge = RoadmapEdge(
            source_id=relation_input.source_id,
            from_source_id=relation_input.from_source_id,
            to_source_id=relation_input.to_source_id,
            kind=kind,
        )
        edge_key = (
            relation_input.from_source_id,
            relation_input.to_source_id,
            kind,
        )
        if kind == "formal":
            pair = (relation_input.from_source_id, relation_input.to_source_id)
            if (
                relation_input.to_source_id
                not in formal_targets[relation_input.from_source_id]
            ):
                formal_targets[relation_input.from_source_id].add(
                    relation_input.to_source_id
                )
                indegree[relation_input.to_source_id] += 1
            explicit_learning_pairs.add(pair)
            if edge_key not in emitted_edge_keys:
                emitted_edge_keys.add(edge_key)
                structural_edges.append(edge)
        elif kind == "contains":
            if edge_key not in emitted_edge_keys:
                emitted_edge_keys.add(edge_key)
                structural_edges.append(edge)
        else:
            if kind == "recommended":
                explicit_learning_pairs.add(
                    (relation_input.from_source_id, relation_input.to_source_id)
                )
            if edge_key not in emitted_edge_keys:
                emitted_edge_keys.add(edge_key)
                side_edges.append(edge)

    ready: list[tuple[int, int, str]] = []
    for source_id, degree in indegree.items():
        if degree == 0:
            ready_point = point_by_id[source_id]
            heapq.heappush(
                ready,
                (
                    segment_rank[source_id],
                    ready_point.position,
                    ready_point.source_id,
                ),
            )

    ordered_ids: list[str] = []
    while ready:
        _, _, source_id = heapq.heappop(ready)
        ordered_ids.append(source_id)
        for target_id in sorted(formal_targets[source_id]):
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                target = point_by_id[target_id]
                heapq.heappush(
                    ready,
                    (segment_rank[target_id], target.position, target.source_id),
                )

    if len(ordered_ids) != len(point_by_id):
        raise RoadmapBuildError("formal_relation_cycle")

    segment_chunks: list[tuple[SegmentKey, list[str]]] = []
    for source_id in ordered_ids:
        group_key = group_key_by_id[source_id]
        if not segment_chunks or segment_chunks[-1][0] != group_key:
            segment_chunks.append((group_key, []))
        segment_chunks[-1][1].append(source_id)

    segments = tuple(
        RoadmapSegment(
            key=f"segment-{index}",
            title=group_title[group_key],
            points=tuple(_roadmap_point(point_by_id[source_id]) for source_id in source_ids),
        )
        for index, (group_key, source_ids) in enumerate(segment_chunks, start=1)
    )

    recommended_edges = [
        RoadmapEdge(
            source_id=f"recommended:{from_source_id}:{to_source_id}",
            from_source_id=from_source_id,
            to_source_id=to_source_id,
            kind="recommended",
        )
        for from_source_id, to_source_id in pairwise(ordered_ids)
        if (from_source_id, to_source_id) not in explicit_learning_pairs
    ]

    return StageRoadmap(
        algorithm_version=algorithm_version,
        ordered_source_ids=tuple(ordered_ids),
        segments=segments,
        edges=tuple([*structural_edges, *recommended_edges, *side_edges]),
    )
