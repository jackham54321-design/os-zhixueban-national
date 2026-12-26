"""Integrity contract for exams transcribed from supplied source documents."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

SUPPLIED_EXAM_SOURCE_TYPE = "所供统考真题"
SUPPLIED_EXAM_RAW_KEY = "真题资料JSON"
LOCAL_EXAM_COMPARISON_RAW_KEY = "本机真题对照JSON"
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def canonical_local_exam_comparison_sha256(metadata: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            {key: value for key, value in metadata.items() if key != "comparison_sha256"},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def local_exam_comparison_errors(
    metadata: Any,
    *,
    source_id: str,
    question_sha256: str,
) -> list[str]:
    """Validate local comparison pages without replacing legacy public proof."""
    if not isinstance(metadata, dict):
        return ["local_exam_comparison_invalid"]
    sources = metadata.get("source_documents")
    note = metadata.get("version_note")
    if (
        metadata.get("schema_version") != "exam-local-comparison-v1"
        or metadata.get("source_id") != source_id
        or metadata.get("question_sha256") != question_sha256
        or not SHA256.fullmatch(question_sha256)
        or not isinstance(note, str)
        or not note.strip()
        or len(note) > 8000
        or not isinstance(sources, list)
        or not 2 <= len(sources) <= 20
    ):
        return ["local_exam_comparison_invalid"]
    roles = set()
    for source in sources:
        if not isinstance(source, dict):
            return ["local_exam_comparison_invalid"]
        count, pages, role = (
            source.get("document_page_count"),
            source.get("pages"),
            source.get("role"),
        )
        if (
            role not in ("question", "answer")
            or not isinstance(source.get("title"), str)
            or not source["title"].strip()
            or not SHA256.fullmatch(str(source.get("document_sha256") or ""))
            or not isinstance(count, int)
            or isinstance(count, bool)
            or count < 1
            or not isinstance(pages, list)
            or not pages
            or any(
                not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= count
                for page in pages
            )
            or len(set(pages)) != len(pages)
        ):
            return ["local_exam_comparison_invalid"]
        roles.add(role)
    if roles != {"question", "answer"}:
        return ["local_exam_comparison_invalid"]
    try:
        if metadata.get("comparison_sha256") != canonical_local_exam_comparison_sha256(metadata):
            return ["local_exam_comparison_invalid"]
    except (TypeError, ValueError):
        return ["local_exam_comparison_invalid"]
    return []


def exam_408_question_numbers(year: int) -> tuple[int, ...]:
    """Original OS numbering, not a renumbered third-party exercise sequence."""
    if not 2009 <= year <= 2026:
        raise ValueError("unsupported 408 exam year")
    comprehensive = (
        (45, 46, 47)
        if year == 2014
        else (43, 44)
        if year == 2019
        else (46, 47)
        if year == 2016
        else (45, 46)
    )
    return (*range(23, 33), *comprehensive)


def plain_exam_prompt(
    blocks: list[dict[str, Any]],
    subquestions: list[dict[str, Any]],
) -> str:
    parts = []
    for block in blocks:
        if block["kind"] == "table":
            parts.append(" | ".join(block["headers"]))
            parts.extend(" | ".join(row) for row in block["rows"])
        else:
            parts.append(block["text"])
    parts.extend(
        f"{part.get('label') or f'({index})'} {part['prompt']}"
        for index, part in enumerate(subquestions, 1)
    )
    return "\n".join(parts)


def canonical_supplied_exam_sha256(
    *,
    prompt: str,
    options: dict[str, str],
    standard_answer: str,
    metadata: dict[str, Any],
) -> str:
    payload = {
        "prompt": prompt,
        "options": options,
        "standard_answer": standard_answer,
        "metadata": {key: value for key, value in metadata.items() if key != "record_sha256"},
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def supplied_exam_errors(
    *,
    source_id: str,
    prompt: str,
    options: Any,
    standard_answer: str | None,
    metadata: Any,
) -> list[str]:
    """Reject incomplete or altered material before it can become a learning card.

    Unlike the legacy public-web contract, provenance is bound to actual supplied
    document hashes and page positions. It never invents matching website hashes.
    """
    if not isinstance(metadata, dict):
        return ["supplied_exam_metadata_missing"]
    errors = []
    year, number = metadata.get("year"), metadata.get("number")
    if (
        not isinstance(year, int)
        or isinstance(year, bool)
        or not isinstance(number, int)
        or isinstance(number, bool)
    ):
        return ["supplied_exam_identity_or_review_invalid"]
    question_type = metadata.get("question_type")
    valid_numbers = exam_408_question_numbers(year) if 2009 <= year <= 2026 else ()
    if (
        metadata.get("schema_version") != "supplied-exam-v1"
        or metadata.get("subject_review_status") != "passed"
        or not isinstance(year, int)
        or isinstance(year, bool)
        or not 2009 <= year <= 2026
        or not isinstance(number, int)
        or isinstance(number, bool)
        or number not in valid_numbers
        or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(metadata.get("reviewed_on") or ""))
        or re.fullmatch(
            rf"OS408-(?:OV|PT|SC|SD|MM|FS|IO|ST)-Q-TRUE-{year}-{number:02d}",
            source_id,
        )
        is None
    ):
        errors.append("supplied_exam_identity_or_review_invalid")
    if question_type not in ("single_choice", "comprehensive") or (
        question_type == "single_choice"
    ) != (isinstance(number, int) and number < 40):
        errors.append("supplied_exam_type_invalid")
    blocks = metadata.get("prompt_blocks")
    if not isinstance(blocks, list) or not blocks:
        errors.append("supplied_exam_prompt_blocks_missing")
        blocks = []
    valid_blocks = True
    for block in blocks:
        if not isinstance(block, dict):
            valid_blocks = False
            break
        kind = block.get("kind")
        if (
            (
                block.get("semantic_description") is not None
                and (
                    not isinstance(block["semantic_description"], str)
                    or not block["semantic_description"].strip()
                    or len(block["semantic_description"]) > 8000
                )
            )
            or block.get("semantic_review_status") not in (None, "pending", "passed")
            or (
                block.get("semantic_review_status") == "passed"
                and not block.get("semantic_description")
            )
        ):
            valid_blocks = False
        if (
            any(
                block.get(key) is not None and not isinstance(block[key], str)
                for key in ("text", "asset_source_id", "asset_sha256", "asset_url")
            )
            or (
                "headers" in block
                and (
                    not isinstance(block["headers"], list)
                    or any(not isinstance(header, str) for header in block["headers"])
                )
            )
            or (
                "rows" in block
                and (
                    not isinstance(block["rows"], list)
                    or any(
                        not isinstance(row, list) or any(not isinstance(cell, str) for cell in row)
                        for row in block["rows"]
                    )
                )
            )
        ):
            valid_blocks = False
            continue
        if kind == "table":
            headers, rows = block.get("headers"), block.get("rows")
            if (
                not isinstance(headers, list)
                or not headers
                or any(not isinstance(h, str) or not h.strip() for h in headers)
                or not isinstance(rows, list)
                or not rows
                or any(
                    not isinstance(row, list)
                    or len(row) != len(headers)
                    or any(not isinstance(cell, str) for cell in row)
                    for row in rows
                )
            ):
                valid_blocks = False
        elif (
            kind not in ("paragraph", "code", "image")
            or (not isinstance(block.get("text"), str) or not block["text"].strip())
            or (
                kind == "image"
                and (
                    not re.fullmatch(r"OS408-[A-Z0-9-]+", str(block.get("asset_source_id") or ""))
                    or not SHA256.fullmatch(str(block.get("asset_sha256") or ""))
                )
            )
        ):
            valid_blocks = False
    if not valid_blocks:
        errors.append("supplied_exam_prompt_block_invalid")
    raw_subquestions = metadata.get("subquestions")
    valid_subquestions = isinstance(raw_subquestions, list)
    subquestions = raw_subquestions if isinstance(raw_subquestions, list) else []
    if valid_subquestions:
        for index, part in enumerate(subquestions, 1):
            if (
                not isinstance(part, dict)
                or part.get("number") != index
                or isinstance(part.get("number"), bool)
                or not isinstance(part.get("prompt"), str)
                or not part["prompt"].strip()
                or not isinstance(part.get("reference_answer"), str)
                or not part["reference_answer"].strip()
                or (part.get("label") is not None and not isinstance(part["label"], str))
                or not isinstance(part.get("checkpoints"), list)
                or not part["checkpoints"]
                or any(not isinstance(p, str) or not p.strip() for p in part["checkpoints"])
            ):
                valid_subquestions = False
    if (
        not valid_subquestions
        or (question_type == "comprehensive" and not subquestions)
        or (question_type == "single_choice" and bool(subquestions))
    ):
        errors.append("supplied_exam_subquestions_invalid")
    if (
        valid_blocks
        and valid_subquestions
        and blocks
        and plain_exam_prompt(blocks, subquestions) != prompt
    ):
        errors.append("supplied_exam_prompt_projection_mismatch")
    if (
        not isinstance(options, dict)
        or (
            question_type == "single_choice"
            and (
                set(options) != set("ABCD")
                or (
                    metadata.get("answer_verification_status", "verified") == "verified"
                    and standard_answer not in options
                )
                or any(
                    not isinstance(value, str) or not value.strip() for value in options.values()
                )
            )
        )
        or (question_type == "comprehensive" and bool(options))
    ):
        errors.append("supplied_exam_answer_or_options_invalid")
    answer_status = metadata.get("answer_verification_status", "verified")
    answer_candidates = metadata.get("answer_candidates", [])
    if not isinstance(answer_candidates, list) or any(
        not isinstance(candidate, str) or candidate not in {"A", "B", "C", "D"}
        for candidate in answer_candidates
    ):
        errors.append("supplied_exam_answer_candidates_invalid")
    if answer_status not in ("verified", "disputed") or (
        answer_status == "disputed"
        and (
            question_type != "single_choice"
            or standard_answer not in (None, "")
            or not isinstance(metadata.get("version_note"), str)
            or not metadata["version_note"].strip()
            or not isinstance(metadata.get("answer_candidates"), list)
            or not metadata["answer_candidates"]
            or any(
                not isinstance(candidate, str) or candidate not in {"A", "B", "C", "D"}
                for candidate in metadata["answer_candidates"]
            )
        )
    ):
        errors.append("supplied_exam_answer_status_invalid")
    if question_type == "comprehensive" and valid_subquestions:
        expected_answer = "\n\n".join(
            f"({part['number']}) {part['reference_answer']}" for part in subquestions
        )
        if standard_answer != expected_answer:
            errors.append("supplied_exam_reference_answer_mismatch")
    documents = metadata.get("source_documents")
    roles = set()
    if not isinstance(documents, list) or not documents:
        errors.append("supplied_exam_document_sources_missing")
    else:
        for source in documents:
            if not isinstance(source, dict):
                errors.append("supplied_exam_document_source_invalid")
                continue
            role = source.get("role")
            pages = source.get("pages")
            page_count = source.get("document_page_count")
            if (
                role not in ("question", "answer")
                or not isinstance(source.get("title"), str)
                or not source["title"].strip()
                or not SHA256.fullmatch(str(source.get("document_sha256") or ""))
                or not isinstance(page_count, int)
                or isinstance(page_count, bool)
                or page_count < 1
                or not isinstance(pages, list)
                or not pages
                or any(
                    not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= page_count
                    for p in pages
                )
                or len(set(pages)) != len(pages)
            ):
                errors.append("supplied_exam_document_source_invalid")
            if isinstance(role, str):
                roles.add(role)
        if roles != {"question", "answer"}:
            errors.append("supplied_exam_question_or_answer_source_missing")
    explanation = metadata.get("original_explanation")
    positions = metadata.get("review_positions", [])
    if not isinstance(positions, list) or len(positions) > 20:
        errors.append("supplied_exam_review_positions_invalid")
    else:
        for position in positions:
            if (
                not isinstance(position, dict)
                or position.get("kind", "course") not in ("course", "reference")
                or (
                    position.get("kind") != "reference"
                    and (
                        not re.fullmatch(
                            r"OS408-[A-Z]{2}-KP-\d{2}", str(position.get("point_source_id", ""))
                        )
                        or not re.fullmatch(
                            r"OS408-[A-Z]{2}-L\d{2}-V2-B\d{2}",
                            str(position.get("block_source_id", "")),
                        )
                    )
                )
                or not isinstance(position.get("parts"), list)
                or not position["parts"]
                or any(
                    type(n) is not int
                    or n
                    not in {
                        p["number"]
                        for p in subquestions
                        if isinstance(p, dict) and type(p.get("number")) is int
                    }
                    for n in position["parts"]
                )
                or any(
                    not isinstance(position.get(key), str) or not position[key].strip()
                    for key in ("lesson_title", "method", "focus")
                )
            ):
                errors.append("supplied_exam_review_positions_invalid")
    tags = metadata.get("capability_tags")
    if (
        not isinstance(tags, list)
        or not tags
        or any(not isinstance(tag, str) or not tag.strip() for tag in tags)
    ):
        errors.append("supplied_exam_capability_tags_invalid")
    if (
        not isinstance(explanation, dict)
        or not isinstance(explanation.get("answer_logic"), str)
        or not explanation["answer_logic"].strip()
        or not isinstance(explanation.get("decision_rule"), str)
        or not explanation["decision_rule"].strip()
        or not isinstance(explanation.get("option_analysis"), dict)
        or any(
            not isinstance(key, str)
            or not key.strip()
            or not isinstance(value, str)
            or not value.strip()
            for key, value in explanation["option_analysis"].items()
        )
        or (
            question_type == "single_choice"
            and (
                not isinstance(explanation.get("option_analysis"), dict)
                or set(explanation["option_analysis"]) != set("ABCD")
                or any(
                    not isinstance(v, str) or not v.strip()
                    for v in explanation["option_analysis"].values()
                )
            )
        )
    ):
        errors.append("supplied_exam_original_explanation_invalid")
    version_note = metadata.get("version_note")
    if version_note is not None and not isinstance(version_note, str):
        errors.append("supplied_exam_version_note_invalid")
    transfer = metadata.get("original_transfer_question")
    if transfer is not None and (
        not isinstance(transfer, dict)
        or not isinstance(transfer.get("prompt"), str)
        or not transfer["prompt"].strip()
        or not isinstance(transfer.get("options"), dict)
        or set(transfer["options"]) != set("ABCD")
        or any(
            not isinstance(value, str) or not value.strip()
            for value in transfer["options"].values()
        )
        or not isinstance(transfer.get("standard_answer"), str)
        or transfer["standard_answer"] not in transfer["options"]
        or not isinstance(transfer.get("explanation"), str)
        or not transfer["explanation"].strip()
    ):
        errors.append("supplied_exam_transfer_invalid")
    if not errors:
        expected_hash = canonical_supplied_exam_sha256(
            prompt=prompt,
            options=options,
            standard_answer=standard_answer or "",
            metadata=metadata,
        )
        if metadata.get("record_sha256") != expected_hash:
            errors.append("supplied_exam_record_hash_mismatch")
    return list(dict.fromkeys(errors))
