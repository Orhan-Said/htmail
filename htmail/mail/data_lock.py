"""The one lock on the data directory.

Accounts and draft Message-IDs live in the same directory and are changed
by both front ends, so they share this one lock: two locks on one
directory in one process would wait on each other.
"""
from htmail import config
from htmail.mail.process_lock import LockTimeout, ProcessLock

DATA_LOCK = ProcessLock(config.data_dir)

__all__ = ["DATA_LOCK", "LockTimeout"]
