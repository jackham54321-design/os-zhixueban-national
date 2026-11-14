from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

SOURCE_MATERIAL_RAW_KEY = "_qa_source_material_v1"


@dataclass(frozen=True)
class SourceExcerpt:
    chunk_index: int
    text: str
    source_reference: str
    content_sha256: str


@dataclass(frozen=True)
class SourceMaterial:
    source_file_sha256: str
    start_line: int
    end_line: int
    excerpts: tuple[SourceExcerpt, ...]


def source_excerpts_from_payload(payload: object) -> tuple[SourceExcerpt, ...]:
    if not isinstance(payload, dict):
        return ()
    if set(payload) != {
        "schema_version",
        "source_file_sha256",
        "start_line",
        "end_line",
        "excerpts",
    }:
        return ()
    if payload.get("schema_version") != "qa-source-material-v1":
        return ()
    source_file_sha256 = payload.get("source_file_sha256")
    start_line = payload.get("start_line")
    end_line = payload.get("end_line")
    raw_excerpts = payload.get("excerpts")
    if (
        not isinstance(source_file_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", source_file_sha256) is None
        or not isinstance(start_line, int)
        or not isinstance(end_line, int)
        or start_line < 1
        or end_line < start_line
        or not isinstance(raw_excerpts, list)
        or not 1 <= len(raw_excerpts) <= 24
    ):
        return ()
    excerpts: list[SourceExcerpt] = []
    seen_indexes: set[int] = set()
    for raw in raw_excerpts:
        if not isinstance(raw, dict) or set(raw) != {
            "chunk_index",
            "text",
            "source_reference",
            "content_sha256",
        }:
            return ()
        chunk_index = raw.get("chunk_index")
        text = raw.get("text")
        source_reference = raw.get("source_reference")
        content_sha256 = raw.get("content_sha256")
        if (
            not isinstance(chunk_index, int)
            or chunk_index < 1
            or chunk_index in seen_indexes
            or not isinstance(text, str)
            or not 1 <= len(text) <= 2000
            or not isinstance(source_reference, str)
            or not source_reference.strip()
            or "file://" in source_reference.casefold()
            or re.search(r"(?:^|\s)[A-Za-z]:[\\/]", source_reference)
            or re.search(r"(?:^|\s)/(?:[^/\s]+/)+", source_reference)
            or not isinstance(content_sha256, str)
            or content_sha256
            != hashlib.sha256(text.encode("utf-8")).hexdigest()
        ):
            return ()
        seen_indexes.add(chunk_index)
        excerpts.append(
            SourceExcerpt(
                chunk_index=chunk_index,
                text=text,
                source_reference=source_reference.strip(),
                content_sha256=content_sha256,
            )
        )
    return tuple(excerpts)


def source_material_to_payload(material: SourceMaterial) -> dict[str, object]:
    return {
        "schema_version": "qa-source-material-v1",
        "source_file_sha256": material.source_file_sha256,
        "start_line": material.start_line,
        "end_line": material.end_line,
        "excerpts": [
            {
                "chunk_index": excerpt.chunk_index,
                "text": excerpt.text,
                "source_reference": excerpt.source_reference,
                "content_sha256": excerpt.content_sha256,
            }
            for excerpt in material.excerpts
        ],
    }


def complete_approved_source_excerpt(
    *,
    approved_excerpt: str,
    source_text: str,
    source_position: str,
    source_reference: str,
    source_file_sha256: str,
    max_chars: int = 360,
) -> SourceMaterial | None:
    rendered_excerpt = unicodedata.normalize("NFKC", approved_excerpt).strip()
    if rendered_excerpt.endswith("..."):
        rendered_excerpt = rendered_excerpt[:-3].rstrip()
    elif rendered_excerpt.endswith("…"):
        rendered_excerpt = rendered_excerpt[:-1].rstrip()
    else:
        return None
    prefix = " ".join(rendered_excerpt.split())
    if len(prefix) < 20:
        return None

    characters: list[str] = []
    source_lines: list[int] = []
    for line_number, line in enumerate(source_text.splitlines(), start=1):
        normalized_line = " ".join(
            unicodedata.normalize("NFKC", line).split()
        )
        if not normalized_line:
            continue
        if characters:
            characters.append(" ")
            source_lines.append(line_number)
        characters.extend(normalized_line)
        source_lines.extend([line_number] * len(normalized_line))
    joined_source = "".join(characters)
    positions = [match.start() for match in re.finditer(re.escape(prefix), joined_source)]
    if not positions:
        return None
    line_match = re.search(r"第\s*(\d+)\s*(?:[-—至]\s*\d+)?\s*行", source_position)
    hinted_line = int(line_match.group(1)) if line_match is not None else None
    start_position = min(
        positions,
        key=lambda position: (
            abs(source_lines[position] - hinted_line)
            if hinted_line is not None
            else 0,
            position,
        ),
    )
    start_line = source_lines[start_position]
    if hinted_line is not None and abs(start_line - hinted_line) > 10:
        return None
    prefix_end = start_position + len(prefix) - 1
    end_line = source_lines[prefix_end]
    line_end = prefix_end
    while (
        line_end + 1 < len(source_lines)
        and source_lines[line_end + 1] == end_line
    ):
        line_end += 1
    completed = joined_source[start_position : line_end + 1].strip()
    if len(completed) <= len(prefix):
        return None
    excerpts = build_source_excerpts(
        completed,
        source_reference=source_reference,
        max_chars=max_chars,
    )
    if not excerpts:
        return None
    return SourceMaterial(
        source_file_sha256=source_file_sha256,
        start_line=start_line,
        end_line=end_line,
        excerpts=excerpts,
    )


def build_source_excerpts(
    source_text: str,
    *,
    source_reference: str,
    max_chars: int = 360,
) -> tuple[SourceExcerpt, ...]:
    if max_chars < 1:
        raise ValueError("max_chars_must_be_positive")
    normalized = unicodedata.normalize("NFKC", source_text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ()

    sentences = [
        value.strip()
        for value in re.split(
            r"(?<=[。\uFF01\uFF1F!?\uFF1B;])|\n+",
            normalized,
        )
        if value.strip()
    ]
    chunks: list[str] = []
    for sentence in sentences:
        clauses = [
            value.strip()
            for value in re.split(r"(?<=[\uFF0C,\uFF1A:])", sentence)
            if value.strip()
        ]
        current = ""
        for clause in clauses:
            if len(clause) > max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.extend(
                    clause[start : start + max_chars]
                    for start in range(0, len(clause), max_chars)
                )
            elif current and len(current) + len(clause) > max_chars:
                chunks.append(current)
                current = clause
            else:
                current += clause
        if current:
            chunks.append(current)
    return tuple(
        SourceExcerpt(
            chunk_index=index,
            text=text,
            source_reference=source_reference.strip(),
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )
        for index, text in enumerate(chunks, start=1)
    )


def _search_terms(value: str) -> frozenset[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    words = set(re.findall(r"[a-z0-9]+", normalized))
    chinese = "".join(re.findall(r"[\u3400-\u9fff]", normalized))
    bigrams = {
        chinese[index : index + 2]
        for index in range(max(0, len(chinese) - 1))
    }
    return frozenset(words | bigrams)


def search_terms(value: str) -> frozenset[str]:
    return _search_terms(value)


def retrieve_source_excerpts(
    question: str,
    excerpts: tuple[SourceExcerpt, ...],
    *,
    limit: int = 2,
) -> tuple[SourceExcerpt, ...]:
    if limit < 1:
        return ()
    question_terms = _search_terms(question)
    if not question_terms:
        return ()
    scored = [
        (len(question_terms & _search_terms(excerpt.text)), excerpt)
        for excerpt in excerpts
    ]
    matched = [item for item in scored if item[0] > 0]
    matched.sort(key=lambda item: (-item[0], item[1].chunk_index))
    by_position = {
        (excerpt.source_reference, excerpt.chunk_index): excerpt
        for excerpt in excerpts
    }
    selected: list[SourceExcerpt] = []
    for _, anchor in matched:
        for candidate in (
            anchor,
            by_position.get((anchor.source_reference, anchor.chunk_index - 1)),
        ):
            if candidate is not None and candidate not in selected:
                selected.append(candidate)
            if len(selected) == limit:
                return tuple(selected)
    return tuple(selected)
