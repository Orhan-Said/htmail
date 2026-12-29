"""Late keychain writes, and where each password is kept.

Keychain calls run with the accounts lock released, so a write can land
after the record has moved on: after a newer password was stored, or after
the account was pointed at another server. The old code wrote every
password to one entry per account, so a late write overwrote whatever was
there and was read back. Each stored password now gets an entry of its own,
and the record names the one that is current; a late write lands in an
entry nothing reads.
"""
import errno
import json
import threading
import time

import pytest

from htmail import config
from htmail.mail import accounts, private_file


class Keychain:
    """A keychain whose next write or delete can run a hook first."""

    def __init__(self, refuse_set=False):
        self.store = {}
        self.refuse_set = refuse_set
        self.before_set = None
        self.before_delete = None

    def set_password(self, service, name, password):
        hook, self.before_set = self.before_set, None
        if hook:
            hook()
        if self.refuse_set:
            raise RuntimeError("keychain locked")
        self.store[(service, name)] = password

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        hook, self.before_delete = self.before_delete, None
        if hook:
            hook()
        self.store.pop((service, name), None)


def mailbox(host, **over):
    return {"label": "Work", "host": host, "port": 587, "user": "me",
            "from_addr": "me@example.com", "display_name": "",
            "security": "starttls", **over}


ONE, TWO = "smtp.one.example", "smtp.two.example"


def install(monkeypatch, keychain):
    monkeypatch.setattr(accounts, "_keyring", keychain)
    return keychain


def in_file(data):
    """Save an account whose password is in the file, as with no keyring."""
    saved, where = accounts.save_with_password(data, "pw-old")
    assert where == "file"
    return saved


class TestALateWriteIsNeverReadBack:
    def test_a_late_migration_does_not_restore_an_older_password(
            self, monkeypatch):
        saved = in_file(mailbox(ONE))
        keychain = install(monkeypatch, Keychain())
        # While migration writes pw-old, the user stores pw-new.
        keychain.before_set = lambda: accounts.set_password(
            saved["id"], "pw-new")
        accounts.migrate_plaintext()
        assert accounts.get_credentials(saved["id"])[1] == "pw-new"

    def test_a_late_migration_after_a_repoint_is_not_sent_to_the_new_host(
            self, monkeypatch):
        saved = in_file(mailbox(ONE))
        keychain = install(monkeypatch, Keychain())
        keychain.before_set = lambda: accounts.save_with_password(
            {**mailbox(TWO), "id": saved["id"]}, "pw-two")
        accounts.migrate_plaintext()
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")

    def test_a_refused_password_for_the_old_host_is_not_sent_to_the_new(
            self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.save_with_password(
            {**mailbox(TWO), "id": saved["id"]}, "pw-two")
        with pytest.raises(accounts.AccountError, match="another server"):
            accounts.set_password(saved["id"], "typed-for-one",
                                  mailbox=(ONE, "me"))
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")

    def test_entries_left_by_late_writes_are_removed(self, monkeypatch):
        saved = in_file(mailbox(ONE))
        keychain = install(monkeypatch, Keychain())
        keychain.before_set = lambda: accounts.set_password(
            saved["id"], "pw-new")
        accounts.migrate_plaintext()
        assert list(keychain.store.values()) == ["pw-new"]


def _writes_fail_after(count):
    calls = []
    real = private_file.os.write

    def write(fd, data):
        calls.append(fd)
        if len(calls) > count:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(fd, data)
    return write


class TestARepointWithAPasswordIsOneSave:
    @pytest.mark.parametrize("refuse_set", [False, True])
    def test_a_failure_after_the_first_write_still_leaves_a_login(
            self, monkeypatch, refuse_set):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.refuse_set = refuse_set
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write", _writes_fail_after(1))
            try:
                accounts.save_with_password(
                    {**mailbox(TWO), "id": saved["id"]}, "pw-two")
            except OSError:
                pass
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) in {(ONE, "pw-one"),
                                                (TWO, "pw-two")}

    @pytest.mark.parametrize("refuse_set", [False, True])
    def test_a_save_that_fails_keeps_the_old_login(self, monkeypatch,
                                                   refuse_set):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.refuse_set = refuse_set
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write", _writes_fail_after(0))
            with pytest.raises(OSError):
                accounts.save_with_password(
                    {**mailbox(TWO), "id": saved["id"]}, "pw-two")
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (ONE, "pw-one")
        assert "pw-two" not in keychain.store.values()

    def test_the_new_password_goes_to_the_keychain_not_the_file(
            self, monkeypatch):
        install(monkeypatch, Keychain())
        _, where = accounts.save_with_password(mailbox(ONE), "pw-one")
        assert where == "keyring"
        assert "pw-one" not in accounts.config.accounts_path().read_text()


def _as_legacy(account_id):
    """Make the record look written before per-password entries: no
    keychain_entry field, its password under the bare id."""
    path = config.accounts_path()
    records = json.loads(path.read_text())
    path.write_text(json.dumps([
        {k: v for k, v in r.items() if k != accounts.ENTRY}
        if r["id"] == account_id else r for r in records]))


class TestKeychainEntriesFromEarlierVersions:
    def test_an_entry_under_the_account_id_is_still_read(self, monkeypatch):
        saved = accounts.save_account(mailbox(ONE))
        _as_legacy(saved["id"])
        keychain = install(monkeypatch, Keychain())
        keychain.store[(accounts.SERVICE, saved["id"])] = "pw-legacy"
        assert accounts.get_credentials(saved["id"])[1] == "pw-legacy"

    def test_storing_a_new_password_replaces_it(self, monkeypatch):
        saved = accounts.save_account(mailbox(ONE))
        _as_legacy(saved["id"])
        keychain = install(monkeypatch, Keychain())
        keychain.store[(accounts.SERVICE, saved["id"])] = "pw-legacy"
        accounts.set_password(saved["id"], "pw-new")
        assert accounts.get_credentials(saved["id"])[1] == "pw-new"
        assert list(keychain.store.values()) == ["pw-new"]

    def test_a_repoint_stops_it_being_read(self, monkeypatch):
        saved = accounts.save_account(mailbox(ONE))
        _as_legacy(saved["id"])
        keychain = install(monkeypatch, Keychain())
        keychain.store[(accounts.SERVICE, saved["id"])] = "pw-legacy"
        accounts.save_account({**mailbox(TWO), "id": saved["id"]})
        assert accounts.get_credentials(saved["id"])[1] is None


class TestNoKeychainCallUnderTheLock:
    def test_a_slow_keychain_delete_does_not_hold_up_a_save(
            self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        entered, release = threading.Event(), threading.Event()

        def slow():
            entered.set()
            release.wait(10)

        keychain.before_delete = slow
        deleter = threading.Thread(target=accounts.delete_account,
                                   args=(saved["id"],))
        deleter.start()
        try:
            assert entered.wait(5)
            started = time.monotonic()
            accounts.save_account(mailbox(TWO, label="Other"))
            assert time.monotonic() - started < 1
        finally:
            release.set()
            deleter.join(10)
        assert keychain.store == {}
