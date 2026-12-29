"""Keychain entries whose delete failed are deleted later.

An entry no record names is never read, but it still holds a password in
the user's keychain. A delete refused by a locked keychain was given up on
for good, so a store refused with "nothing was changed" left its password
there. Failed deletes are now remembered and tried again.
"""
from htmail.mail import accounts
from tests.test_keychain_entries import ONE, Keychain, install, mailbox


class RefusingDeletes(Keychain):
    def __init__(self):
        super().__init__()
        self.refuse_delete = True

    def delete_password(self, service, name):
        if self.refuse_delete:
            raise RuntimeError("keychain locked")
        super().delete_password(service, name)


def test_a_refused_store_is_removed_once_the_keychain_allows(monkeypatch):
    keychain = install(monkeypatch, RefusingDeletes())
    saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
    keychain.before_set = lambda: accounts.set_password(
        saved["id"], "pw-newer")
    try:
        accounts.set_password(saved["id"], "pw-older")
    except accounts.AccountChanged:
        pass
    assert "pw-older" in keychain.store.values()
    keychain.refuse_delete = False
    accounts.list_accounts()
    assert sorted(keychain.store.values()) == ["pw-newer"]
    assert accounts.get_credentials(saved["id"])[1] == "pw-newer"


def test_a_deleted_accounts_entry_is_removed_later(monkeypatch):
    keychain = install(monkeypatch, RefusingDeletes())
    saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
    accounts.delete_account(saved["id"])
    assert "pw-one" in keychain.store.values()
    keychain.refuse_delete = False
    accounts.list_accounts()
    assert keychain.store == {}


def test_an_entry_already_gone_is_not_retried_for_ever(monkeypatch):
    class MissingRaises(Keychain):
        def delete_password(self, service, name):
            if (service, name) not in self.store:
                raise RuntimeError("item not found")
            super().delete_password(service, name)

    install(monkeypatch, MissingRaises())
    saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
    accounts.save_with_password({**mailbox(ONE), "id": saved["id"]},
                                "pw-two")
    accounts.list_accounts()
    assert accounts.pending_deletes.load() == {}


def test_an_entry_a_record_names_is_never_deleted(monkeypatch):
    keychain = install(monkeypatch, Keychain())
    saved, _ = accounts.save_with_password(mailbox(ONE), "pw-one")
    (name,) = [n for _, n in keychain.store]
    accounts._remember_failed_deletes([name])
    accounts.list_accounts()
    assert accounts.get_credentials(saved["id"])[1] == "pw-one"
