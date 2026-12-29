"""A save made from an old view of the account is refused, not applied.

The account form is filled from a list read some time before it is saved.
A form still showing the old server, saved after the account was pointed
at a new one, put the old server back and dropped the new password. Each
account now carries its revision; a save that names the revision it was
loaded from is refused if the account has been saved since.
"""
import errno
import os
import types
from pathlib import Path

import pytest

from htmail.mail import accounts, private_file
from tests.test_api import headers
from tests.test_keychain_entries import ONE, TWO, Keychain, install, mailbox


class TestTheRevisionAFormWasLoadedFrom:
    def test_accounts_are_listed_with_their_revision(self):
        saved = accounts.save_account(mailbox(ONE))
        assert saved["revision"] == 1
        (listed,) = accounts.list_accounts()
        assert listed["revision"] == 1

    def test_a_save_from_an_old_revision_is_refused(self, monkeypatch):
        install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        accounts.save_with_password(
            {**mailbox(TWO), "id": saved["id"],
             "revision": saved["revision"]}, "pw-two")
        with pytest.raises(accounts.AccountChanged):
            accounts.save_account({**mailbox(ONE), "id": saved["id"],
                                   "revision": saved["revision"]})
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")

    def test_without_keyring_an_old_password_is_refused_too(self):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        accounts.save_with_password(
            {**mailbox(ONE), "id": saved["id"],
             "revision": saved["revision"]}, "pw-new")
        with pytest.raises(accounts.AccountChanged):
            accounts.save_with_password(
                {**mailbox(ONE), "id": saved["id"],
                 "revision": saved["revision"]}, "pw-old")
        assert accounts.get_credentials(saved["id"])[1] == "pw-new"

    def test_a_save_from_the_current_revision_goes_through(self):
        saved = accounts.save_account(mailbox(ONE))
        again = accounts.save_account({**mailbox(ONE, label="Renamed"),
                                       "id": saved["id"],
                                       "revision": saved["revision"]})
        assert (again["label"], again["revision"]) == ("Renamed", 2)

    def test_the_api_refuses_a_stale_form_with_409(self, client):
        saved = accounts.save_account(mailbox(ONE))
        accounts.save_account({**mailbox(TWO), "id": saved["id"]})
        response = client.post("/api/accounts", headers=headers(), json={
            **mailbox(ONE), "id": saved["id"],
            "revision": saved["revision"]})
        assert response.status_code == 409
        assert accounts.get_account(saved["id"])["host"] == TWO

    def test_the_form_sends_the_revision_back(self):
        script = Path(accounts.config.__file__).parent / "static" / "send.js"
        text = script.read_text(encoding="utf-8")
        assert 'set("acct-revision", account.revision)' in text
        assert 'Number(value("acct-revision"))' in text
        page = script.with_name("index.html").read_text(encoding="utf-8")
        assert 'id="acct-revision"' in page


class TestAPasswordStoreIsRefusedOnlyForCredentialChanges:
    def test_a_rename_meanwhile_does_not_refuse_it(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.save_account(
            {**mailbox(ONE, label="Renamed"), "id": saved["id"]})
        assert accounts.set_password(saved["id"], "pw-new") == "keyring"
        account, password = accounts.get_credentials(saved["id"])
        assert (account["label"], password) == ("Renamed", "pw-new")


class TestAMigrationErrorAfterTheRename:
    def test_the_moved_logins_are_kept(self, monkeypatch):
        for host in ("smtp.a.test", "smtp.b.test"):
            accounts.save_with_password(mailbox(host), "pw-" + host)
        install(monkeypatch, Keychain())
        real = accounts._write

        def saved_then_failed(records):
            real(records)
            raise OSError(errno.EIO, "I/O error after the rename")

        monkeypatch.setattr(accounts, "_write", saved_then_failed)
        accounts.migrate_plaintext()
        for saved in accounts.list_accounts(migrate=False):
            assert accounts.get_credentials(saved["id"])[1] == (
                "pw-" + saved["host"])


def test_syncing_the_directory_never_raises(tmp_path, monkeypatch):
    # It runs after the rename, so an error there is not a failed save,
    # and callers once took it for one.
    opened = []

    def failing_close(fd):
        opened.append(fd)
        raise OSError(errno.EIO, "close failed")

    fake = types.SimpleNamespace(name=os.name, O_RDONLY=os.O_RDONLY,
                                 open=os.open, fsync=os.fsync,
                                 close=failing_close)
    monkeypatch.setattr(private_file, "os", fake)
    try:
        private_file._sync_directory(tmp_path)
    finally:
        for fd in opened:
            os.close(fd)
