from __future__ import annotations

import copy
import json

import pytest
from scripts.original_408.build_full_course_workbook import ROOT
from scripts.original_408.reconcile_local_sources import apply_reconciliation


@pytest.mark.parametrize(
    "mutation", ["unbound_fingerprint", "invented_page_count", "unread_valid_page"]
)
def test_declared_sources_cannot_escape_the_independently_read_pages(mutation: str) -> None:
    data = json.loads(
        (ROOT / "scripts/original_408/data/v2/local_source_reconciliation.json").read_text()
    )
    data = copy.deepcopy(data)
    question = next(row for row in data["rows"] if row["source_id"] == "OS408-OV-Q-TRUE-2024-23")
    document = question["source_documents"][0]
    if mutation == "unbound_fingerprint":
        document["document_sha256"] = "a" * 64
    elif mutation == "invented_page_count":
        document["document_page_count"] = 999
        document["pages"] = [998]
    else:
        assert 1 not in document["pages"]
        document["pages"] = [1]
    with pytest.raises(ValueError, match="differs from reviewed PDF pages"):
        apply_reconciliation([], data, ROOT)
