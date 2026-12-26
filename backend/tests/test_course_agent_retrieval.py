from __future__ import annotations

import hashlib
import json
import math

import pytest

from os_agent_system.modules.qa.course_agent_hybrid import ScopedHybridRetriever
from os_agent_system.modules.qa.course_agent_retrieval import (
    BM25Index,
    IndexedDocument,
    PreparedSelection,
    RetrievalDocument,
    rank_dense,
    reciprocal_rank_fusion,
    scope_fingerprint,
    text_sha256,
    verify_prepared_selection,
)
from os_agent_system.modules.qa.local_semantic_model import (
    _MODEL_FILES,
    LocalSemanticModel,
    document_chunks,
)


def test_bm25_finds_a_specific_rare_term_and_returns_no_irrelevant_hit() -> None:
    docs = [
        RetrievalDocument("scheduling", "process cpu scheduling policy"),
        RetrievalDocument("memory", "process memory paging"),
        RetrievalDocument("banker", "process resource banker safety"),
    ]
    index = BM25Index(docs)
    assert index.rank("banker process")[0] == "banker"
    assert index.rank("telescope") == []


def test_dense_ranks_only_authorized_documents_and_rejects_stale_content() -> None:
    allowed = [RetrievalDocument("allowed", "approved course evidence")]
    vectors = {
        "allowed": IndexedDocument(text_sha256(allowed[0].text), ((0.0, 1.0), (1.0, 0.0))),
        "outside": IndexedDocument(text_sha256("private other course"), ((1.0, 0.0),)),
    }
    assert rank_dense((1.0, 0.0), allowed, vectors) == ["allowed"]
    with pytest.raises(ValueError, match="retrieval_index_missing_or_stale"):
        rank_dense((1.0, 0.0), [RetrievalDocument("allowed", "new version")], vectors)
    with pytest.raises(ValueError, match="retrieval_invalid_query_vector"):
        rank_dense((math.nan, 0.0), allowed, vectors)


def test_fusion_keeps_current_page_and_never_returns_unknown_candidates() -> None:
    allowed = [
        RetrievalDocument("current", "current page"), RetrievalDocument("other", "other page")
    ]
    assert reciprocal_rank_fusion(
        ["outside", "other"], ["outside", "other"], allowed, current="current"
    ) == ["current", "other"]
    assert reciprocal_rank_fusion(
        ["outside", "other", "current"], [], allowed
    ) == reciprocal_rank_fusion(["other", "current"], [], allowed)
    with pytest.raises(ValueError, match="point_not_in_current_scope"):
        reciprocal_rank_fusion([], [], allowed, current="outside")


def test_weighted_fusion_prefers_the_configured_signal_without_leaking_scope() -> None:
    allowed = [RetrievalDocument("a", "one"), RetrievalDocument("b", "two")]
    assert reciprocal_rank_fusion(
        ["outside", "a", "b"], ["b", "a"], allowed, lexical_weight=2.0
    )[0] == "a"
    assert reciprocal_rank_fusion(
        ["a", "b"], ["b", "a"], allowed, lexical_weight=0.5
    )[0] == "b"
    with pytest.raises(ValueError, match="retrieval_invalid_lexical_weight"):
        reciprocal_rank_fusion(["a"], [], allowed, lexical_weight=float("nan"))


def test_chunk_signal_breaks_a_rank_tie_without_leaking_unknown_sources() -> None:
    allowed = [RetrievalDocument("a", "one"), RetrievalDocument("b", "two")]
    assert reciprocal_rank_fusion(["a", "b"], ["b", "a"], allowed)[0] == "a"
    assert reciprocal_rank_fusion(
        ["a", "b"], ["b", "a"], allowed, chunk_lexical=["outside", "b", "a"]
    ) == ["b", "a"]


def test_chunk_ranking_finds_a_topic_near_the_end_of_a_long_document() -> None:
    class Encoder:
        def encode(self, texts, *, query=False, batch_size=8):
            return [(1.0, 0.0)] * len(texts)

    specs = [(200, 1, "middle"), (100, 2, "middle"), (400, 5, "prefix"),
             (100, 1, "middle"), (100, 10, "suffix")]
    docs = []
    for index, (length, count, position) in enumerate(specs):
        filler, topic = " filler " * length, "banker " * count
        middle = len(filler) // 2
        text = (topic + filler if position == "prefix" else filler + topic if position == "suffix"
                else filler[:middle] + topic + filler[middle:])
        docs.append(RetrievalDocument(chr(97 + index), text))
    result = ScopedHybridRetriever(Encoder(), minimum_similarity=0.5).prepare(
        "banker", docs, scope=("approved-version",), limit=3
    )
    assert result.keys[0] == "e"
    assert len(result.keys) == len(set(result.keys)) == 3


