"""What a stored password is bound to, and what each check compares.

A review of 6396325 found the conflict checks blind in places: accounts
saved before revisions existed were listed without one, so the form sent
none and no check ran; a password store compared the server and user but
not the port or the security mode the password is sent over; and the MCP
confirmation tag included the revision, so the server's own migration of
a password looked like the user editing the account.
"""
import json

import pytest

from htmail import config
from htmail.mail import accounts
from htmail.mcp_server import drafts
from tests.test_api import headers
from tests.test_keychain_entries import ONE, TWO, Keychain, install, mailbox


def _without_revisions():
    path = config.accounts_path()
    records = json.loads(path.read_text())
    path.write_text(json.dumps([{k: v for k, v in r.items()
                                 if k != accounts.REVISION}
                                for r in records]))


class TestAccountsSavedBeforeRevisions:
    def test_are_listed_with_revision_zero(self):
        accounts.save_account(mailbox(ONE))
        _without_revisions()
        (listed,) = accounts.list_accounts(migrate=False)
        assert listed["revision"] == 0

    def test_a_stale_form_for_one_is_refused(self, monkeypatch):
        install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        _without_revisions()
        (loaded,) = accounts.list_accounts(migrate=False)
        accounts.save_with_password({**mailbox(TWO), "id": saved["id"],
                                     "revision": loaded["revision"]},
                                    "pw-two")
        with pytest.raises(accounts.AccountChanged):
            accounts.save_account({**mailbox(ONE), "id": saved["id"],
                                   "revision": loaded["revision"]})
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == (TWO, "pw-two")


class TestAStoreChecksTheWholeConnection:
    @pytest.mark.parametrize("change", [{"port": 465},
                                        {"security": "tls", "port": 465}])
    def test_a_connection_change_meanwhile_refuses_it(self, monkeypatch,
                                                      change):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain.before_set = lambda: accounts.save_account(
            {**mailbox(ONE, **change), "id": saved["id"]})
        with pytest.raises(accounts.AccountChanged):
            accounts.set_password(saved["id"], "pw-for-587")
        assert accounts.get_credentials(saved["id"])[1] == "pw-one"


class TestCredentialsAfterAMigration:
    def test_the_record_returned_is_the_one_on_disk(self, monkeypatch):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        install(monkeypatch, Keychain())
        account, password = accounts.get_credentials(saved["id"])
        assert password == "pw-one"
        assert account == accounts.get_account(saved["id"])

    def test_the_mcp_settings_tag_ignores_the_revision(self, monkeypatch):
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        before = drafts.account_version(accounts.get_account(saved["id"]),
                                        "pw-one")
        install(monkeypatch, Keychain())
        accounts.list_accounts()                    # migrates: new revision
        after = drafts.account_version(*accounts.get_credentials(saved["id"]))
        assert after == before
        renamed = accounts.save_account({**mailbox(ONE, label="Renamed"),
                                         "id": saved["id"]})
        assert drafts.account_version(renamed, "pw-one") != before


class SilentDeletes(Keychain):
    """Accepts a delete and keeps the entry, as some backends do."""

    def delete_password(self, service, name):
        pass


class TestADeleteIsCheckedByReadingBack:
    def test_a_silent_no_op_delete_is_retried(self, monkeypatch):
        keychain = install(monkeypatch, SilentDeletes())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        accounts.save_with_password({**mailbox(ONE), "id": saved["id"]},
                                    "pw-two")
        assert "pw-one" in keychain.store.values()
        pending = json.loads(config.keychain_pending_path().read_text())
        assert len(pending) == 1
        monkeypatch.setattr(keychain, "delete_password",
                            lambda service, name:
                            keychain.store.pop((service, name), None))
        accounts.list_accounts()
        assert list(keychain.store.values()) == ["pw-two"]


class TestAnInterruptDuringTheKeychainWrite:
    def _interrupting(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        real = keychain.set_password

        def write_then_interrupt(service, name, password):
            real(service, name, password)
            raise KeyboardInterrupt

        return keychain, write_then_interrupt

    def test_set_password_removes_what_it_wrote(self, monkeypatch):
        keychain, interrupting = self._interrupting(monkeypatch)
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        monkeypatch.setattr(keychain, "set_password", interrupting)
        with pytest.raises(KeyboardInterrupt):
            accounts.set_password(saved["id"], "pw-typed")
        assert "pw-typed" not in keychain.store.values()

    def test_save_with_password_removes_what_it_wrote(self, monkeypatch):
        keychain, interrupting = self._interrupting(monkeypatch)
        monkeypatch.setattr(keychain, "set_password", interrupting)
        with pytest.raises(KeyboardInterrupt):
            accounts.save_with_password(mailbox(ONE), "pw-typed")
        assert keychain.store == {}

    def test_migration_removes_what_it_wrote(self, monkeypatch):
        accounts.save_with_password(mailbox(ONE), "pw-one")
        keychain, interrupting = self._interrupting(monkeypatch)
        monkeypatch.setattr(keychain, "set_password", interrupting)
        with pytest.raises(KeyboardInterrupt):
            accounts.migrate_plaintext()
        assert keychain.store == {}


class AlwaysFails(Keychain):
    def delete_password(self, service, name):
        raise RuntimeError("keychain locked")

    def get_password(self, service, name):
        raise RuntimeError("keychain locked")


def test_a_delete_that_always_fails_is_given_up_on(monkeypatch):
    install(monkeypatch, Keychain())
    accounts._remember_failed_deletes(["gone:for-good"])
    install(monkeypatch, AlwaysFails())
    for _ in range(accounts.MAX_DELETE_ATTEMPTS + 2):
        accounts.list_accounts()
    # Kept on record, no longer deleted, and shown to the user.
    assert accounts.pending_deletes.load() == {
        "gone:for-good": accounts.MAX_DELETE_ATTEMPTS}
    assert accounts.unremoved_keychain_entries() == ["gone:for-good"]


def test_a_failed_delete_is_kept_in_memory_if_it_cannot_be_recorded(
        monkeypatch):
    keychain = install(monkeypatch, Keychain())
    keychain.store[(accounts.SERVICE, "left:over")] = "secret"

    def unwritable(names):
        raise OSError(28, "No space left on device")

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(accounts.pending_deletes, "save", unwritable)
        accounts._remember_failed_deletes(["left:over"])
    accounts.list_accounts()
    assert keychain.store == {}


class TestDeletingAnAccount:
    def test_a_delete_from_an_old_revision_is_refused(self, client):
        saved = accounts.save_account(mailbox(ONE))
        accounts.save_account({**mailbox(TWO), "id": saved["id"]})
        response = client.delete(
            f"/api/accounts/{saved['id']}?revision={saved['revision']}",
            headers=headers())
        assert response.status_code == 409
        assert accounts.get_account(saved["id"])["host"] == TWO

    def test_a_delete_from_the_current_revision_goes_through(self, client):
        saved = accounts.save_account(mailbox(ONE))
        response = client.delete(
            f"/api/accounts/{saved['id']}?revision={saved['revision']}",
            headers=headers())
        assert response.status_code == 200
        assert accounts.list_accounts() == []

    def test_the_delete_button_sends_the_revision(self):
        script = config.__file__.rsplit("/", 1)[0] + "/static/send.js"
        with open(script, encoding="utf-8") as handle:
            text = handle.read()
        assert "?revision=${account.revision}" in text
