"""Deterministic retrieval primitives over an already authorized course scope.

Callers must apply course, version, stage, and role authorization before passing
documents.  These functions never query a larger corpus or contact a model.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievalDocument:
    key: str
    text: str


@dataclass(frozen=True)
class IndexedDocument:
    text_sha256: str
    vectors: tuple[tuple[float, ...], ...]


@dataclass(frozen=True)
class PreparedSelection:
    scope_fingerprint: str
    query_sha256: str
    keys: tuple[str, ...]
    graph_fingerprint: str | None = None
    graph_paths: tuple[tuple[str, ...], ...] = ()
    # In-memory only: identifies the already-authorized prior turn used to form
    # a follow-up query. The sealed history dependency remains the durable proof.
    query_history_ref: tuple[str, str] | None = None


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    tokens = re.findall(r"[a-z0-9]+", normalized)
    for segment in re.findall(r"[\u3400-\u9fff]+", normalized):
        tokens.extend(segment[index : index + 2] for index in range(len(segment) - 1))
    return tokens


def _documents(documents: Sequence[RetrievalDocument]) -> dict[str, RetrievalDocument]:
    allowed = {item.key: item for item in documents}
    if len(allowed) != len(documents) or any(not item.key for item in documents):
        raise ValueError("retrieval_duplicate_or_empty_key")
    return allowed


def scope_fingerprint(documents: Sequence[RetrievalDocument], scope: Sequence[str]) -> str:
    """Bind a selection to its authorized scope and exact searchable content."""
    allowed = _documents(documents)
    payload = {
        "scope": list(scope),
        "documents": [(key, text_sha256(doc.text)) for key, doc in sorted(allowed.items())],
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def verify_prepared_selection(
    prepared: PreparedSelection,
    documents: Sequence[RetrievalDocument],
    *,
    scope: Sequence[str],
    query: str,
    current: str | None,
    limit: int,
) -> tuple[str, ...]:
    """Recheck the selected IDs against the current authorized content snapshot."""
    allowed = _documents(documents)
    if (
        prepared.scope_fingerprint != scope_fingerprint(documents, scope)
        or prepared.query_sha256 != text_sha256(query)
    ):
        raise ValueError("retrieval_scope_changed")
    if (
        len(prepared.keys) > limit
        or len(set(prepared.keys)) != len(prepared.keys)
        or any(key not in allowed for key in prepared.keys)
        or (current is not None and (not prepared.keys or prepared.keys[0] != current))
    ):
        raise ValueError("retrieval_selection_invalid")
    return prepared.keys


class BM25Index:
    """A small scoped BM25 index; exact lexical hits need no model call."""

    def __init__(self, documents: Sequence[RetrievalDocument]) -> None:
        allowed = _documents(documents)
        self._terms = {key: Counter(_tokens(doc.text)) for key, doc in allowed.items()}
        self._lengths = {key: sum(terms.values()) for key, terms in self._terms.items()}
        self._mean_length = sum(self._lengths.values()) / max(1, len(self._lengths))
        self._frequency: Counter[str] = Counter()
        for terms in self._terms.values():
            self._frequency.update(terms.keys())

    def rank(self, query: str, *, limit: int = 20) -> list[str]:
        if limit < 1:
            return []
        scores = self.scores(query)
        return sorted(scores, key=lambda key: (-scores[key], key))[:limit]

    def scores(self, query: str) -> dict[str, float]:
        """Expose the same lexical scores for strict, tie-preserving comparisons."""
        terms = set(_tokens(query))
        if not terms or not self._terms:
            return {}
        n = len(self._terms)
        scores = {}
        for key, frequencies in self._terms.items():
            length_ratio = self._lengths[key] / self._mean_length if self._mean_length else 0
            score = 0.0
            for term in terms:
                count = frequencies.get(term, 0)
                if not count:
                    continue
                df = self._frequency[term]
                inverse_frequency = math.log1p((n - df + 0.5) / (df + 0.5))
                denominator = count + 1.2 * (0.25 + 0.75 * length_ratio)
                score += inverse_frequency * (count * 2.2) / denominator
            if score > 0:
                scores[key] = score
        return scores


def rank_dense(
    query_vector: Sequence[float],
    documents: Sequence[RetrievalDocument],
    index: Mapping[str, IndexedDocument],
    *,
    limit: int = 20,
    minimum_similarity: float | None = None,
) -> list[str]:
    """Rank only authorized inputs; reject missing or mismatched document vectors."""
    allowed = _documents(documents)
    if limit < 1 or not allowed:
        return []
    if not query_vector or any(not math.isfinite(value) for value in query_vector):
        raise ValueError("retrieval_invalid_query_vector")
    query_norm = math.sqrt(sum(value * value for value in query_vector))
    if query_norm == 0:
        raise ValueError("retrieval_invalid_query_vector")
    scores = []
    for key, doc in allowed.items():
        record = index.get(key)
        if record is None or record.text_sha256 != text_sha256(doc.text):
            raise ValueError("retrieval_index_missing_or_stale")
        if not record.vectors:
            raise ValueError("retrieval_invalid_document_vector")
        similarities = []
        for vector in record.vectors:
            if len(vector) != len(query_vector) or any(not math.isfinite(v) for v in vector):
                raise ValueError("retrieval_invalid_document_vector")
            norm = math.sqrt(sum(value * value for value in vector))
            if norm == 0:
                raise ValueError("retrieval_invalid_document_vector")
            dot = sum(a * b for a, b in zip(query_vector, vector, strict=True))
            similarities.append(dot / (query_norm * norm))
        similarity = max(similarities)
        if minimum_similarity is None or similarity >= minimum_similarity:
            scores.append((similarity, key))
    return [key for _, key in sorted(scores, key=lambda row: (-row[0], row[1]))[:limit]]


def reciprocal_rank_fusion(
    lexical: Sequence[str],
    dense: Sequence[str],
    documents: Sequence[RetrievalDocument],
    *,
    chunk_lexical: Sequence[str] = (),
    limit: int = 3,
    current: str | None = None,
    rank_constant: int = 60,
    lexical_weight: float = 1.0,
) -> list[str]:
    """Fuse two scoped rankings while preserving the current-page priority."""
    allowed = _documents(documents)
    if rank_constant < 1:
        raise ValueError("retrieval_invalid_rank_constant")
    if not math.isfinite(lexical_weight) or lexical_weight <= 0:
        raise ValueError("retrieval_invalid_lexical_weight")
    if current is not None and current not in allowed:
        raise ValueError("point_not_in_current_scope")
    if limit < 1:
        return []
    scores: dict[str, float] = {}
    for ranking, weight in ((lexical, lexical_weight), (chunk_lexical, 1.0), (dense, 1.0)):
        seen: set[str] = set()
        for key in ranking:
            if key not in allowed or key in seen:
                continue
            seen.add(key)
            rank = len(seen)
            scores[key] = scores.get(key, 0.0) + weight / (rank_constant + rank)
    selected = [current] if current is not None else []
    selected.extend(
        key
        for key, _ in sorted(scores.items(), key=lambda row: (-row[1], row[0]))
        if key != current
    )
    return selected[:limit]
