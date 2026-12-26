# Chinese punctuation is intentional in source-bound course relationship evidence.
# ruff: noqa: RUF001
"""Source-bound graph retrieval inside an already authorized course snapshot.

The graph is a read-only projection of reviewed curriculum relations and explicit
lesson links. It selects source documents; it never manufactures subject facts,
executes model-generated queries, or grants access to a wider corpus.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from urllib.parse import quote, urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import ContentVersion, KnowledgePoint, KnowledgeRelation
from os_agent_system.modules.qa.course_agent_context import (
    AgentContext,
    static_content_revision,
    static_lessons,
)
from os_agent_system.modules.qa.course_agent_contract import (
    AgentCandidate,
    AgentEvidence,
    AgentPage,
    AgentResource,
    validate_agent_answer,
)
from os_agent_system.modules.qa.course_agent_retrieval import (
    BM25Index,
    PreparedSelection,
    RetrievalDocument,
)

MAX_NODES = 2048
MAX_EDGES = 8192
MAX_HOPS = 2
MAX_VISITED = 64
MAX_NEIGHBORS = 8
RELATION_KINDS = {
    "formal": "prerequisite",
    "前置于": "prerequisite",
    "学习先于": "prerequisite",
    "recommended": "recommended_before",
    "易混淆": "contrasts_with",
}
KINDS = frozenset((*RELATION_KINDS.values(), "review_link"))


@dataclass(frozen=True)
class GraphNode:
    key: str
    title: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class GraphEdge:
    key: str
    source: str
    target: str
    kind: str
    provenance: str


@dataclass(frozen=True)
class KnowledgeGraph:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]

    def __post_init__(self) -> None:
        keys = {node.key for node in self.nodes}
        edge_keys = {edge.key for edge in self.edges}
        if (
            len(keys) != len(self.nodes)
            or "" in keys
            or len(keys) > MAX_NODES
            or len(edge_keys) != len(self.edges)
            or "" in edge_keys
            or len(self.edges) > MAX_EDGES
            or any(
                edge.source not in keys
                or edge.target not in keys
                or edge.source == edge.target
                or edge.kind not in KINDS
                or not edge.provenance
                for edge in self.edges
            )
        ):
            raise ValueError("retrieval_graph_invalid")

    def export(self) -> dict[str, object]:
        return {
            "schema_version": "course-knowledge-graph-v1",
            "nodes": [asdict(node) for node in sorted(self.nodes, key=lambda n: n.key)],
            "edges": [asdict(edge) for edge in sorted(self.edges, key=lambda e: e.key)],
        }

    @property
    def fingerprint(self) -> str:
        data = json.dumps(self.export(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


def load_course_graph(
    session: Session,
    version: ContentVersion,
    candidates: Sequence[tuple[KnowledgePoint, str, RetrievalDocument]],
) -> KnowledgeGraph:
    """Intersect both edge endpoints with the caller's current approved stage scope."""
    points = {point.id: point for point, _, _ in candidates}
    if len(points) > MAX_NODES or len(points) != len(candidates):
        raise ValueError("retrieval_graph_invalid")
    if any(
        point.content_version_id != version.id
        or point.review_status != "approved"
        or document.key != point.source_id
        for point, _, document in candidates
    ):
        raise ValueError("retrieval_graph_scope_invalid")
    nodes = tuple(
        GraphNode(point.source_id, point.name, tuple(point.aliases or ()))
        for point in points.values()
    )
    if not points:
        return KnowledgeGraph(nodes, ())
    relations = session.scalars(
        select(KnowledgeRelation)
        .where(
            KnowledgeRelation.content_version_id == version.id,
            KnowledgeRelation.review_status == "approved",
            KnowledgeRelation.from_knowledge_point_id.in_(points),
            KnowledgeRelation.to_knowledge_point_id.in_(points),
            KnowledgeRelation.relation_type.in_(RELATION_KINDS),
        )
        .order_by(KnowledgeRelation.source_id)
        .limit(MAX_EDGES + 1)
    ).all()
    edges = tuple(
        GraphEdge(
            relation.source_id,
            points[relation.from_knowledge_point_id].source_id,
            points[relation.to_knowledge_point_id].source_id,
            RELATION_KINDS[relation.relation_type],
            f"content-version:{version.id}/knowledge-relation:{relation.source_id}",
        )
        for relation in relations
    )
    return KnowledgeGraph(nodes, edges)


