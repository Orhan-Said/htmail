"""A send and a connection check use one saved version of an account.

Both read the account's settings and then, in a separate call, its password.
A save that re-pointed the account (new host, new password) between the two
reads left the handler holding the old host and the new password, so the
new server's password went to the old server: the pairing the STALE mark
exists to rule out. A second thread does the re-point here, because a lock
held by the handler's own thread would let it straight through.
"""
import threading

import pytest

from htmail import app as app_module
from htmail.mail import accounts

OLD_HOST, NEW_HOST = "smtp.old.test", "smtp.new.test"


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def set_password(self, service, name, password):
        self.store[(service, name)] = password

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        self.store.pop((service, name), None)


@pytest.fixture(params=["file", "keyring"])
def storage(request, monkeypatch):
    if request.param == "keyring":
        monkeypatch.setattr(accounts, "_keyring", FakeKeyring())
    return request.param


def headers():
    return {"Origin": "http://127.0.0.1:8000",
            "X-HTMail-Token": app_module.SESSION_TOKEN}


def a_doc():
    return {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": "Hello"}]},
            "footer": {"blocks": []}}


def settings(host, **over):
    return {"label": "l", "host": host, "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "",
            "use_starttls": True, **over}


@pytest.fixture
def seen(monkeypatch):
    """Every (host, password) pair the transport was handed."""
    pairs = []

    class Recording:
        def send(self, account, password, msg):
            pairs.append((account["host"], password))

        def check(self, account, password):
            pairs.append((account["host"], password))

    monkeypatch.setattr(app_module, "TRANSPORT", Recording())
    return pairs


def repoint_during_the_next_read(monkeypatch, account_id):
    """On the handler's first read of accounts.json, re-point the account
    from another thread and give it time to finish before carrying on."""
    real_load = accounts._load
    armed = threading.Event()
    armed.set()
    threads = []

    def load():
        records = real_load()
        if armed.is_set():
            armed.clear()
            thread = threading.Thread(
                target=accounts.save_with_password,
                args=({**settings(NEW_HOST), "id": account_id},
                      "new-secret"))
            thread.start()
            thread.join(0.5)        # finishes here unless a lock holds it
            threads.append(thread)
        return records

    monkeypatch.setattr(accounts, "_load", load)
    return threads


CONSISTENT = {(OLD_HOST, "old-secret"), (NEW_HOST, "new-secret")}


def assert_one_version(response, seen):
    """Either the old pairing or the new one went out, or nothing did.

    The keychain is read with the accounts lock released, so a request can
    land after the re-point saved the new host and before its password is
    stored. It then finds no password for the new host and refuses: an
    error, never the old host with the new password or the reverse.
    """
    if response.status_code == 200:
        assert len(seen) == 1
        assert seen[0] in CONSISTENT, seen[0]
    else:
        assert "No password is stored" in response.get_json()["error"]
        assert seen == []


@pytest.mark.usefixtures("storage")
class TestOneVersionOfTheAccount:
    def _saved(self):
        saved, _ = accounts.save_with_password(settings(OLD_HOST),
                                               "old-secret")
        return saved

    def test_send_pairs_the_host_with_its_own_password(
            self, client, seen, monkeypatch):
        saved = self._saved()
        threads = repoint_during_the_next_read(monkeypatch, saved["id"])
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": saved["id"],
            "options": {"to": "you@e.com"}})
        for thread in threads:
            thread.join(5)
        assert_one_version(r, seen)
        assert accounts.get_account(saved["id"])["host"] == NEW_HOST

    def test_a_connection_check_pairs_the_host_with_its_own_password(
            self, client, seen, monkeypatch):
        saved = self._saved()
        threads = repoint_during_the_next_read(monkeypatch, saved["id"])
        r = client.post(f"/api/accounts/{saved['id']}/test",
                        headers=headers())
        for thread in threads:
            thread.join(5)
        assert_one_version(r, seen)


class TestCredentials:
    def test_returns_the_public_account_and_its_password(self):
        saved, _ = accounts.save_with_password(settings(OLD_HOST), "pw")
        account, password = accounts.get_credentials(saved["id"])
        assert (account, password) == (accounts.get_account(saved["id"]),
                                       "pw")
        assert "password" not in account

    def test_an_account_without_a_password_gives_none(self):
        saved = accounts.save_account(settings(OLD_HOST))
        assert accounts.get_credentials(saved["id"])[1] is None

    def test_an_unknown_account_is_an_account_error(self):
        with pytest.raises(accounts.AccountError, match="not found"):
            accounts.get_credentials("nope")
