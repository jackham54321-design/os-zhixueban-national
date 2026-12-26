from pathlib import Path

import pytest
from scripts.original_408.review_database import reserve_review_database


def test_legacy_review_rejects_existing_or_symlink_database_without_modification(tmp_path):
    existing = tmp_path / "shared.db"
    existing.write_bytes(b"preserved-user-data")
    link = tmp_path / "link.db"
    link.symlink_to(existing)
    for path in (existing, link):
        with pytest.raises(RuntimeError, match="must not already exist"):
            reserve_review_database(path)
    assert existing.read_bytes() == b"preserved-user-data"
    assert link.is_symlink()


def test_legacy_review_reserves_only_new_private_absolute_database(tmp_path):
    with pytest.raises(RuntimeError, match="absolute"):
        reserve_review_database(Path("relative.db"))
    with pytest.raises(RuntimeError, match="parent"):
        reserve_review_database(tmp_path / "missing" / "fixture.db")
    reserved = reserve_review_database(tmp_path / "new.db")
    assert reserved.is_file() and reserved.stat().st_size == 0
    assert reserved.stat().st_mode & 0o777 == 0o600
    with pytest.raises(RuntimeError, match="must not already exist"):
        reserve_review_database(reserved)
