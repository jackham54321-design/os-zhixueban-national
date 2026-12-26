from __future__ import annotations

from pathlib import Path

import pytest

from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError


def test_forgotten_record_and_provenance_remain_excluded_after_database_rollback(tmp_path: Path) -> None:
    path = tmp_path / "forget.jsonl"
    journal = MemoryJournal(path, "test-only-secret")
    journal.initialize()
    before = journal.read("owner")
    journal.forget("owner", records=("memory-1",), sources=("turn-1",), conversations=("conversation-1",))
    restored_process = MemoryJournal(path, "test-only-secret")
    exclusions = restored_process.read("owner")
    assert exclusions.head != before.head
    assert exclusions.record_ids == {"memory-1"}
    assert exclusions.source_turn_ids == {"turn-1"}
    assert exclusions.conversation_ids == {"conversation-1"}
    assert restored_process.read("another-owner").record_ids == frozenset()
    assert "owner" not in path.read_text().replace('"owner"', '')


def test_missing_journal_never_silently_initializes(tmp_path: Path) -> None:
    path = tmp_path / "missing.jsonl"
    with pytest.raises(MemoryJournalError, match="unavailable"):
        MemoryJournal(path, "test-only-secret").read("owner")
    assert not path.exists()


def test_initialization_never_overwrites_existing_forgetting_history(tmp_path: Path) -> None:
    path = tmp_path / "existing.jsonl"
    journal = MemoryJournal(path, "test-only-secret")
    journal.initialize()
    original = path.read_bytes()
    with pytest.raises(MemoryJournalError, match="initialization_failed"):
        journal.initialize()
    assert path.read_bytes() == original


def test_corruption_and_wrong_key_fail_closed(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.jsonl"
    journal = MemoryJournal(path, "test-only-secret")
    journal.initialize()
    journal.forget("owner", records=("memory-1",))
    with pytest.raises(MemoryJournalError, match="corrupt"):
        MemoryJournal(path, "other-secret").read("owner")
    path.write_bytes(path.read_bytes().replace(b"memory-1", b"memory-2"))
    with pytest.raises(MemoryJournalError, match="corrupt"):
        journal.read("owner")


def test_group_readable_journal_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "public.jsonl"
    journal = MemoryJournal(path, "test-only-secret")
    journal.initialize()
    path.chmod(0o644)
    with pytest.raises(MemoryJournalError, match="unsafe_file"):
        journal.read("owner")
