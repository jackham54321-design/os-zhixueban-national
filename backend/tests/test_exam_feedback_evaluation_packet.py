from __future__ import annotations

from collections import Counter

import pytest
from scripts.original_408.prepare_feedback_evaluation import CANARY, KINDS, load_cases, prepare


@pytest.mark.parametrize("marker", ["feedback-provider-ledger.jsonl", "feedback-live-results.json"])
def test_prepare_does_not_replace_a_consumed_evaluation(tmp_path, marker: str) -> None:
    packet = tmp_path / "feedback-eval-packet.json"
    packet.write_text("preserved historical packet")
    (tmp_path / marker).write_text("historical receipt")
    with pytest.raises(ValueError, match="must be preserved"):
        prepare(tmp_path)
    assert packet.read_text() == "preserved historical packet"


def test_reviewed_golden_has_complete_nonduplicated_five_type_coverage() -> None:
    cases = load_cases()
    assert len(cases) == 185
    assert dict(Counter(c["kind"] for c in cases)) == dict.fromkeys(KINDS, 37)
    assert len(CANARY) == len(set(CANARY)) == 12
    assert set(CANARY) <= {c["case_id"] for c in cases}
    assert "2010-45:reasonable_alternative" in CANARY
    assert "2019-43:interference" in CANARY
