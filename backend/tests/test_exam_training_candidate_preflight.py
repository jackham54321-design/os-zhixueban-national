from __future__ import annotations

import importlib

import pytest


def test_eighteen_year_candidate_preflight_cannot_create_an_identity(monkeypatch) -> None:
    monkeypatch.delenv("ORIGINAL_408_V2_LEARNING_DB", raising=False)
    monkeypatch.delenv("ORIGINAL_408_TEN_YEAR_REVIEW", raising=False)
    monkeypatch.setenv("ORIGINAL_408_EIGHTEEN_YEAR_REVIEW", "1")
    fixture = importlib.import_module("scripts.original_408.local_v2_learning_app")
    result = fixture.candidate_preflight()
    assert "20261002-408-eighteen-year-bank/course" in result["course_workbook"]
    assert result["creates_identity"] is result["creates_database"] is False
    assert result["external_model_calls"] is result["production_change"] is False
    assert len(result["workbook_sha256"]) == 64
    monkeypatch.setenv("ORIGINAL_408_TEN_YEAR_REVIEW", "1")
    with pytest.raises(RuntimeError, match="exactly one"):
        fixture.candidate_package()
