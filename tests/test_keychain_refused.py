"""A keychain that holds a password and does not give it.

The user said no at the prompt, or the keychain is locked. htmail answered
"No password is stored", and the password looked lost.
"""
import pytest

from htmail import app as app_module
from htmail.mail import accounts

REFUSED = "did not let htmail read the saved password"


class Keychain:
    def __init__(self):
        self.entries, self.refuses = {}, False

    def set_password(self, service, name, password):
        self.entries[name] = password

    def get_password(self, service, name):
        if self.refuses:
            raise RuntimeError("User canceled the operation")
        return self.entries.get(name)

    def delete_password(self, service, name):
        del self.entries[name]


@pytest.fixture
def keychain(monkeypatch):
    fake = Keychain()
    monkeypatch.setattr(accounts, "_keyring", fake)
    return fake


def saved(password="pw"):
    return accounts.save_with_password({
        "label": "Work", "host": "smtp.example.com", "port": 587,
        "user": "me@example.com", "from_addr": "me@example.com"},
        password)[0]


def test_a_refused_read_is_not_a_missing_password(keychain):
    account = saved()
    keychain.refuses = True
    with pytest.raises(accounts.KeychainRefused, match=REFUSED):
        accounts.get_credentials(account["id"])
    keychain.refuses = False
    assert accounts.get_credentials(account["id"])[1] == "pw"


def test_an_account_without_a_password_does_not_ask_the_keychain(keychain):
    account = saved(password=None)
    keychain.refuses = True
    assert accounts.get_credentials(account["id"])[1] is None


def test_an_entry_that_is_gone_is_a_missing_password(keychain):
    account = saved()
    keychain.entries.clear()
    assert accounts.get_credentials(account["id"])[1] is None


def test_a_refusal_for_an_older_version_is_read_again(keychain, monkeypatch):
    """The account got a new password while the old one was refused."""
    account = saved()
    real = accounts._keyring.get_password
    refusals = iter([True])

    def get_password(service, name):
        if next(refusals, False):
            accounts.set_password(account["id"], "pw-new")
            raise RuntimeError("User canceled the operation")
        return real(service, name)

    monkeypatch.setattr(keychain, "get_password", get_password)
    assert accounts.get_credentials(account["id"])[1] == "pw-new"


def test_the_page_says_so(client, keychain):
    account = saved()
    keychain.refuses = True
    response = client.post(
        f"/api/accounts/{account['id']}/test",
        headers={"X-HTMail-Token": app_module.SESSION_TOKEN})
    assert response.status_code == 400
    assert REFUSED in response.get_json()["error"]
