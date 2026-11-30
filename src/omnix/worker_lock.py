"""Exclusive, process-lifetime ownership of a database's worker queue."""
from __future__ import annotations

import errno
import os
from pathlib import Path


class WorkerLock:
    """Hold an OS lock until workers have stopped; the OS releases it on exit."""

    def __init__(self, database: Path):
        path = database.resolve().with_name(database.resolve().name + ".worker.lock")
        self._fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        self._held = False

    def acquire(self) -> bool:
        if self._held:
            return True
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                return False
            raise
        self._held = True
        return True

    def close(self) -> None:
        if self._fd is None:
            return
        try:
            if self._held:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(self._fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None
            self._held = False
