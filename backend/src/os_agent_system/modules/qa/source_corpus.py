from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class SourceCorpusManifest:
    schema_version: str
    pack_version: str
    base_workbook_sha256: str
    sources: tuple[tuple[str, str], ...]
    manifest_sha256: str


@dataclass(frozen=True)
class SourceCorpusVerification:
    status: str
    schema_version: str
    pack_version: str
    manifest_sha256: str
    corpus_sha256: str
    source_count: int

    def to_dict(self) -> dict[str, str | int]:
        return {
            "status": self.status,
            "schema_version": self.schema_version,
            "pack_version": self.pack_version,
            "manifest_sha256": self.manifest_sha256,
            "corpus_sha256": self.corpus_sha256,
            "source_count": self.source_count,
        }


class SourceCorpusVerificationError(ValueError):
    def __init__(self, code: str, details: dict[str, object]) -> None:
        super().__init__(code)
        self.code = code
        self.details = details


def _required_string(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid_source_corpus_manifest_{key}")
    return value.strip()


@lru_cache(maxsize=1)
def load_source_corpus_manifest() -> SourceCorpusManifest:
    resource = (
        files("os_agent_system.modules.qa")
        .joinpath("data")
        .joinpath("source_corpus_manifest.v1.json")
    )
    raw = resource.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "pack_version",
        "base_workbook_sha256",
        "sources",
    }:
        raise ValueError("invalid_source_corpus_manifest_schema")
    schema_version = _required_string(payload, "schema_version")
    if schema_version != "qa-source-corpus-v1":
        raise ValueError("unsupported_source_corpus_manifest_schema")
    base_workbook_sha256 = _required_string(payload, "base_workbook_sha256")
    if SHA256_PATTERN.fullmatch(base_workbook_sha256) is None:
        raise ValueError("invalid_source_corpus_manifest_workbook_sha256")
    raw_sources = payload.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ValueError("invalid_source_corpus_manifest_sources")
    sources: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    for source in raw_sources:
        if not isinstance(source, dict) or set(source) != {"name", "sha256"}:
            raise ValueError("invalid_source_corpus_manifest_source")
        name = _required_string(source, "name")
        sha256 = _required_string(source, "sha256")
        if (
            Path(name).name != name
            or "/" in name
            or "\\" in name
            or not name.casefold().endswith(".txt")
            or name in seen_names
            or SHA256_PATTERN.fullmatch(sha256) is None
        ):
            raise ValueError("invalid_source_corpus_manifest_source")
        seen_names.add(name)
        sources.append((name, sha256))
    return SourceCorpusManifest(
        schema_version=schema_version,
        pack_version=_required_string(payload, "pack_version"),
        base_workbook_sha256=base_workbook_sha256,
        sources=tuple(sorted(sources)),
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )


def source_corpus_manifest_for(
    workbook_sha256: str,
) -> SourceCorpusManifest | None:
    manifest = load_source_corpus_manifest()
    return manifest if manifest.base_workbook_sha256 == workbook_sha256 else None


def verify_source_corpus(
    manifest: SourceCorpusManifest,
    observed_sources: Mapping[str, str],
) -> SourceCorpusVerification:
    expected = dict(manifest.sources)
    expected_names = set(expected)
    observed_names = set(observed_sources)
    if observed_names != expected_names:
        raise SourceCorpusVerificationError(
            "qa_source_corpus_membership_mismatch",
            {
                "missing_sources": sorted(expected_names - observed_names),
                "unexpected_sources": sorted(observed_names - expected_names),
            },
        )
    changed_sources = sorted(
        name
        for name, expected_sha256 in expected.items()
        if observed_sources[name] != expected_sha256
    )
    if changed_sources:
        raise SourceCorpusVerificationError(
            "qa_source_corpus_hash_mismatch",
            {"changed_sources": changed_sources},
        )
    digest = hashlib.sha256()
    for name, sha256 in sorted(observed_sources.items()):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(sha256.encode("ascii"))
        digest.update(b"\n")
    return SourceCorpusVerification(
        status="passed",
        schema_version=manifest.schema_version,
        pack_version=manifest.pack_version,
        manifest_sha256=manifest.manifest_sha256,
        corpus_sha256=digest.hexdigest(),
        source_count=len(observed_sources),
    )
