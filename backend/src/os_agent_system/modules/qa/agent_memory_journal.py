"""Independent forgetting evidence that must not roll back with a database backup.

Only opaque owner/record identifiers are stored, never questions, answers or memory
text. Missing, changed or corrupt journals disable personal agent context.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

if os.name == "posix":
    import fcntl

MAX_JOURNAL_BYTES = 8 * 1024 * 1024


class MemoryJournalError(RuntimeError):
    pass


@dataclass(frozen=True)
class MemoryExclusions:
    head: str
    checkpoints: frozenset[str]
    record_ids: frozenset[str]
    source_turn_ids: frozenset[str]
    conversation_ids: frozenset[str]


def _serialized(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


class MemoryJournal:
    def __init__(self, path: Path, secret: str) -> None:
        if not path.is_absolute() or not secret:
            raise MemoryJournalError("memory_journal_not_configured")
        self.path = path
        self._key = hmac.digest(secret.encode(), b"global-agent-forget-journal-v1", "sha256")

    def owner_key(self, user_id: str) -> str:
        return hmac.new(self._key, user_id.encode(), hashlib.sha256).hexdigest()

    def _open(self) -> int:
        if os.name != "posix":
            raise MemoryJournalError("memory_journal_unavailable")
        try:
            if self.path.parent.resolve() != self.path.parent:
                raise MemoryJournalError("memory_journal_unsafe_path")
            fd = os.open(self.path, os.O_RDWR | os.O_NOFOLLOW)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
                os.close(fd)
                raise MemoryJournalError("memory_journal_unsafe_file")
            return fd
        except OSError:
            raise MemoryJournalError("memory_journal_unavailable") from None

    def _read(self, fd: int) -> list[dict[str, Any]]:
        if os.fstat(fd).st_size > MAX_JOURNAL_BYTES:
            raise MemoryJournalError("memory_journal_capacity_reached")
        os.lseek(fd, 0, os.SEEK_SET)
        data = b""
        while chunk := os.read(fd, 65536):
            data += chunk
            if len(data) > MAX_JOURNAL_BYTES:
                raise MemoryJournalError("memory_journal_capacity_reached")
        if not data or not data.endswith(b"\n"):
            raise MemoryJournalError("memory_journal_corrupt")
        rows: list[dict[str, Any]] = []
        previous = "0" * 64
        try:
            for line in data.splitlines():
                row = json.loads(line)
                mac = row.pop("mac")
                expected = hmac.new(self._key, _serialized(row), hashlib.sha256).hexdigest()
                if row["previous"] != previous or not hmac.compare_digest(mac, expected):
                    raise ValueError("chain mismatch")
                if row["schema"] != 1 or row["sequence"] != len(rows):
                    raise ValueError("schema mismatch")
                row["mac"] = mac
                previous = mac
                rows.append(row)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise MemoryJournalError("memory_journal_corrupt") from None
        if rows[0].get("kind") != "header":
            raise MemoryJournalError("memory_journal_corrupt")
        return rows

    def read(self, user_id: str) -> MemoryExclusions:
        fd = self._open()
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            rows = self._read(fd)
        finally:
            os.close(fd)
        owner = self.owner_key(user_id)
        relevant = [row for row in rows if row.get("owner") == owner]
        return MemoryExclusions(
            head=(relevant[-1] if relevant else rows[0])["mac"],
            checkpoints=frozenset(row["mac"] for row in [rows[0], *relevant]),
            record_ids=frozenset(v for row in relevant for v in row.get("records", [])),
            source_turn_ids=frozenset(v for row in relevant for v in row.get("sources", [])),
            conversation_ids=frozenset(v for row in relevant for v in row.get("conversations", [])),
        )

    def forget(
        self,
        user_id: str,
        *,
        records: tuple[str, ...] = (),
        sources: tuple[str, ...] = (),
        conversations: tuple[str, ...] = (),
    ) -> None:
        identifiers = records + sources + conversations
        if (
            not identifiers
            or len(identifiers) > 500
            or any(not isinstance(v, str) or not 1 <= len(v) <= 36 for v in identifiers)
        ):
            raise MemoryJournalError("memory_journal_identifiers_invalid")
        fd = self._open()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            rows = self._read(fd)
            row: dict[str, Any] = {
                "schema": 1,
                "sequence": len(rows),
                "previous": rows[-1]["mac"],
                "kind": "forget",
                "owner": self.owner_key(user_id),
                "records": sorted(set(records)),
                "sources": sorted(set(sources)),
                "conversations": sorted(set(conversations)),
            }
            row["mac"] = hmac.new(self._key, _serialized(row), hashlib.sha256).hexdigest()
            encoded = _serialized(row) + b"\n"
            if os.fstat(fd).st_size + len(encoded) > MAX_JOURNAL_BYTES:
                raise MemoryJournalError("memory_journal_capacity_reached")
            os.lseek(fd, 0, os.SEEK_END)
            with os.fdopen(os.dup(fd), "ab", closefd=True) as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise MemoryJournalError("memory_journal_unavailable") from None
        finally:
            os.close(fd)

    def initialize(self) -> None:
        """Explicit setup only: never invoked by a learner request or on read failure."""
        if os.name != "posix":
            raise MemoryJournalError("memory_journal_unavailable")
        if self.path.parent.resolve() != self.path.parent:
            raise MemoryJournalError("memory_journal_unsafe_path")
        row: dict[str, Any] = {
            "schema": 1,
            "sequence": 0,
            "previous": "0" * 64,
            "kind": "header",
            "journal_id": str(uuid4()),
        }
        row["mac"] = hmac.new(self._key, _serialized(row), hashlib.sha256).hexdigest()
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(_serialized(row) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            parent = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except OSError:
            raise MemoryJournalError("memory_journal_initialization_failed") from None
