"""Revisions the API requires, and keychain cleanup that cannot lose track.

A review of aafa241 found that the web API still accepted an edit or a
delete with no revision, so any caller other than the form got
last-writer-wins; that a delete given up on after 20 tries was forgotten
without a word while its password stayed in the keychain; that a name kept
in memory could restart a count another process had finished; that an
interrupt after a committed save skipped deleting the entries it replaced,
leaving nothing that remembered them; and that an account id was not
checked as unused, so a repeat could take over another account or pick up
an old entry under that id.
"""
import json

import pytest

from htmail import config
from htmail.mail import accounts
from tests.test_api import headers
from tests.test_keychain_entries import ONE, TWO, Keychain, install, mailbox


class LiesAboutDeletes(Keychain):
    """Returns from every delete and keeps the entry."""

    def __init__(self):
        super().__init__()
        self.deletes = 0

    def delete_password(self, service, name):
        self.deletes += 1


def _post(client, payload):
    return client.post("/api/accounts", headers=headers(), json=payload)


class TestTheApiRequiresARevision:
    def test_an_edit_without_one_is_refused(self, client):
        saved = accounts.save_account(mailbox(ONE))
        response = _post(client, {**mailbox(TWO), "id": saved["id"]})
        assert response.status_code == 400
        assert "revision" in response.get_json()["error"]
        assert accounts.get_account(saved["id"])["host"] == ONE

    def test_an_edit_with_the_current_one_goes_through(self, client):
        saved = accounts.save_account(mailbox(ONE))
        response = _post(client, {**mailbox(TWO), "id": saved["id"],
                                  "revision": saved["revision"]})
        assert response.status_code == 200
        assert accounts.get_account(saved["id"])["host"] == TWO

    def test_a_new_account_needs_none(self, client):
        response = _post(client, mailbox(ONE))
        assert response.status_code == 200

    def test_a_delete_without_one_is_refused(self, client):
        saved = accounts.save_account(mailbox(ONE))
        response = client.delete(f"/api/accounts/{saved['id']}",
                                 headers=headers())
        assert response.status_code == 400
        assert "revision" in response.get_json()["error"]
        assert [a["id"] for a in accounts.list_accounts()] == [saved["id"]]


class TestADeleteGivenUpOn:
    def _given_up(self, monkeypatch):
        keychain = install(monkeypatch, LiesAboutDeletes())
        keychain.store[(accounts.SERVICE, "old:entry")] = "old-secret"
        accounts._forget(["old:entry"])
        for _ in range(accounts.MAX_DELETE_ATTEMPTS + 3):
            accounts.list_accounts()
        return keychain

    def test_is_kept_on_record_and_not_retried(self, monkeypatch):
        keychain = self._given_up(monkeypatch)
        attempts = keychain.deletes
        accounts.list_accounts()
        assert keychain.deletes == attempts
        assert accounts.MAX_DELETE_ATTEMPTS <= attempts
        assert accounts.pending_deletes.load() == {
            "old:entry": accounts.MAX_DELETE_ATTEMPTS}

    def test_is_shown_to_the_user(self, monkeypatch, client):
        self._given_up(monkeypatch)
        listed = client.get("/api/accounts", headers=headers()).get_json()
        assert listed["unremoved_keychain_entries"] == ["old:entry"]

    def test_is_dropped_once_removed_by_hand(self, monkeypatch):
        keychain = self._given_up(monkeypatch)
        keychain.store.clear()
        accounts.list_accounts()
        assert accounts.pending_deletes.load() == {}
        assert accounts.unremoved_keychain_entries() == []

    def test_the_page_shows_them(self):
        script = config.__file__.rsplit("/", 1)[0] + "/static/send.js"
        with open(script, encoding="utf-8") as handle:
            assert "unremoved_keychain_entries" in handle.read()


def test_a_name_held_in_memory_keeps_the_count_on_file(monkeypatch):
    keychain = install(monkeypatch, LiesAboutDeletes())
    keychain.store[(accounts.SERVICE, "old:entry")] = "old-secret"
    limit = accounts.MAX_DELETE_ATTEMPTS
    accounts.pending_deletes.save({"old:entry": limit})
    monkeypatch.setattr(accounts, "_UNRECORDED", {"old:entry"})
    accounts.list_accounts()
    assert keychain.deletes == 0
    assert accounts.pending_deletes.load() == {"old:entry": limit}


class TestAnInterruptAfterTheCommit:
    def _interrupt_the_cleanup(self, monkeypatch, keychain):
        def interrupted(names):
            raise KeyboardInterrupt

        monkeypatch.setattr(accounts, "_forget", interrupted)

    def test_a_save_leaves_the_replaced_entry_on_record(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            self._interrupt_the_cleanup(patched, keychain)
            with pytest.raises(KeyboardInterrupt):
                accounts.save_with_password(
                    {**mailbox(ONE), "id": saved["id"],
                     "revision": saved["revision"]}, "pw-two")
        assert accounts.get_credentials(saved["id"])[1] == "pw-two"
        accounts.list_accounts()
        assert list(keychain.store.values()) == ["pw-two"]

    def test_a_delete_leaves_the_entry_on_record(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            self._interrupt_the_cleanup(patched, keychain)
            with pytest.raises(KeyboardInterrupt):
                accounts.delete_account(saved["id"])
        accounts.list_accounts()
        assert keychain.store == {}

    def test_a_password_store_leaves_the_old_entry_on_record(self,
                                                             monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
        with pytest.MonkeyPatch.context() as patched:
            self._interrupt_the_cleanup(patched, keychain)
            with pytest.raises(KeyboardInterrupt):
                accounts.set_password(saved["id"], "pw-two")
        accounts.list_accounts()
        assert list(keychain.store.values()) == ["pw-two"]


class TestAccountIds:
    def test_a_repeated_id_does_not_replace_another_account(self,
                                                            monkeypatch):
        first = accounts.save_account(mailbox(ONE))
        fixed = first["id"]

        class Repeats:
            hex = fixed + "0" * 20

        monkeypatch.setattr(accounts.uuid, "uuid4", lambda: Repeats())
        with pytest.raises(accounts.AccountError):
            accounts.save_account(mailbox(TWO))
        assert accounts.get_account(fixed)["host"] == ONE

    def test_a_new_account_never_reads_a_bare_id_entry(self, monkeypatch):
        keychain = install(monkeypatch, Keychain())
        saved = accounts.save_account(mailbox(ONE))
        # Left behind under the bare id by a version before per-password
        # entries, for an account of the same id deleted long ago.
        keychain.store[(accounts.SERVICE, saved["id"])] = "old-secret"
        assert accounts.get_credentials(saved["id"])[1] is None

    def test_an_id_still_awaiting_cleanup_is_not_reused(self, monkeypatch):
        install(monkeypatch, Keychain())
        accounts.pending_deletes.save({"abc123abc123": 0})

        ids = iter(["abc123abc123" + "0" * 20, "def456def456" + "0" * 20])

        class Next:
            def __init__(self):
                self.hex = next(ids)

        monkeypatch.setattr(accounts.uuid, "uuid4", Next)
        saved = accounts.save_account(mailbox(ONE))
        assert saved["id"] == "def456def456"


def test_a_legacy_record_still_reads_its_bare_id_entry(monkeypatch):
    keychain = install(monkeypatch, Keychain())
    path = config.accounts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**mailbox(ONE), "id": "legacy123456"}]))
    keychain.store[(accounts.SERVICE, "legacy123456")] = "legacy-pw"
    assert accounts.get_credentials("legacy123456")[1] == "legacy-pw"
