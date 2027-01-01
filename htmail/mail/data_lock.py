"""The one lock on the data directory.

Accounts, draft Message-IDs, presets and their marks, and what the feed last
said are changed by both front ends, so they share this one lock: two locks
on one directory in one process would wait on each other.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from htmail import config
from htmail.mail.process_lock import LockTimeout, ProcessLock

DATA_LOCK = ProcessLock(config.data_dir)
LOCK_TIMEOUT = 10.0     # seconds; then the caller is told to try again


class DataBusy(ValueError):
    """Another window or process kept the directory too long. Nothing was
    changed, so trying again is safe."""


@contextmanager
def data_locked() -> Iterator[None]:
    """Hold the lock, or raise DataBusy. Steps that must not be split by
    another window go inside one of these, and each may take it again."""
    # Only the outermost one can time out; a holder takes it again at once.
    try:
        with DATA_LOCK.held(timeout=LOCK_TIMEOUT):
            yield
    except LockTimeout:
        raise DataBusy(
            "the htmail data directory is busy in another htmail window or "
            "process; try again in a moment") from None


__all__ = ["DATA_LOCK", "DataBusy", "LockTimeout", "data_locked"]