def test_chunking_retains_the_end_and_overlaps_boundaries() -> None:
    text = "A" * 390 + "unique-boundary" + "B" * 430 + "unique-end"
    chunks = document_chunks(text)
    assert any("unique-boundary" in chunk for chunk in chunks)
    assert any("unique-end" in chunk for chunk in chunks)
    with pytest.raises(ValueError, match="retrieval_invalid_chunk_size"):
        document_chunks(text, size=100, overlap=100)


def test_model_receipt_must_identify_a_pinned_complete_model(tmp_path) -> None:
    (tmp_path / "download-receipt.json").write_text('{"status":"PINNED_PUBLIC_MODEL_VERIFIED"}')
    with pytest.raises(ValueError, match="retrieval_model_receipt_invalid"):
        LocalSemanticModel(tmp_path, "bge-small-zh-v1.5")


@pytest.mark.parametrize(
    "receipt",
    [
        [],
        None,
        {
            "status": "PINNED_PUBLIC_MODEL_VERIFIED",
            "model": "BAAI/bge-small-zh-v1.5",
            "revision": "7999e1d3359715c523056ef9478215996d62a620",
            "remote_model_code_downloaded": False,
            "files": None,
        },
    ],
)
def test_malformed_receipts_raise_validation_error(tmp_path, receipt) -> None:
    (tmp_path / "download-receipt.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="retrieval_model_receipt_invalid"):
        LocalSemanticModel(tmp_path, "bge-small-zh-v1.5")


def test_self_consistent_forged_model_receipt_does_not_override_pins(tmp_path) -> None:
    content = b"forged"
    digest = hashlib.sha256(content).hexdigest()
    names = _MODEL_FILES["bge-small-zh-v1.5"]
    for name in names:
        (tmp_path / name).write_bytes(content)
    receipt = {
        "status": "PINNED_PUBLIC_MODEL_VERIFIED",
        "model": "BAAI/bge-small-zh-v1.5",
        "revision": "7999e1d3359715c523056ef9478215996d62a620",
        "remote_model_code_downloaded": False,
        "files": {name: {"sha256": digest, "bytes": len(content)} for name in names},
    }
    (tmp_path / "download-receipt.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="retrieval_model_checksum_mismatch"):
        LocalSemanticModel(tmp_path, "bge-small-zh-v1.5")


def test_prepared_selection_rejects_stale_scope_query_or_unapproved_keys() -> None:
    docs = [RetrievalDocument("current", "published course material")]
    fingerprint = scope_fingerprint(docs, ("version-1",))
    query_hash = text_sha256("question")
    for prepared, scope, query in (
        (PreparedSelection(fingerprint, query_hash, ("outside",)), ("version-1",), "question"),
        (
            PreparedSelection(fingerprint, query_hash, ("current", "current")),
            ("version-1",),
            "question",
        ),
        (PreparedSelection(fingerprint, query_hash, ("current",)), ("version-2",), "question"),
        (PreparedSelection(fingerprint, query_hash, ("current",)), ("version-1",), "changed"),
    ):
        with pytest.raises(ValueError):
            verify_prepared_selection(
                prepared, docs, scope=scope, query=query, current=None, limit=3
            )


def test_hybrid_reuses_only_scoped_documents_and_gates_unrelated_queries() -> None:
    class Encoder:
        def __init__(self) -> None:
            self.document_batches = 0

        def encode(self, texts, *, query=False, batch_size=8):
            if query:
                vector = (-1.0, 0.0) if texts[0] == "unrelated private fragment" else (1.0, 0.0)
                return [vector]
            self.document_batches += 1
            return [(1.0, 0.0)] * len(texts)

    encoder = Encoder()
    retriever = ScopedHybridRetriever(encoder, minimum_similarity=0.5)
    docs = [RetrievalDocument("point", "unrelated lexical match in authorized material")]
    first = retriever.prepare("relevant", docs, scope=("v1",), current="point")
    second = retriever.prepare("unrelated private fragment", docs, scope=("v1",))
    assert first.keys == ("point",)
    assert second.keys == ()
    assert encoder.document_batches == 1
    assert "unrelated private fragment" not in repr(retriever._cache)
    changed = retriever.prepare("relevant", docs, scope=("v2",))
    assert changed.scope_fingerprint != first.scope_fingerprint
    with pytest.raises(ValueError, match="point_not_in_current_scope"):
        retriever.prepare("relevant", docs, scope=("v1",), current="private")
