"""Local hybrid ranking, operating only on a previously authorized snapshot."""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from collections.abc import Sequence
from typing import Protocol

from os_agent_system.modules.qa.course_agent_retrieval import (
    BM25Index,
    IndexedDocument,
    PreparedSelection,
    RetrievalDocument,
    rank_dense,
    reciprocal_rank_fusion,
    scope_fingerprint,
    text_sha256,
)
from os_agent_system.modules.qa.local_semantic_model import document_chunks


class SemanticEncoder(Protocol):
    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8
    ) -> list[tuple[float, ...]]: ...


class RetrievalBackend(Protocol):
    def prepare(
        self,
        query: str,
        documents: Sequence[RetrievalDocument],
        *,
        scope: Sequence[str],
        current: str | None = None,
        limit: int = 3,
    ) -> PreparedSelection: ...


class UnavailableRetriever:
    """An incomplete opt-in never silently reverts to the old retrieval path."""

    def prepare(
        self,
        query: str,
        documents: Sequence[RetrievalDocument],
        *,
        scope: Sequence[str],
        current: str | None = None,
        limit: int = 3,
    ) -> PreparedSelection:
        raise RuntimeError("retrieval_not_configured")


class ScopedHybridRetriever:
    """Fuse BM25 and local embeddings without storing questions or crossing scopes."""

    def __init__(
        self,
        encoder: SemanticEncoder,
        *,
        minimum_similarity: float,
        lexical_weight: float = 2.0,
        cache_size: int = 3,
        batch_size: int = 8,
    ) -> None:
        if not math.isfinite(minimum_similarity) or not -1 <= minimum_similarity <= 1:
            raise ValueError("retrieval_invalid_similarity_threshold")
        if not math.isfinite(lexical_weight) or lexical_weight <= 0:
            raise ValueError("retrieval_invalid_lexical_weight")
        if cache_size < 1 or batch_size < 1:
            raise ValueError("retrieval_invalid_cache_configuration")
        self.encoder = encoder
        self.minimum_similarity = minimum_similarity
        self.lexical_weight = lexical_weight
        self.cache_size = cache_size
        self.batch_size = batch_size
        self._lock = threading.RLock()
        self._cache: OrderedDict[
            str, tuple[BM25Index, BM25Index, dict[str, str], dict[str, IndexedDocument]]
        ] = OrderedDict()

    def prepare(
        self,
        query: str,
        documents: Sequence[RetrievalDocument],
        *,
        scope: Sequence[str],
        current: str | None = None,
        limit: int = 3,
        semantic_only: bool = False,
    ) -> PreparedSelection:
        if limit < 1:
            raise ValueError("retrieval_invalid_limit")
        fingerprint = scope_fingerprint(documents, scope)
        keys = {item.key for item in documents}
        if current is not None and current not in keys:
            raise ValueError("point_not_in_current_scope")
        if not query.strip() or not documents:
            return PreparedSelection(fingerprint, text_sha256(query), (current,) if current else ())
        corpus_fingerprint = scope_fingerprint(documents, ())
        with self._lock:
            cached = self._cache.get(corpus_fingerprint)
            if cached is None:
                flat_chunks: list[str] = []
                counts = []
                chunk_documents: list[RetrievalDocument] = []
                chunk_parents: dict[str, str] = {}
                for document in documents:
                    chunks = document_chunks(document.text)
                    counts.append(len(chunks))
                    for chunk_index, chunk in enumerate(chunks):
                        chunk_key = f"{document.key}:{chunk_index}"
                        chunk_documents.append(RetrievalDocument(chunk_key, chunk))
                        chunk_parents[chunk_key] = document.key
                        flat_chunks.append(chunk)
                vectors = self.encoder.encode(flat_chunks, batch_size=self.batch_size)
                if len(vectors) != len(flat_chunks):
                    raise ValueError("retrieval_invalid_embedding_count")
                index = {}
                offset = 0
                for document, count in zip(documents, counts, strict=True):
                    index[document.key] = IndexedDocument(
                        text_sha256(document.text), tuple(vectors[offset : offset + count])
                    )
                    offset += count
                cached = (BM25Index(documents), BM25Index(chunk_documents), chunk_parents, index)
                self._cache[corpus_fingerprint] = cached
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
            else:
                self._cache.move_to_end(corpus_fingerprint)
            query_vectors = self.encoder.encode([query], query=True, batch_size=1)
            if len(query_vectors) != 1:
                raise ValueError("retrieval_invalid_embedding_count")
            lexical = cached[0].rank(query, limit=20)
            chunk_rank = cached[1].rank(query, limit=len(cached[2]))
            chunk_lexical = list(dict.fromkeys(cached[2][key] for key in chunk_rank))[:20]
            dense = rank_dense(
                query_vectors[0], documents, cached[3], limit=20,
                minimum_similarity=self.minimum_similarity,
            )
            if semantic_only:
                ids = ([current] if current else []) + [k for k in dense if k != current]
                return PreparedSelection(fingerprint, text_sha256(query), tuple(ids[:limit]))
            # A purely lexical overlap is not evidence of relevance when the local
            # semantic check has rejected every candidate. Preserve explicit current-page context.
            selected = reciprocal_rank_fusion(
                lexical if dense else [], dense, documents, current=current, limit=limit,
                chunk_lexical=chunk_lexical if dense else [],
                lexical_weight=self.lexical_weight,
            )
        return PreparedSelection(fingerprint, text_sha256(query), tuple(selected))