def load_school_graph(documents: Sequence[RetrievalDocument]) -> KnowledgeGraph:
    """Only explicit authored review links; shared sources are not semantic edges."""
    allowed = {doc.key for doc in documents}
    lessons = [lesson for lesson in static_lessons() if lesson["key"] in allowed]
    if len(allowed) != len(documents) or {lesson["key"] for lesson in lessons} != allowed:
        raise ValueError("retrieval_graph_scope_invalid")
    nodes = tuple(GraphNode(lesson["key"], lesson["title"]) for lesson in lessons)
    edges = []
    for lesson in lessons:
        for index, link in enumerate((lesson.get("writing") or {}).get("reviews", [])):
            target = "essential:" + link["topic_id"]
            if target not in allowed or target == lesson["key"]:
                continue
            key = f"{lesson['key']}:review:{index}"
            edges.append(
                GraphEdge(
                    key,
                    lesson["key"],
                    target,
                    "review_link",
                    f"static-lessons:{static_content_revision()}/{key}",
                )
            )
    return KnowledgeGraph(nodes, tuple(edges))


def _intent(query: str) -> str | None:
    if any(word in query for word in ("前置", "先学", "先理解", "预备知识", "基础知识")):
        return "prerequisite"
    if any(word in query for word in ("区别", "区分", "混淆", "对比", "联系", "关联", "关系")):
        return "related"
    return None


def _neighbors(graph: KnowledgeGraph, intent: str) -> dict[str, list[tuple[str, str]]]:
    neighbors: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for edge in graph.edges:
        if edge.kind in {"prerequisite", "recommended_before"}:
            neighbors[edge.target].append((edge.key, edge.source))
            if intent == "related":
                neighbors[edge.source].append((edge.key, edge.target))
        elif edge.kind == "contrasts_with" and intent == "related":
            neighbors[edge.source].append((edge.key, edge.target))
            neighbors[edge.target].append((edge.key, edge.source))
        elif edge.kind == "review_link":
            neighbors[edge.source].append((edge.key, edge.target))
    return {key: sorted(set(values))[:MAX_NEIGHBORS] for key, values in neighbors.items()}


def _mentioned(node: GraphNode, query: str) -> bool:
    names = (node.title, node.title.split("\uff1a", 1)[0], *node.aliases)
    for name in names:
        if len(name) < 2:
            continue
        if re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            if re.search(r"(?<![a-zA-Z0-9_])" + re.escape(name) + r"(?![a-zA-Z0-9_])", query, re.I):
                return True
        elif name.casefold() in query.casefold():
            return True
    return False


