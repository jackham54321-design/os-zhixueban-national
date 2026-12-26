"""Cover distinct learning questions within the versioned retrieval budget."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from . import tutor_constraints as constraints
from .course_agent_context import AgentContext
from .course_agent_hybrid import RetrievalBackend, ScopedHybridRetriever
from .course_agent_retrieval import (
    BM25Index,
    PreparedSelection,
    RetrievalDocument,
    verify_prepared_selection,
)
from .lesson_checks import catalog
from .tutor_practice import cases


def subquestions(query: str) -> tuple[str, ...]:
    # Don't split numeric rows, semicolon-separated conditions or follow-up history.
    if "\n" in query or len(query) > 600:
        return ()
    segments = re.split(r"[?？]+", query.strip())
    # A trailing style request does not consume a course slot. The complete
    # text still goes to the model and stays bound to the request fingerprint.
    if len(segments) >= 3 and re.fullmatch(
        r"(?:请|麻烦|希望)?(?:分别|分[两二三23]问|逐[条项一问]|用|按|结合|根据|引用|给出|附上|标明|列出|"
        r"课内|课本|课程|教材|简短|简要|详细|中文|通俗|资料|依据|出处|"
        r"来源|回答|解释|说明|的|并|[ ，,]){1,22}[。！!]*",
        segments[-1].strip(),
    ):
        segments.pop()
    parts = list(dict.fromkeys(p.strip() for p in segments if p.strip()))
    if not 2 <= len(parts) <= 3 or any(len(p) < 6 for p in parts):
        return ()
    return tuple(parts)


def cover(
    associations: dict[str, set[int]], ranked: Sequence[str], current: str | None, limit: int
) -> tuple[str, ...]:
    """One lesson can support multiple questions. Never evict the active lesson."""
    chosen = [current] if current else []
    needed = set().union(*associations.values())
    if current:
        needed.difference_update(associations.get(current, set()))
    while needed and len(chosen) < limit:
        winner = max(
            ranked, key=lambda key: len(associations.get(key, set()) & needed), default=None
        )
        if winner is None or not (associations.get(winner, set()) & needed):
            break
        chosen.append(winner)
        needed.difference_update(associations[winner])
    chosen.extend(k for k in ranked if k not in chosen)
    return tuple(chosen[:limit])


def case_documents(documents: Sequence[RetrievalDocument]) -> list[RetrievalDocument]:
    """Prototype index for routing only. Its text is never a citable passage."""
    rows = []
    for d in documents:
        code = catalog()["anchors"].get(d.key)
        if code not in cases():
            continue
        rule = catalog()["rules"][code]
        descriptions = [rule["concept"], rule["prior"], rule["reason"], rule["transfer"]]
        descriptions.extend(s + "，" + a for s, a in cases()[code])
        rows.append(RetrievalDocument(d.key, "。".join(descriptions)))
    return rows


class QuestionCoverage:
    """Use bounded local probes for compound queries, no provider or account access."""

    def __init__(self, backend: RetrievalBackend):
        self.backend = backend

    def prepare(
        self,
        query: str,
        documents: Sequence[RetrievalDocument],
        *,
        scope: Sequence[str],
        current: str | None = None,
        limit: int = 3,
    ) -> PreparedSelection:
        primary = self.backend.prepare(query, documents, scope=scope, current=current, limit=limit)
        # A learner can confirm the assistant's proposed terms. They are
        # search hints only; every selected lesson must pass the original scope.
        clarified = re.fullmatch(r"我想问的是「([^「」]{1,80})」。(.+)", query)
        if clarified and not primary.graph_fingerprint and limit > 1:
            hints = clarified.group(1).split("、")
            if 1 <= len(hints) <= limit - int(current is not None):
                verify_prepared_selection(
                    primary, documents, scope=scope, query=query, current=current, limit=limit
                )
                anchors = catalog()["anchors"]
                rules = catalog()["rules"]
                eligible = [d for d in documents if d.key in anchors and d.text.strip()]
                choices = []
                for hint in hints:
                    ids = [d.key for d in eligible if rules[anchors[d.key]]["concept"] == hint]
                    if len(ids) != 1:
                        return primary
                    choices.append(ids[0])
                pinned = list(
                    dict.fromkeys(([current] if current else []) + choices + list(primary.keys))
                )
                return replace(primary, keys=tuple(pinned[:limit]))
        parts = subquestions(query)
        if (
            not parts
            and len(query) <= 300
            and "\n" not in query
            and len(constraints.targets(query)) == 1
            and any(
                t in query
                for t in (
                    "前提",
                    "矛盾",
                    "冲突",
                    "是否一定",
                    "对比",
                    "依据",
                    "条件",
                    "为什么",
                    "但是",
                )
            )
        ):
            parts = (query,)
        if not parts or primary.graph_fingerprint or not primary.keys or limit <= 1:
            return primary
        verify_prepared_selection(
            primary, documents, scope=scope, query=query, current=current, limit=limit
        )
        anchors = catalog()["anchors"]
        corpus = {d.key: d.text for d in documents}
        ranked = list(primary.keys)
        support: dict[str, set[int]] = {}
        # Reserve one slot per question. Compare anonymous situations against
        # approved lesson text and independent, locally encoded example cards.
        if len(parts) > limit - int(current is not None):
            return primary
        gaps = []
        prototypes: list[RetrievalDocument] = []
        for i, part in enumerate(parts):
            targets = constraints.targets(part)
            if not targets and len(parts) > 1 and isinstance(self.backend, ScopedHybridRetriever):
                # An unnamed situation needs two independent rankings to agree.
                # Use the same scope at every step, then return only lesson IDs.
                prototypes = prototypes or case_documents(documents)
                if prototypes:
                    route = self.backend.prepare(
                        part, prototypes, scope=scope, limit=limit, semantic_only=True
                    )
                    routes = verify_prepared_selection(
                        route, prototypes, scope=scope, query=part, current=None, limit=limit
                    )
                    focused = self.backend.prepare(part, documents, scope=scope, limit=limit)
                    observed = verify_prepared_selection(
                        focused, documents, scope=scope, query=part, current=None, limit=limit
                    )
                    lexical = BM25Index(prototypes).rank(part, limit=1)
                    if routes and observed and (routes[0] in observed or routes[0] in lexical):
                        selected_case = routes[0]
                        if (
                            observed[0] in primary.keys
                            and selected_case not in primary.keys
                            and selected_case not in lexical
                        ):
                            selected_case = observed[0]
                        if not constraints.contradicts(corpus[selected_case]):
                            support.setdefault(selected_case, set()).add(i)
                            if selected_case not in ranked:
                                ranked.append(selected_case)
                continue
            if len(targets) != 1:
                continue
            hits = [key for key in ranked if anchors.get(key) in targets]
            if hits:
                support.setdefault(hits[0], set()).add(i)
                if constraints.contradicts(corpus[hits[0]]):
                    gaps.append((i, part, targets))
            elif any(anchors.get(doc.key) in targets for doc in documents):
                gaps.append((i, part, targets))
        if not gaps and len(ranked) == len(primary.keys):
            return primary
        for i, part, targets in gaps:
            code = next(iter(targets))
            rule = catalog()["rules"][code]
            probes = list(dict.fromkeys([part, rule["concept"] + " " + rule["prior"]]))
            selected = None
            for probe in probes:
                if probe == query and current is None:
                    continue
                focus = self.backend.prepare(probe, documents, scope=scope, limit=limit)
                keys = verify_prepared_selection(
                    focus, documents, scope=scope, query=probe, current=None, limit=limit
                )
                exact = [
                    key
                    for key in keys
                    if anchors.get(key) in targets and not constraints.contradicts(corpus[key])
                ]
                if len(exact) == 1:
                    selected = exact[0]
                    break
            if not selected:
                continue
            support.setdefault(selected, set()).add(i)
            if selected not in ranked:
                ranked.append(selected)
        if len(ranked) == len(primary.keys):
            return primary
        return replace(primary, keys=cover(support, ranked, current, limit))


def source_plan(query: str, context: AgentContext) -> list[dict[str, Any]]:
    """Bind facet labels to real, non-heading excerpts; never add a synthetic citation."""
    clarified = re.fullmatch(r"我想问的是「([^「」]{1,80})」。(.+)", query)
    parts = subquestions(clarified.group(2) if clarified else query)
    names = clarified.group(1).split("、") if clarified else []
    if not parts:
        return []
    entries = [e for e in context.evidence if e.id not in context.heading_evidence_ids]
    docs = [RetrievalDocument(e.id, e.label + " " + e.text) for e in entries]
    index = BM25Index(docs)
    sources = {e.id: constraints.key_for(e.url) for e in entries}
    result = []
    for i, part in enumerate(parts):
        targets = constraints.targets(part)
        if len(names) == len(parts):
            named = {k for k, r in catalog()["rules"].items() if r["concept"] == names[i]}
            if named:
                targets = named
        ranked = index.rank(part, limit=len(docs))
        if len(targets) == 1:
            ranked.sort(key=lambda eid: sources.get(eid) not in targets)
        eligible = ranked[:2]
        if not targets and ranked:
            # Two identical-source paragraphs can suppress a second plausible
            # interpretation. Reserve the second slot for another matching lesson.
            alternative = next(
                (eid for eid in ranked[1:] if sources[eid] and sources[eid] != sources[ranked[0]]),
                None,
            )
            if alternative:
                eligible = [ranked[0], alternative]
        if len(targets) == 1 and not any(sources[eid] in targets for eid in eligible):
            eligible = []
        item: dict[str, Any] = {"part": i + 1, "candidate_evidence": eligible}
        if eligible and sources[eligible[0]] in targets and len(targets) == 1:
            rule = catalog()["rules"][sources[eligible[0]]]
            item["concept"] = rule["concept"]
            item["distinguish_by"] = rule["prior"]
        result.append(item)
    return result
