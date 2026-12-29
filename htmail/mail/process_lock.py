"""A lock every htmail process on one data directory honours.

The web app and the MCP server are separate processes sharing one data
directory. A threading lock covers only the threads of one of them, so each
could overwrite the other's saves, or read an account's settings from one
saved version and its password from the next.

On POSIX this is an flock on the data directory itself. A lock file could
be deleted while held, and the next process would then lock a new file and
walk in beside the holder; a directory that still holds accounts.json
cannot be deleted. On Windows, where a directory cannot be locked, it is a
byte lock on a file inside it, which Windows will not delete while open.
Either way the path is checked once locked: a directory renamed away while
a process waited for it is not the one the next process will lock, so the
waiter starts again on the current one. That check is made only while
taking the lock. A data directory replaced while a process holds it is a
new directory, which the next process locks beside the holder; htmail
never does that, and nothing here guards against another program doing it.

Waits are bounded. A process that never lets go must not freeze the other
front end for good, so held() gives up with LockTimeout instead.
"""
import contextlib
import errno
import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

LOCK_FILE = "htmail.lock"    # Windows only
_BUSY = (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK)

if os.name == "nt":  # pragma: no cover - exercised by the Windows CI job
    import msvcrt

    def _open(path: Path) -> int:
        return os.open(path / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)

    def _target(path: Path) -> Path:
        return path / LOCK_FILE

    def _try_lock(fd: int) -> bool:
        # Locking a byte past the end of a file is allowed, so the lock
        # file stays empty.
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in _BUSY:
                return False
            raise
        return True

    def _release(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _open(path: Path) -> int:
        return os.open(path, os.O_RDONLY)

    def _target(path: Path) -> Path:
        return path

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in _BUSY:
                return False
            raise
        return True

    def _release(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class LockTimeout(TimeoutError):
    """Another htmail process, or thread, held the lock for too long."""


def _same_file(fd: int, path: Path) -> bool:
    try:
        named = os.stat(path)
    except FileNotFoundError:
        return False
    held = os.fstat(fd)
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


def _remaining(deadline: float | None) -> float | None:
    return None if deadline is None else deadline - time.monotonic()


class ProcessLock:
    """Reentrant within a thread, exclusive across threads and processes.

    `directory` is asked for on every first acquire rather than fixed at
    import, because the data directory comes from HTMAIL_HOME.
    """

    def __init__(self, directory: Callable[[], Path]):
        self._directory = directory
        self._threads = threading.RLock()
        self._depth = 0
        self._fd: int | None = None

    @contextlib.contextmanager
    def held(self, timeout: float | None = None) -> Iterator[None]:
        deadline = None if timeout is None else time.monotonic() + timeout
        wait = _remaining(deadline)
        if not self._threads.acquire(timeout=-1 if wait is None
                                     else max(wait, 0)):
            raise LockTimeout("another thread held the lock too long")
        try:
            if self._depth == 0:
                self._fd = self._lock(deadline)
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0:
                    fd, self._fd = self._fd, None
                    try:
                        _release(fd)
                    finally:
                        os.close(fd)
        finally:
            self._threads.release()

    def _lock(self, deadline: float | None) -> int:
        # Every way round the loop passes the deadline check: a directory
        # replaced while we waited, or missing for a moment while it is
        # renamed back, once looped without it.
        pause = 0.005
        while True:
            fd = self._attempt()
            if fd is not None:
                return fd
            left = _remaining(deadline)
            if left is not None and left <= 0:
                raise LockTimeout("another htmail process held the lock "
                                  "too long")
            time.sleep(pause if left is None else min(pause, left))
            pause = min(pause * 2, 0.05)

    def _attempt(self) -> int | None:
        """The locked descriptor, or None if this try did not get it."""
        path = self._directory()
        try:
            fd = _open(path)
        except FileNotFoundError:
            return None     # renamed away and not back yet
        try:
            locked = _try_lock(fd)
            if locked and _same_file(fd, _target(path)):
                return fd
            if locked:
                _release(fd)    # replaced while we waited: try the new one
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)
        return None
