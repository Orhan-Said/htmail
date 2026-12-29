"""The app and the MCP server must agree about keyring.

They read the same accounts file. A copy of htmail with the keyring package
keeps passwords in the keychain, and moves into it any it finds in the file;
a copy without keyring reads only the file. So when only one of the two has
keyring, the other cannot see the passwords. The first two tests pin that,
in each direction. The last pins the install commands in the README, the
skill and the changelog to asking for keyring with the server, as the
README asks for it with the app.
"""
import json
import re

import pytest

from htmail.mail import accounts
from tests.paths import REPO_ROOT
from tests.test_skill import CODE_SPAN, commands

PASSWORD = "app-specific-password"
DOCS = ["README.md", "skills/htmail/SKILL.md", "CHANGELOG.md"]
JSON_BLOCK = re.compile(r"^```json\n(.*?)^```", re.DOTALL | re.MULTILINE)
SPEC = re.compile(r"htmail\[([a-z,]+)\]")


class Keychain:
    def __init__(self):
        self.entries = {}

    def set_password(self, service, name, password):
        self.entries[(service, name)] = password

    def get_password(self, service, name):
        return self.entries.get((service, name))

    def delete_password(self, service, name):
        self.entries.pop((service, name), None)


def an_account() -> dict:
    return {"label": "Work", "host": "smtp.example.com", "port": 587,
            "user": "me", "from_addr": "me@example.com",
            "display_name": "Me", "use_starttls": True}


def test_a_copy_without_keyring_cannot_read_a_keychain_password(
        monkeypatch):
    with pytest.MonkeyPatch.context() as app:
        app.setattr(accounts, "_keyring", Keychain())
        saved, where = accounts.save_with_password(an_account(), PASSWORD)
    assert where == "keyring"
    # The server, started without keyring: the password is not in the file.
    monkeypatch.setattr(accounts, "_keyring", None)
    assert accounts.get_credentials(saved["id"])[1] is None


def test_a_copy_with_keyring_moves_a_file_password_out_of_the_file(
        monkeypatch):
    monkeypatch.setattr(accounts, "_keyring", None)
    saved, where = accounts.save_with_password(an_account(), PASSWORD)
    assert where == "file"
    # The server, started with keyring, reads it and moves it.
    with pytest.MonkeyPatch.context() as server:
        server.setattr(accounts, "_keyring", Keychain())
        assert accounts.get_credentials(saved["id"])[1] == PASSWORD
    # The app, still without keyring, has lost it.
    assert accounts.get_credentials(saved["id"])[1] is None


def server_installs(text: str) -> list[str]:
    """Each htmail[...] that a command in the text installs: in its bash
    blocks, its JSON configs, and code spans that are a pipx, uvx or
    claude command."""
    lines = [*commands(text),
             *(span for span in CODE_SPAN.findall(text)
               if span.split(" ", 1)[0] in {"pipx", "uvx", "claude"})]
    for block in JSON_BLOCK.findall(text):
        for server in json.loads(block)["mcpServers"].values():
            lines.append(" ".join([server["command"], *server["args"]]))
    return [spec for line in lines for spec in SPEC.findall(line)
            if "mcp" in spec.split(",")]


@pytest.mark.parametrize("doc", DOCS)
def test_every_command_that_installs_the_server_asks_for_keyring(doc):
    installs = server_installs((REPO_ROOT / doc).read_text(encoding="utf-8"))
    assert installs
    assert [spec for spec in installs
            if "keyring" not in spec.split(",")] == []