def expand_graph_selection(
    prepared: PreparedSelection,
    graph: KnowledgeGraph,
    query: str,
    *,
    limit: int,
    documents: Sequence[RetrievalDocument],
) -> PreparedSelection:
    """Supplement from relations only when they beat the displaced source.

    Ordinary questions and semantic no-hits remain unchanged. Relations are
    routing hints, never priority over more relevant original documents. A full
    context requires strictly stronger lexical support, retaining ties and any
    explicitly named incumbent against an unnamed neighbor.
    """
    allowed = {node.key: node for node in graph.nodes}
    if (
        limit < 1
        or len(prepared.keys) > limit
        or len(set(prepared.keys)) != len(prepared.keys)
        or any(key not in allowed for key in prepared.keys)
        or len(documents) != len(allowed)
        or {doc.key for doc in documents} != allowed.keys()
    ):
        raise ValueError("retrieval_graph_selection_invalid")
    result = replace(prepared, graph_fingerprint=graph.fingerprint, graph_paths=())
    intent = _intent(query)
    if intent is None or not prepared.keys or limit == 1:
        return result
    scores = BM25Index(documents).scores(query)
    adjacency = _neighbors(graph, intent)
    seeds = prepared.keys[: max(1, limit - 1)]
    mentioned_seeds = [key for key in seeds if _mentioned(allowed[key], query)]
    seeds = tuple(mentioned_seeds) or seeds[:1]
    options: list[tuple[int, float, int, int, str, tuple[str, ...]]] = []
    for seed_rank, seed in enumerate(seeds):
        queue: deque[tuple[str, tuple[str, ...], int]] = deque([(seed, (seed,), 0)])
        visited = {seed}
        while queue and len(visited) < MAX_VISITED:
            key, path, hops = queue.popleft()
            if hops >= MAX_HOPS:
                continue
            for edge_key, target in adjacency.get(key, ()):
                if target in visited or len(visited) >= MAX_VISITED:
                    continue
                visited.add(target)
                next_path = (*path, edge_key, target)
                options.append(
                    (
                        -int(_mentioned(allowed[target], query)),
                        -scores.get(target, 0.0),
                        hops + 1,
                        seed_rank,
                        target,
                        next_path,
                    )
                )
                queue.append((target, next_path, hops + 1))
    if options:
        _, _, _, _, target, path = min(options)
        if target not in prepared.keys:
            if len(prepared.keys) == limit:
                incumbent = prepared.keys[-1]
                if scores.get(target, 0.0) <= scores.get(incumbent, 0.0) or (
                    _mentioned(allowed[incumbent], query) and not _mentioned(allowed[target], query)
                ):
                    return result
            retained = prepared.keys[: limit - 1]
            result = replace(result, keys=(*retained, target), graph_paths=(path,))
    return result


def verify_graph_selection(prepared: PreparedSelection, graph: KnowledgeGraph, query: str) -> None:
    """Revalidate graph provenance at registration, generation and history reads."""
    if prepared.graph_fingerprint != graph.fingerprint or len(prepared.graph_paths) > 1:
        raise ValueError("retrieval_graph_changed")
    intent = _intent(query)
    adjacency = _neighbors(graph, intent) if intent is not None else {}
    for path in prepared.graph_paths:
        if (
            len(path) not in {3, 5}
            or path[0] not in prepared.keys
            or path[-1] not in prepared.keys
            or len(set(path[::2])) != len(path[::2])
        ):
            raise ValueError("retrieval_graph_path_invalid")
        for offset in range(0, len(path) - 2, 2):
            if (path[offset + 1], path[offset + 2]) not in adjacency.get(path[offset], ()):
                raise ValueError("retrieval_graph_path_invalid")


def graph_snapshot(prepared: PreparedSelection) -> dict[str, object] | None:
    if prepared.graph_fingerprint is None:
        if prepared.graph_paths:
            raise ValueError("retrieval_graph_path_invalid")
        return None
    return {
        "version": 1,
        "fingerprint": prepared.graph_fingerprint,
        "paths": [list(path) for path in prepared.graph_paths],
    }


def restore_graph_selection(prepared: PreparedSelection, value: object) -> PreparedSelection:
    if not isinstance(value, dict) or set(value) != {"version", "fingerprint", "paths"}:
        raise ValueError("retrieval_graph_snapshot_invalid")
    fingerprint, paths = value["fingerprint"], value["paths"]
    if (
        value["version"] != 1
        or not isinstance(fingerprint, str)
        or re.fullmatch(r"[a-f0-9]{64}", fingerprint) is None
        or not isinstance(paths, list)
        or len(paths) > 1
        or any(
            not isinstance(path, list)
            or len(path) not in {3, 5}
            or any(not isinstance(key, str) or not key for key in path)
            for path in paths
        )
    ):
        raise ValueError("retrieval_graph_snapshot_invalid")
    return replace(prepared, graph_fingerprint=fingerprint, graph_paths=tuple(map(tuple, paths)))


