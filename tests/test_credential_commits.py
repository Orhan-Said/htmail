"""When a stored password counts as saved, and what may overwrite it.

A password is first put in a keychain entry of its own, with the lock
released, and then named by the account record in one locked write. Two
things went wrong between those steps: an interrupt after the record was
written deleted the entry it named, and a store that started first but
finished last overwrote one that had already been saved.
"""
import pytest

from htmail.mail import accounts, private_file
from tests.test_api import headers
from tests.test_keychain_entries import ONE, TWO, Keychain, install, mailbox


def _interrupt(directory):
    raise KeyboardInterrupt


def _interrupt_after_the_rename(patched):
    """Interrupt once accounts.json is replaced, before its directory is
    synced. Only that write: the queue of entries to delete is written
    first, in the same directory, and must go through."""
    real = accounts.write_private

    def write(path, payload):
        with pytest.MonkeyPatch.context() as inner:
            inner.setattr(private_file, "_sync_directory", _interrupt)
            real(path, payload)

    patched.setattr(accounts, "write_private", write)


class TestAnInterruptAfterTheWrite:
    """The rename puts the new record in place before the directory is
    synced. An interrupt there used to delete the keychain entry the record
    had just been saved naming, leaving the account with no login."""

    def test_a_new_account_keeps_its_password(self, monkeypatch):
        install(monkeypatch, Keychain())
        with pytest.MonkeyPatch.context() as patched:
            _interrupt_after_the_rename(patched)
            with pytest.raises(KeyboardInterrupt):
                accounts.save_with_password(mailbox(ONE), "pw-one")
        (saved,) = accounts.list_accounts(migrate=False)
        assert accounts.get_credentials(saved["id"])[1] == "pw-one"

    def test_a_repoint_keeps_the_new_password(self, monkeypatch):
        install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            _interrupt_after_the_rename(patched)
            with pytest.raises(KeyboardInterrupt):
                accounts.save_with_password(
                    {**mailbox(TWO), "id": saved["id"]}, "pw-two")
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")

    def test_set_password_keeps_the_new_password(self, monkeypatch):
        install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            _interrupt_after_the_rename(patched)
            with pytest.raises(KeyboardInterrupt):
                accounts.set_password(saved["id"], "pw-new")
        assert accounts.get_credentials(saved["id"])[1] == "pw-new"

    def test_an_interrupt_before_the_write_still_cleans_up(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")

        def interrupt(fd, data):
            raise KeyboardInterrupt

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write", interrupt)
            with pytest.raises(KeyboardInterrupt):
                accounts.set_password(saved["id"], "pw-new")
        assert accounts.get_credentials(saved["id"])[1] == "pw-one"
        assert "pw-new" not in keychain.store.values()


class TestAStoreOvertakenByAnother:
    def test_a_password_stored_meanwhile_is_not_overwritten(
            self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.set_password(
            saved["id"], "pw-newer")
        with pytest.raises(accounts.AccountChanged):
            accounts.set_password(saved["id"], "pw-older")
        assert accounts.get_credentials(saved["id"])[1] == "pw-newer"
        assert "pw-older" not in keychain.store.values()

    def test_a_file_copy_stored_meanwhile_is_not_dropped(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")

        def newer_into_the_file():
            keychain.refuse_set = True
            accounts.set_password(saved["id"], "pw-newer")

        keychain.before_set = newer_into_the_file
        with pytest.raises(accounts.AccountChanged):
            accounts.set_password(saved["id"], "pw-older")
        assert accounts.get_credentials(saved["id"])[1] == "pw-newer"

    def test_a_save_overtaken_by_a_repoint_does_not_undo_it(
            self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.save_with_password(
            {**mailbox(TWO), "id": saved["id"]}, "pw-two")
        with pytest.raises(accounts.AccountChanged):
            accounts.save_with_password(
                {**mailbox(ONE, label="Stale form"), "id": saved["id"]},
                "pw-stale")
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], account["label"], password) == (
            TWO, "Work", "pw-two")
        assert "pw-stale" not in keychain.store.values()

    def test_the_api_reports_a_conflict(self, client, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.set_password(
            saved["id"], "pw-newer")
        response = client.post("/api/accounts", headers=headers(), json={
            **mailbox(ONE), "id": saved["id"], "revision": saved["revision"],
            "password": "pw-older"})
        assert response.status_code == 409
        assert "try again" in response.get_json()["error"]


class TestMigration:
    def test_every_account_moves_in_one_write(self, monkeypatch):
        for host in ("smtp.a.test", "smtp.b.test", "smtp.c.test"):
            accounts.save_with_password(mailbox(host), "pw-" + host)
        keychain = install(monkeypatch, Keychain())
        writes = []
        real = accounts._write
        monkeypatch.setattr(accounts, "_write",
                            lambda records: writes.append(records)
                            or real(records))
        assert accounts.migrate_plaintext() == 3
        assert len(writes) == 1
        assert sorted(keychain.store.values()) == [
            "pw-smtp.a.test", "pw-smtp.b.test", "pw-smtp.c.test"]
        for saved in accounts.list_accounts(migrate=False):
            assert accounts.get_credentials(saved["id"])[1] == (
                "pw-" + saved["host"])


def test_entry_names_carry_a_full_uuid(monkeypatch):
    keychain = install(monkeypatch, Keychain())
    saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
    ((_, name),) = keychain.store
    account_id, _, suffix = name.partition(":")
    assert account_id == saved["id"]
    assert len(suffix) == 32


class TestAMigrationThatFails:
    def _file_accounts(self, monkeypatch):
        for host in ("smtp.a.test", "smtp.b.test"):
            accounts.save_with_password(mailbox(host), "pw-" + host)
        return install(monkeypatch, Keychain())

    def test_a_full_disk_keeps_the_file_passwords(self, monkeypatch):
        keychain = self._file_accounts(monkeypatch)

        def full(records):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(accounts, "_write", full)
        assert accounts.migrate_plaintext() == 0
        assert keychain.store == {}         # staged entries removed
        for saved in accounts.list_accounts(migrate=False):
            assert accounts.get_credentials(saved["id"])[1] == (
                "pw-" + saved["host"])

    def test_an_interrupt_after_the_write_keeps_the_moved_passwords(
            self, monkeypatch):
        self._file_accounts(monkeypatch)
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file, "_sync_directory", _interrupt)
            with pytest.raises(KeyboardInterrupt):
                accounts.migrate_plaintext()
        for saved in accounts.list_accounts(migrate=False):
            assert accounts.get_credentials(saved["id"])[1] == (
                "pw-" + saved["host"])
