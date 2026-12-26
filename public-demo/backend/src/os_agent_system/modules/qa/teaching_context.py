"""Read-only teaching context from an already-authorized navigation result.

The caller must resolve the current course/path/version through navigation first.
This adapter never opens files, executes demo code, or reads learner answers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from os_agent_system.modules.learning.schemas import (
    KnowledgePointNavigationRead,
    TeachingContentBlockRead,
)
from os_agent_system.modules.qa.evidence import EvidenceBuildError, _ensure_safe

MAX_CONTEXT_CHARACTERS = 16000
MAX_CONTEXT_BLOCKS = 24
_DEMO_KINDS = frozenset(
    {
        "service_demo", "process_state_demo", "checkin_demo", "pv_order_demo",
        "dispatch_compare_demo", "banker_safety_demo", "relocation_demo",
        "supplemental_html_demo",
    }
)


@dataclass(frozen=True)
class TeachingExcerpt:
    block_source_id: str
    block_type: str
    title: str
    text: str
    source_reference: str


@dataclass(frozen=True)
class TeachingResource:
    block_source_id: str
    kind: Literal["image", "interactive"]
    title: str
    asset_source_id: str | None = None


@dataclass(frozen=True)
class TeachingContext:
    course_id: str
    content_version_id: str
    point_source_id: str
    excerpts: tuple[TeachingExcerpt, ...]
    resources: tuple[TeachingResource, ...]
    omitted_block_count: int


def _text(value: object) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip() if isinstance(value, str) else ""


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [text for item in value if (text := _text(item))]


def _table(value: object) -> list[str]:
    if not isinstance(value, dict):
        return []
    lines = [_text(value.get("caption"))]
    headers = _strings(value.get("headers"))
    if headers:
        lines.append(" | ".join(headers))
    rows = value.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, list):
                continue
            # Preserve column positions; do not stringify arbitrary nested objects.
            cells = [str(cell) if type(cell) in (str, int, float) else "" for cell in row]
            lines.append(" | ".join(cells))
    return [line for line in lines if line]


def _block_text(
    block_type: str, text: str | None, raw_payload: object, *, include_worked_examples: bool
) -> str:
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    parts = [_text(text)]
    if block_type in {"bullet_list", "numbered_list"}:
        items = raw_payload if isinstance(raw_payload, list) else payload.get("items")
        parts.extend(_strings(items))
    elif block_type == "table":
        parts.extend(_table(payload))
    elif block_type == "image":
        parts.extend([_text(payload.get("caption")), _text(payload.get("alt_text"))])
    elif block_type == "example" and include_worked_examples:
        parts.extend(_table(payload.get("input_table")))
        parts.append(_text(payload.get("clue")))
        parts.extend(_strings(payload.get("steps")))
        parts.append(_text(payload.get("conclusion")))
    return "\n".join(dict.fromkeys(part for part in parts if part))


def _excerpt_text(block: TeachingContentBlockRead, *, include_worked_examples: bool) -> str:
    return _block_text(
        block.block_type, block.text, block.payload, include_worked_examples=include_worked_examples
    )


def searchable_teaching_text(block_type: str, text: str | None, raw_payload: object) -> str:
    """Index only content eligible for a hint, never checkpoint or worked-answer payloads."""
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    kind = _text(payload.get("kind"))
    if kind == "checkpoint" or payload.get("assessment_mode"):
        return ""
    if block_type == "example" and kind not in _DEMO_KINDS:
        return ""
    return _block_text(block_type, text, raw_payload, include_worked_examples=False)


def collect_teaching_context(
    point: KnowledgePointNavigationRead,
    *,
    include_worked_examples: bool = False,
    max_characters: int = MAX_CONTEXT_CHARACTERS,
    max_blocks: int = MAX_CONTEXT_BLOCKS,
) -> TeachingContext:
    """Select visible teaching fields; assessment payloads remain a separate tool.

    Full worked examples require the caller's explicit explanation policy. Even
    then, formative checkpoints and their reference answers are excluded. Demo
    resources are descriptors for existing UI navigation, never arbitrary URLs.
    """
    if (
        not 1 <= max_characters <= MAX_CONTEXT_CHARACTERS
        or not 1 <= max_blocks <= MAX_CONTEXT_BLOCKS
    ):
        raise ValueError("teaching_context_limit_invalid")
    excerpts: list[TeachingExcerpt] = []
    resources: list[TeachingResource] = []
    seen: set[str] = set()
    omitted = 0
    used_characters = 0
    selected_blocks = 0
    for block in sorted(point.teaching_blocks, key=lambda item: (item.block_order, item.source_id)):
        if block.source_id in seen:
            raise EvidenceBuildError("duplicate_teaching_block")
        seen.add(block.source_id)
        payload = block.payload if isinstance(block.payload, dict) else {}
        kind = _text(payload.get("kind"))
        if kind == "checkpoint" or payload.get("assessment_mode"):
            omitted += 1
            continue
        is_demo = kind in _DEMO_KINDS
        if block.block_type == "example" and not is_demo and not include_worked_examples:
            omitted += 1
            continue
        title = _text(block.title) or point.name
        reference = _text(block.source_reference) or _text(point.source_reference)
        body = _excerpt_text(block, include_worked_examples=include_worked_examples and not is_demo)
        _ensure_safe(reference)
        # These teaching blocks illustrate absolute paths. Omit the entire block
        # from model evidence, including headings. Never relax the path scanner.
        examples = {
            "OS408-FS-KP-03": ("/home/student/a.txt", "/a/b/x"),
            "OS408-FS-KP-05": ("/data/old.txt",),
        }.get(point.source_id, ())
        if any(example in value for example in examples for value in (title, body)):
            omitted += 1
            continue
        _ensure_safe(title)
        _ensure_safe(body)
        size = len(title) + len(reference) + len(body)
        has_image = block.block_type == "image" and block.asset_source_id and block.asset_url
        if not body and not has_image and not is_demo:
            continue
        if selected_blocks >= max_blocks or used_characters + size > max_characters:
            omitted += 1
            continue
        # Keep whole blocks: cutting halfway through a formula or table changes its meaning.
        selected_blocks += 1
        used_characters += size
        if body:
            excerpts.append(
                TeachingExcerpt(block.source_id, block.block_type, title, body, reference)
            )
        if has_image:
            resources.append(
                TeachingResource(block.source_id, "image", title, block.asset_source_id)
            )
        elif is_demo:
            resources.append(TeachingResource(block.source_id, "interactive", title))
    return TeachingContext(
        point.course_id, point.content_version_id, point.source_id,
        tuple(excerpts), tuple(resources), omitted,
    )
