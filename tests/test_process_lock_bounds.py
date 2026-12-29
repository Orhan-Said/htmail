"""The data directory lock gives up on time, whatever keeps it waiting."""
import time

import pytest

from htmail.mail import process_lock
from htmail.mail.process_lock import LockTimeout, ProcessLock


def test_a_directory_that_keeps_being_replaced_still_times_out(
        monkeypatch, tmp_path):
    # Locked, but never the directory now at that path: every retry used to
    # skip the deadline check, and one wait of 1 ms ran 20000 retries.
    monkeypatch.setattr(process_lock, "_same_file", lambda fd, path: False)
    lock = ProcessLock(lambda: tmp_path)
    started = time.monotonic()
    with pytest.raises(LockTimeout), lock.held(timeout=0.05):
        pass
    assert time.monotonic() - started < 0.5


def test_a_directory_missing_for_a_moment_is_waited_for(
        monkeypatch, tmp_path):
    # Renamed away and back: the path is briefly absent while a process
    # opens it, which raised FileNotFoundError out of the wait.
    real = process_lock._open
    misses = []

    def flaky(path):
        if len(misses) < 3:
            misses.append(path)
            raise FileNotFoundError(path)
        return real(path)

    monkeypatch.setattr(process_lock, "_open", flaky)
    with ProcessLock(lambda: tmp_path).held(timeout=5):
        pass
    assert len(misses) == 3


def test_a_directory_that_stays_missing_times_out(monkeypatch, tmp_path):
    def missing(path):
        raise FileNotFoundError(path)

    monkeypatch.setattr(process_lock, "_open", missing)
    lock = ProcessLock(lambda: tmp_path)
    with pytest.raises(LockTimeout), lock.held(timeout=0.05):
        pass
