from __future__ import annotations

import pytest

from os_agent_system.modules.qa.source_corpus import (
    SourceCorpusVerificationError,
    load_source_corpus_manifest,
    source_corpus_manifest_for,
    verify_source_corpus,
)


def test_v19_source_corpus_manifest_is_exact_and_version_bound() -> None:
    manifest = load_source_corpus_manifest()

    assert manifest.schema_version == "qa-source-corpus-v1"
    assert manifest.base_workbook_sha256 == (
        "7238b5ebc676b0269414e3ff2b8c83e05074c4fa4a0f108ea1007de26e2e57a8"
    )
    assert len(manifest.sources) == 8
    assert source_corpus_manifest_for(manifest.base_workbook_sha256) == manifest
    assert source_corpus_manifest_for("0" * 64) is None


def test_source_corpus_verification_rejects_missing_or_changed_source() -> None:
    manifest = load_source_corpus_manifest()
    observed = dict(manifest.sources)

    verified = verify_source_corpus(manifest, observed)

    assert verified.status == "passed"
    assert verified.source_count == 8
    assert len(verified.manifest_sha256) == 64
    assert len(verified.corpus_sha256) == 64

    missing = dict(observed)
    missing.pop(next(iter(missing)))
    with pytest.raises(SourceCorpusVerificationError) as missing_error:
        verify_source_corpus(manifest, missing)
    assert missing_error.value.code == "qa_source_corpus_membership_mismatch"

    changed = dict(observed)
    changed[next(iter(changed))] = "f" * 64
    with pytest.raises(SourceCorpusVerificationError) as changed_error:
        verify_source_corpus(manifest, changed)
    assert changed_error.value.code == "qa_source_corpus_hash_mismatch"