def relation_query_kind(query: str, path_type: str) -> str | None:
    """The accepted scope is lesson prerequisites and authored review links only."""
    if path_type not in {"beginner", "final_review"}:
        return None
    if path_type == "beginner" and any(
        phrase in query for phrase in ("前置", "先学", "先补", "先理解", "先复习", "预备知识")
    ):
        return "prerequisite"
    if any(phrase in query for phrase in ("回看", "复习关联", "关联哪一页")):
        return "review"
    # Keep the historical rules above first: existing graph snapshots must retain
    # their original relation kind. These patterns only recognize additional,
    # explicit requests about knowledge needed to understand the current lesson.
    if path_type == "beginner" and (
        re.search(
            r"(?:学懂|学习|理解|掌握|看懂)[^。！？?!\n]{0,24}"
            r"(?:之前|以前|需要|应该)[^。！？?!\n]{0,20}(?:基础|知识|概念)",
            query,
        )
        or re.search(
            r"(?:基础|知识|概念)[^。！？?!\n]{0,16}(?:才能|才可以)"
            r"[^。！？?!\n]{0,16}(?:学懂|学习|理解|掌握|看懂)",
            query,
        )
    ):
        return "prerequisite"
    return None


def _relation_paths(graph: KnowledgeGraph, current: str, kind: str) -> tuple[tuple[str, ...], ...]:
    kinds = {"prerequisite", "recommended_before"} if kind == "prerequisite" else {"review_link"}

    def incoming(key: str) -> list[tuple[GraphEdge, str]]:
        pairs = []
        for edge in graph.edges:
            if edge.kind not in kinds:
                continue
            if kind == "prerequisite" and edge.target == key:
                pairs.append((edge, edge.source))
            elif kind == "review" and edge.source == key:
                pairs.append((edge, edge.target))
        by_target: dict[str, tuple[GraphEdge, str]] = {}
        for edge, target in sorted(
            pairs, key=lambda row: (row[0].kind != "prerequisite", row[0].key)
        ):
            by_target.setdefault(target, (edge, target))
        return list(by_target.values())[:MAX_NEIGHBORS]

    paths = []
    for edge, target in incoming(current)[:2]:
        path: tuple[str, ...] = (current, edge.key, target)
        if kind == "prerequisite":
            second = next(
                ((edge, key) for edge, key in incoming(target) if key not in {current, target}),
                None,
            )
            if second:
                path = (*path, second[0].key, second[1])
        paths.append(path)
    return tuple(paths)


def prepare_relation_selection(
    prepared: PreparedSelection,
    graph: KnowledgeGraph,
    query: str,
    *,
    current: str | None,
    path_type: str,
) -> PreparedSelection:
    """Retain every RAG source; relations are separate, source-bound evidence."""
    allowed = {node.key for node in graph.nodes}
    if (
        prepared.graph_fingerprint is not None
        or prepared.graph_paths
        or any(key not in allowed for key in prepared.keys)
    ):
        raise ValueError("retrieval_graph_selection_invalid")
    kind = relation_query_kind(query, path_type)
    if kind is None or current is None or not prepared.keys or prepared.keys[0] != current:
        return prepared
    paths = _relation_paths(graph, current, kind)
    if not paths:
        return prepared
    return replace(prepared, graph_fingerprint=graph.fingerprint, graph_paths=paths)


def verify_relation_selection(
    prepared: PreparedSelection,
    graph: KnowledgeGraph,
    query: str,
    *,
    current: str | None,
    path_type: str,
) -> None:
    kind = relation_query_kind(query, path_type)
    if (
        prepared.graph_fingerprint != graph.fingerprint
        or kind is None
        or current is None
        or not prepared.keys
        or prepared.keys[0] != current
        or any(key not in {node.key for node in graph.nodes} for key in prepared.keys)
        or not prepared.graph_paths
        or prepared.graph_paths != _relation_paths(graph, current, kind)
    ):
        raise ValueError("retrieval_graph_evidence_changed")


def relation_snapshot(prepared: PreparedSelection) -> dict[str, object] | None:
    if prepared.graph_fingerprint is None:
        if prepared.graph_paths:
            raise ValueError("retrieval_graph_path_invalid")
        return None
    return {
        "version": 2,
        "fingerprint": prepared.graph_fingerprint,
        "paths": [list(path) for path in prepared.graph_paths],
    }


