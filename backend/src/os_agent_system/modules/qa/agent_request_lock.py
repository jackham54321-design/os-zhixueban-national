"""Process-safe single flight for paid agent work; locks release on process exit.

There are at most three empty lock files per authorized owner (answer, memory,
and the short dispatch gate). Names contain only a hash of an opaque owner tag.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Literal

from sqlalchemy import event
from sqlalchemy.orm import Session, SessionTransaction

if os.name == "posix":
    import fcntl


class AgentWorkBusy(RuntimeError):
    pass


class AgentWorkUnavailable(RuntimeError):
    pass


class AgentWorkAbsent(AgentWorkUnavailable):
    """No existing owner lock was found in the configured lock directory."""


class AgentDispatchLease:
    """Release a process-safe dispatch lock once, including on transport errors."""

    def __init__(self, fd: int):
        self._fd: int | None = fd

    def release(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)


class AgentRequestLocks:
    def __init__(self, state_directory: Path):
        self.root = state_directory

    def _open(
        self, owner_tag: str, purpose: Literal["answer", "memory", "dispatch"], *,
        create: bool = True,
    ) -> int:
        if os.name != "posix":
            raise AgentWorkUnavailable("agent_work_lock_unavailable")
        if (
            not self.root.is_absolute()
            or not re.fullmatch(r"[0-9a-f]{64}", owner_tag)
            or purpose not in {"answer", "memory", "dispatch"}
        ):
            raise AgentWorkUnavailable("agent_work_lock_not_configured")
        try:
            parent = self.root.lstat()
            if (
                self.root.resolve() != self.root
                or not stat.S_ISDIR(parent.st_mode)
                or parent.st_uid != os.geteuid()
                or parent.st_mode & 0o022
            ):
                raise AgentWorkUnavailable("agent_work_lock_unsafe_directory")
            directory = self.root / "request-locks.v1"
            if create:
                with suppress(FileExistsError):
                    directory.mkdir(mode=0o700)
            info = directory.lstat()
            if (
                directory.is_symlink()
                or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise AgentWorkUnavailable("agent_work_lock_unsafe_directory")
            name = hashlib.sha256(("v1:" + owner_tag + ":" + purpose).encode()).hexdigest()
            fd = os.open(
                directory / (name + ".lock"),
                os.O_RDWR | (os.O_CREAT if create else 0) | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
        except FileNotFoundError:
            if not create:
                raise AgentWorkAbsent("agent_work_lock_absent") from None
            raise AgentWorkUnavailable("agent_work_lock_unavailable") from None
        except OSError:
            raise AgentWorkUnavailable("agent_work_lock_unavailable") from None
        try:
            info = os.fstat(fd)
        except OSError:
            with suppress(OSError):
                os.close(fd)
            raise AgentWorkUnavailable("agent_work_lock_unavailable") from None
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            os.close(fd)
            raise AgentWorkUnavailable("agent_work_lock_unsafe_file")
        return fd

    @contextmanager
    def hold(self, owner_tag: str, purpose: Literal["answer", "memory"]) -> Iterator[None]:
        fd = self._open(owner_tag, purpose)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise AgentWorkBusy("agent_work_in_progress") from None
            except OSError:
                raise AgentWorkUnavailable("agent_work_lock_unavailable") from None
            yield
        finally:
            os.close(fd)

    def acquire_dispatch(
        self, owner_tag: str, *, timeout: float = 10.0, existing_only: bool = False
    ) -> AgentDispatchLease:
        """Serialize one owner's send boundary with forgetting, not model inference."""
        fd = self._open(owner_tag, "dispatch", create=not existing_only)
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return AgentDispatchLease(fd)
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise AgentWorkUnavailable("agent_dispatch_busy") from None
                    time.sleep(0.01)
                except OSError:
                    raise AgentWorkUnavailable("agent_dispatch_unavailable") from None
        except BaseException:
            os.close(fd)
            raise


def hold_dispatch_until_transaction_end(
    session: Session, locks: AgentRequestLocks, owner_tag: str, *, existing_only: bool = False
) -> None:
    """Keep a DB-then-dispatch gate through the outer transaction commit or rollback."""
    lease = locks.acquire_dispatch(owner_tag, existing_only=existing_only)

    def release(_session: Session, transaction: SessionTransaction) -> None:
        if transaction.parent is None:
            lease.release()

    try:
        event.listen(session, "after_transaction_end", release)
    except BaseException:
        lease.release()
        raise
