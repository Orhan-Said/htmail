"""What the accounts lock covers, what it must not, and how long it waits.

The keychain can stall: a macOS keychain prompt waits for the user. Held
inside the lock, one front end's prompt froze the other front end with no
way out. Keychain reads and writes now happen with the lock released, and
the record is checked again afterwards; these tests pin both halves.
"""
import errno
import os
import threading
import time

import pytest

from htmail.mail import accounts, private_file


class Keychain:
    """A keychain whose next read or write can run a hook first."""

    def __init__(self, refuse_delete=False):
        self.store = {}
        self.refuse_delete = refuse_delete
        self.before_set = None
        self.reader = None

    def set_password(self, service, name, password):
        hook, self.before_set = self.before_set, None
        if hook:
            hook()
        self.store[(service, name)] = password

    def get_password(self, service, name):
        reader, self.reader = self.reader, None
        if reader:
            return reader(service, name)
        return self.store.get((service, name))

    def delete_password(self, service, name):
        if self.refuse_delete:
            raise RuntimeError("keychain locked")
        self.store.pop((service, name), None)


@pytest.fixture
def keychain(monkeypatch):
    fake = Keychain()
    monkeypatch.setattr(accounts, "_keyring", fake)
    return fake


def mailbox(host, **over):
    return {"label": "Work", "host": host, "port": 587, "user": "me",
            "from_addr": "me@example.com", "display_name": "",
            "security": "starttls", **over}


ONE, TWO = "smtp.one.example", "smtp.two.example"


class TestKeychainCallsRunWithTheLockReleased:
    def test_a_slow_keychain_read_does_not_hold_up_a_save(self, keychain):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        entered, release = threading.Event(), threading.Event()

        def slow(service, name):
            entered.set()
            release.wait(10)
            return keychain.store.get((service, name))

        keychain.reader = slow
        reader = threading.Thread(target=accounts.get_credentials,
                                  args=(saved["id"],))
        reader.start()
        try:
            assert entered.wait(5)
            started = time.monotonic()
            accounts.save_account(mailbox(TWO, label="Other"))
            assert time.monotonic() - started < 1
        finally:
            release.set()
            reader.join(10)

    def test_a_slow_keychain_write_does_not_hold_up_a_save(self, keychain):
        saved, _ = accounts.save_with_password(mailbox(ONE), None)
        entered, release = threading.Event(), threading.Event()

        def slow():
            entered.set()
            release.wait(10)

        keychain.before_set = slow
        writer = threading.Thread(target=accounts.set_password,
                                  args=(saved["id"], "pw-one"))
        writer.start()
        try:
            assert entered.wait(5)
            started = time.monotonic()
            accounts.save_account(mailbox(TWO, label="Other"))
            assert time.monotonic() - started < 1
        finally:
            release.set()
            writer.join(10)
        assert accounts.get_credentials(saved["id"])[1] == "pw-one"

    def test_a_repoint_during_a_read_is_not_paired_with_the_old_host(
            self, keychain):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")

        def repoint(service, name):
            accounts.save_with_password({**mailbox(TWO), "id": saved["id"]},
                                        "pw-two")
            return keychain.store.get((service, name))

        keychain.reader = repoint
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")

    def test_a_round_trip_during_a_read_is_still_noticed(self, keychain):
        # Re-pointed to two and back to one while the keychain was read: the
        # record ends up looking as it did, but the value read was two's.
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")

        def there_and_back(service, name):
            accounts.save_with_password({**mailbox(TWO), "id": saved["id"]},
                                        "pw-two")
            seen = keychain.store.get((service, name))
            accounts.save_with_password({**mailbox(ONE), "id": saved["id"]},
                                        "pw-one")
            return seen

        keychain.reader = there_and_back
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (ONE, "pw-one")

    def test_a_password_typed_for_a_server_is_not_stored_for_another(
            self, keychain):
        saved, _ = accounts.save_with_password(mailbox(ONE), None)
        keychain.before_set = lambda: accounts.save_account(
            {**mailbox(TWO), "id": saved["id"]})
        with pytest.raises(accounts.AccountError, match="another server"):
            accounts.set_password(saved["id"], "typed-for-one")
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, None)


class TestTheLockWaitIsBounded:
    def test_a_save_gives_up_with_a_clear_error(self, monkeypatch):
        monkeypatch.setattr(accounts, "LOCK_TIMEOUT", 0.2)
        held, release = threading.Event(), threading.Event()

        def holder():
            with accounts._PROCESS_LOCK.held():
                held.set()
                release.wait(10)

        thread = threading.Thread(target=holder)
        thread.start()
        try:
            assert held.wait(5)
            started = time.monotonic()
            with pytest.raises(accounts.AccountError, match="busy"):
                accounts.save_account(mailbox(ONE))
            assert time.monotonic() - started < 2
        finally:
            release.set()
            thread.join(10)
        assert accounts.list_accounts() == []


def _no_space(fd, data):
    raise OSError(errno.ENOSPC, "No space left on device")


class TestARepointThatFailsToSave:
    def test_keeps_the_old_login(self, keychain):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write", _no_space)
            with pytest.raises(OSError):
                accounts.save_account({**mailbox(TWO), "id": saved["id"]})
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (ONE, "pw-one")


class TestAccountIds:
    def test_an_unknown_id_is_refused_rather_than_created(self, keychain):
        keychain.store[(accounts.SERVICE, "left0behind1")] = "old-secret"
        with pytest.raises(accounts.AccountError, match="not found"):
            accounts.save_account({**mailbox(TWO), "id": "left0behind1"})
        assert accounts.list_accounts() == []

    def test_a_deleted_account_cannot_be_brought_back_by_its_id(
            self, monkeypatch):
        keychain = Keychain(refuse_delete=True)
        monkeypatch.setattr(accounts, "_keyring", keychain)
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        accounts.delete_account(saved["id"])
        assert "pw-one" in keychain.store.values()      # delete refused
        with pytest.raises(accounts.AccountError, match="not found"):
            accounts.save_account({**mailbox(TWO), "id": saved["id"]})


class TestPairing:
    def test_settings_and_password_come_only_as_a_pair(self):
        # A password read on its own could be paired with settings read in
        # another call, from another saved version.
        assert not hasattr(accounts, "get_password")


@pytest.mark.skipif(os.name == "nt", reason="no directory fsync on Windows")
class TestDurableWrites:
    def test_a_save_is_flushed_before_and_after_the_rename(self):
        calls = []
        real = os.fsync
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "fsync",
                            lambda fd: (calls.append(fd), real(fd))[1])
            accounts.save_account(mailbox(ONE))
        assert len(calls) == 2