def restore_relation_selection(prepared: PreparedSelection, value: object) -> PreparedSelection:
    if not isinstance(value, dict) or set(value) != {"version", "fingerprint", "paths"}:
        raise ValueError("retrieval_graph_snapshot_invalid")
    fingerprint, paths = value["fingerprint"], value["paths"]
    if (
        type(value["version"]) is not int
        or value["version"] != 2
        or not isinstance(fingerprint, str)
        or re.fullmatch(r"[a-f0-9]{64}", fingerprint) is None
        or not isinstance(paths, list)
        or not 1 <= len(paths) <= 2
        or any(
            not isinstance(path, list)
            or len(path) not in {3, 5}
            or any(not isinstance(key, str) or not key for key in path)
            for path in paths
        )
    ):
        raise ValueError("retrieval_graph_snapshot_invalid")
    return replace(prepared, graph_fingerprint=fingerprint, graph_paths=tuple(map(tuple, paths)))


def add_relation_evidence(
    context: AgentContext,
    prepared: PreparedSelection,
    graph: KnowledgeGraph,
    *,
    page: AgentPage,
    candidates: Sequence[tuple[KnowledgePoint, str, RetrievalDocument]] | None,
    version_label: str,
) -> None:
    if prepared.graph_fingerprint != graph.fingerprint:
        raise ValueError("retrieval_graph_evidence_changed")
    nodes = {node.key: node for node in graph.nodes}
    edges = {edge.key: edge for edge in graph.edges}
    if page.path_type == "final_review":
        links = {
            lesson["key"]: lesson["url"] + "?" + urlencode({"courseId": page.course_id})
            for lesson in static_lessons()
            if lesson["key"] in nodes
        }
        version_label = "本校期末讲解 · " + static_content_revision()[:12]
    else:
        links = {
            point.source_id: "/learn/points/"
            + quote(point.source_id, safe="")
            + "?"
            + urlencode({"courseId": page.course_id, "stageId": stage, "pathType": page.path_type})
            for point, stage, _ in candidates or ()
            if point.source_id in nodes
        }
    if set(links) != set(nodes):
        raise ValueError("retrieval_graph_scope_invalid")
    for path in prepared.graph_paths:
        statements = []
        for offset in reversed(range(1, len(path), 2)):
            edge = edges[path[offset]]
            a, b = nodes[edge.source].title, nodes[edge.target].title
            if edge.kind == "prerequisite":
                text = f"本课程把「{a}」列为「{b}」的前置知识，学习顺序为前者在先、后者在后。"
            elif edge.kind == "recommended_before":
                text = f"本课程建议先学「{a}」，再学「{b}」；这是推荐顺序，不是强制前置。"
            else:
                text = (
                    f"本课「{a}」提供回看「{b}」的复习关联；"
                    "这条链接不表示必修前置，也不直接证明概念或解题结论。"
                )
            statements.append(text)
        context.add(
            "课程学习顺序" if edges[path[1]].kind != "review_link" else "课程回看关联",
            "\n".join(statements),
            "当前版本课程中已审核的关系记录",
            links[path[0]],
            version_label,
        )
        for key in reversed(path[::2]):
            context.resource(nodes[key].title, links[key])


def resolve_relation_resource_labels(
    candidate: AgentCandidate, resources: Sequence[AgentResource], evidence: Sequence[AgentEvidence]
) -> tuple[AgentCandidate, bool]:
    """Resolve known display references, without altering IDs, links or facts."""
    labels = {resource.id: "《" + resource.title + "》" for resource in resources}

    def resolve(text: str, limit: int) -> str:
        result = re.sub(
            r"(?<![A-Za-z0-9_])L[0-9]{2}(?![A-Za-z0-9_])",
            lambda match: labels.get(match[0], match[0]),
            text,
        )
        return result if len(result) <= limit else text

    paragraphs = [
        part.model_copy(update={"text": resolve(part.text, 4000)}) for part in candidate.paragraphs
    ]
    suggestions = [resolve(text, 150) for text in candidate.suggestions]
    updated = candidate.model_copy(update={"paragraphs": paragraphs, "suggestions": suggestions})
    try:
        validate_agent_answer(updated.model_dump_json(), list(evidence), list(resources))
    except ValueError:
        # Display substitution must not bypass the original citation/code guards.
        return candidate, False
    return updated, updated != candidate
