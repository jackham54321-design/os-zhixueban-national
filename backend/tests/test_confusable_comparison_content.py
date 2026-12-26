from __future__ import annotations

import json
from pathlib import Path

PACK_PATH = (
    Path(__file__).parents[1]
    / "src/os_agent_system/modules/learning/data/confusable_comparisons.v1.json"
)

EXPECTED_RELATIONS = {
    "REL-0305": ("KP-02-038", "KP-02-039"),
    "REL-0306": ("KP-02-039", "KP-02-043"),
    "REL-0307": ("KP-02-047", "KP-02-048"),
    "REL-0308": ("KP-01-032", "KP-01-033"),
    "REL-0309": ("KP-03-047", "KP-03-048"),
    "REL-0310": ("KP-04-030", "KP-04-031"),
    "REL-0311": ("KP-04-033", "KP-04-034"),
    "REL-0312": ("KP-04-035", "KP-04-039"),
    "REL-0313": ("KP-05-026", "KP-05-028"),
    "REL-0314": ("KP-07-030", "KP-07-031"),
    "REL-0315": ("KP-08-031", "KP-08-032"),
}


def test_every_v19_confusable_relation_has_substantive_comparison_content() -> None:
    payload = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    assert payload["base_workbook_sha256"] == (
        "7238b5ebc676b0269414e3ff2b8c83e05074c4fa4a0f108ea1007de26e2e57a8"
    )
    items = {
        item["relation_source_id"]: item for item in payload["comparisons"]
    }

    assert {
        relation_id: (item["from_source_id"], item["to_source_id"])
        for relation_id, item in items.items()
    } == EXPECTED_RELATIONS
    for item in items.values():
        for field in (
            "core_difference",
            "from_explanation",
            "to_explanation",
            "judgment_tip",
            "source_reference",
        ):
            assert len(item[field].strip()) >= 20
        assert "教学时应明确比较" not in item["core_difference"]
        assert item["source_evidence"]
