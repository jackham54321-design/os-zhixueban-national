"""Synthetic checks for independent forgetting-journal rollback detection."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError


def _journal(tmp_path: Path) -> MemoryJournal:
    journal_dir = tmp_path / "journal-domain"
    anchor_dir = tmp_path / "separate-anchor-domain"
    journal_dir.mkdir()
    anchor_dir.mkdir(mode=0o700)
    journal = MemoryJournal(journal_dir / "forget.jsonl", "fixture-only", anchor_dir / "head.json")
    journal.initialize(ready=True)
    return journal


def test_valid_old_journal_prefix_cannot_replace_latest_anchored_head(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    old = journal.path.read_bytes()
    journal.forget("synthetic-owner", sources=("source-1",))
    assert "source-1" in journal.read("synthetic-owner").source_turn_ids
    journal.path.write_bytes(old)
    with pytest.raises(MemoryJournalError, match="checkpoint"):
        journal.read("synthetic-owner")
    with pytest.raises(MemoryJournalError, match="checkpoint"):
        journal.forget("synthetic-owner", sources=("source-2",))


def test_a_checkpoint_failure_after_log_commit_fails_closed(tmp_path: Path, monkeypatch) -> None:
    journal = _journal(tmp_path)
    original = journal._write_checkpoint
    calls = 0
    def fail(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise MemoryJournalError("memory_journal_checkpoint_unavailable")
        return original(*_args, **_kwargs)
    monkeypatch.setattr(journal, "_write_checkpoint", fail)
    with pytest.raises(MemoryJournalError, match="checkpoint"):
        journal.forget("synthetic-owner", records=("memory-1",))
    with pytest.raises(MemoryJournalError, match="checkpoint"):
        journal.read("synthetic-owner")


def test_concurrent_users_update_one_checkpoint_without_losing_records(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: journal.forget(f"owner-{i}", records=(f"record-{i}",)), range(8)))
    for i in range(8):
        assert journal.read(f"owner-{i}").record_ids == {f"record-{i}"}


def test_import_in_progress_is_not_served_even_when_log_and_head_match(tmp_path: Path) -> None:
    journal_dir = tmp_path / "journal-domain"
    anchor_dir = tmp_path / "anchor-domain"
    journal_dir.mkdir()
    anchor_dir.mkdir(mode=0o700)
    journal = MemoryJournal(journal_dir / "forget.jsonl", "fixture-only", anchor_dir / "head.json",
                            maintenance=True)
    journal.initialize()
    journal.forget("owner", sources=("source-1",))
    public = MemoryJournal(journal.path, "fixture-only", journal.checkpoint_path)
    with pytest.raises(MemoryJournalError, match="checkpoint"):
        public.read("owner")
    journal.seal_import()
    assert public.read("owner").source_turn_ids == {"source-1"}
