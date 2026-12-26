"""Finite numeric lesson-response format shared by import and practice.

Definitions belong to course content. This module performs no I/O and has no
dependency on learning services, model providers or executable expressions.
"""
# Chinese list delimiters are intentionally accepted in learner input.
# ruff: noqa: RUF001

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_NUMERIC_VALUE = 1_000_000_000_000


class PagingIdentityEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    page: int = Field(ge=0, le=63)
    frame: int = Field(ge=0, le=1_000_000)


class PagingCheckpointIdentity(BaseModel):
    """Canonical givens of the supported ordinary, whole-page school task."""
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["paging"]
    physical_memory_bytes: int = Field(ge=1, le=MAX_NUMERIC_VALUE)
    frame_count: int = Field(ge=1, le=1_000_000)
    logical_bytes: int = Field(ge=1, le=MAX_NUMERIC_VALUE)
    address: int = Field(ge=0, le=MAX_NUMERIC_VALUE)
    page_table: list[PagingIdentityEntry] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_ordinary_whole_pages(self) -> PagingCheckpointIdentity:
        size, remainder = divmod(self.physical_memory_bytes, self.frame_count)
        pages = sorted(entry.page for entry in self.page_table)
        if (remainder or size < 1 or self.logical_bytes != len(pages)*size
            or pages != list(range(len(pages))) or self.address >= self.logical_bytes
            or any(entry.frame >= self.frame_count for entry in self.page_table)):
            raise ValueError("paging_identity_conditions")
        return self


class NumericCheckpointField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
    label: str = Field(min_length=1, max_length=80)
    kind: Literal["integer", "integer_list"] = "integer"
    length: int = Field(default=1, ge=1, le=8, strict=True)
    unit: Literal["", "B"] = ""
    placeholder: str = Field(default="", max_length=120)
    error_feedback: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def check_length(self) -> NumericCheckpointField:
        if self.kind == "integer" and self.length != 1:
            raise ValueError("integer_field_length")
        if not self.label.strip():
            raise ValueError("field_label_empty")
        return self


def _integer(value: Any) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,13}", value.strip()):
        value = int(value.strip())
    if type(value) is not int or not 0 <= value <= MAX_NUMERIC_VALUE:
        raise ValueError("numeric_response_incomplete")
    return value


def _value(field: NumericCheckpointField, raw: Any) -> int | list[int]:
    if field.kind == "integer":
        return _integer(raw)
    if isinstance(raw, str):
        value = raw.strip()
        if value.startswith("[") and value.endswith("]"):
            value = value[1:-1].strip()
        raw = re.split(r"[,\s，、;；]+", value) if value else []
    if not isinstance(raw, list) or len(raw) != field.length:
        raise ValueError("numeric_response_incomplete")
    return [_integer(value) for value in raw]


class NumericCheckpointDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[NumericCheckpointField] = Field(min_length=1, max_length=8)
    answer_values: dict[str, Any]
    problem_identity: PagingCheckpointIdentity

    @model_validator(mode="after")
    def check_answers(self) -> NumericCheckpointDefinition:
        ids = [field.id for field in self.fields]
        if len(ids) != len(set(ids)) or set(ids) != set(self.answer_values):
            raise ValueError("numeric_fields_or_answers_mismatch")
        # Published keys are canonical JSON integers/lists, not expressions or
        # strings that a grader would need to evaluate or interpret.
        for field in self.fields:
            expected = self.answer_values[field.id]
            values = expected if field.kind == "integer_list" else [expected]
            if not isinstance(values, list) or len(values) != field.length:
                raise ValueError("numeric_answer_shape")
            if any(type(value) is not int for value in values):
                raise ValueError("numeric_answer_not_integer")
            _value(field, expected)
        return self

    def parse_response(self, text: str) -> dict[str, int | list[int]]:
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("numeric_response_duplicate_key")
                result[key] = value
            return result

        if not isinstance(text, str) or len(text) > 3000:
            raise ValueError("numeric_response_incomplete")
        # Only a flat object and optional one-dimensional lists are supported.
        # Check depth before JSON parsing; quoted bracket notation stays valid.
        depth, quoted, escaped = 0, False, False
        for char in text:
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
            elif char == '"':
                quoted = True
            elif char in "{[":
                depth += 1
                if depth > 2:
                    raise ValueError("numeric_response_depth")
            elif char in "}]":
                depth -= 1
                if depth < 0:
                    raise ValueError("numeric_response_depth")
        try:
            data = json.loads(text, object_pairs_hook=unique_object)
        except RecursionError as error:
            raise ValueError("numeric_response_depth") from error
        if not isinstance(data, dict) or set(data) != set(self.answer_values):
            raise ValueError("numeric_response_incomplete")
        return {field.id: _value(field, data[field.id]) for field in self.fields}

    def fingerprint(self) -> str:
        # Copy edits, field order and a newly published course version do not
        # make the same numerical task an unseen problem again.
        identity = self.problem_identity.model_dump()
        identity["page_table"] = sorted(identity["page_table"], key=lambda row: row["page"])
        identity["format"] = "paging-checkpoint-1"
        return hashlib.sha256(json.dumps(
            identity, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()


def numeric_checkpoint_definition(payload: dict[str, Any]) -> NumericCheckpointDefinition:
    if (
        payload.get("response_format") != "numeric_fields"
        or payload.get("options") not in (None, [], {})
        or not isinstance(payload.get("prompt"), str)
        or not payload["prompt"].strip()
    ):
        raise ValueError("numeric_checkpoint_invalid")
    definition = NumericCheckpointDefinition.model_validate({
        "fields": payload.get("fields"), "answer_values": payload.get("answer_values"),
        "problem_identity": payload.get("problem_identity"),
    })
    if payload.get("question_fingerprint", definition.fingerprint()) != definition.fingerprint():
        raise ValueError("numeric_fingerprint_mismatch")
    return definition
