from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

from pydantic import BaseModel, ConfigDict


class ComparisonSourceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material: str
    location: str


class ConfusableComparisonContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_source_id: str
    from_source_id: str
    to_source_id: str
    core_difference: str
    from_explanation: str
    to_explanation: str
    judgment_tip: str
    source_reference: str
    source_evidence: list[ComparisonSourceEvidence]


class ConfusableComparisonPack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_version: str
    base_content_label: str
    base_workbook_sha256: str
    scope: str
    comparisons: list[ConfusableComparisonContent]


@lru_cache(maxsize=1)
def load_confusable_comparison_pack() -> ConfusableComparisonPack:
    resource = (
        files("os_agent_system.modules.learning")
        .joinpath("data")
        .joinpath("confusable_comparisons.v1.json")
    )
    return ConfusableComparisonPack.model_validate_json(
        resource.read_text(encoding="utf-8")
    )


def find_confusable_comparison(
    *,
    workbook_sha256: str,
    relation_source_id: str,
    from_source_id: str,
    to_source_id: str,
) -> tuple[str, ConfusableComparisonContent] | None:
    pack = load_confusable_comparison_pack()
    if pack.base_workbook_sha256 != workbook_sha256:
        return None
    for comparison in pack.comparisons:
        if comparison.relation_source_id != relation_source_id:
            continue
        if (
            comparison.from_source_id != from_source_id
            or comparison.to_source_id != to_source_id
        ):
            return None
        return pack.pack_version, comparison
    return None
