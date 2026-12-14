"""Cover distinct learning questions within the versioned retrieval budget."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from urllib.parse import unquote, urlsplit

from .course_agent_context import AgentContext
from .course_agent_hybrid import RetrievalBackend
from .course_agent_retrieval import (
    BM25Index,
    PreparedSelection,
    RetrievalDocument,
    verify_prepared_selection,
)
from .lesson_checks import catalog
from .tutor_reasoning import match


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
        parts = subquestions(query)
        if not parts or primary.graph_fingerprint or not primary.keys or limit <= 1:
            return primary
        verify_prepared_selection(
            primary, documents, scope=scope, query=query, current=current, limit=limit
        )
        anchors = catalog()["anchors"]
        ranked = list(primary.keys)
        support: dict[str, set[int]] = {}
        # One extra pass is justified only by an explicit, unambiguous gap.
        # Do not replace a course document just because a shorter query ranks
        # some other plausible course document slightly higher.
        if len(parts) > limit - int(current is not None):
            return primary
        gaps = []
        for i, part in enumerate(parts):
            targets = {rule.anchor for rule in match(part)}
            if len(targets) != 1:
                continue
            hits = [key for key in ranked if anchors.get(key) in targets]
            if hits:
                support.setdefault(hits[0], set()).add(i)
            elif any(anchors.get(doc.key) in targets for doc in documents):
                gaps.append((i, part, targets))
        if not gaps:
            return primary
        for i, part, targets in gaps:
            focus = self.backend.prepare(part, documents, scope=scope, limit=limit)
            keys = verify_prepared_selection(
                focus, documents, scope=scope, query=part, current=None, limit=limit
            )
            exact = [key for key in keys if anchors.get(key) in targets]
            if len(exact) != 1:
                continue
            selected = exact[0]
            support.setdefault(selected, set()).add(i)
            if selected not in ranked:
                ranked.append(selected)
        if len(ranked) == len(primary.keys):
            return primary
        return replace(primary, keys=cover(support, ranked, current, limit))


def source_plan(query: str, context: AgentContext) -> list[dict[str, Any]]:
    """Bind facet labels to real, non-heading excerpts; never add a synthetic citation."""
    parts = subquestions(query)
    if not parts:
        return []
    entries = [e for e in context.evidence if e.id not in context.heading_evidence_ids]
    docs = [RetrievalDocument(e.id, e.label + " " + e.text) for e in entries]
    index = BM25Index(docs)
    labels = catalog()["anchors"]
    sources = {e.id: labels.get(unquote(urlsplit(e.url).path.split("/")[-1])) for e in entries}
    result = []
    for i, part in enumerate(parts):
        targets = {rule.anchor for rule in match(part)}
        ranked = index.rank(part, limit=len(docs))
        if len(targets) == 1:
            ranked.sort(key=lambda eid: sources.get(eid) not in targets)
        eligible = ranked[:2]
        item: dict[str, Any] = {"part": i + 1, "candidate_evidence": eligible}
        if eligible and sources[eligible[0]] in targets and len(targets) == 1:
            rule = catalog()["rules"][sources[eligible[0]]]
            item["concept"] = rule["concept"]
            item["distinguish_by"] = rule["prior"]
        result.append(item)
    return result
