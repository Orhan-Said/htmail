"""accounts.json shared by two htmail processes at once.

The web app and the MCP server are separate processes on one HTMAIL_HOME.
A lock that only one of them can see let each overwrite the other's saves,
and let one read an account's settings and password from two different
saved versions. These tests run a real second Python process against the
same directory.
"""
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from htmail.mail import accounts

ROOT = Path(__file__).resolve().parent.parent

# The child never touches a real keychain, the same as every test here.
PRELUDE = """\
import pathlib, sys, time
from htmail.mail import accounts
accounts._keyring = None
"""


def spawn(script: str) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.Popen(
        [sys.executable, "-c", PRELUDE + textwrap.dedent(script)],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True)


def finish(child: subprocess.Popen, timeout: float = 60) -> None:
    out, err = child.communicate(timeout=timeout)
    assert child.returncode == 0, err or out


def wait_for(path: Path, child: subprocess.Popen,
             timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if child.poll() is not None:
            finish(child)
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.01)


def account(label: str, host: str = "smtp.example.com") -> dict:
    return {"label": label, "host": host, "port": 587, "user": "me",
            "from_addr": "me@example.com", "display_name": "",
            "security": "starttls"}


SAVE_MANY = """\
go = pathlib.Path({go!r})
while not go.exists():
    time.sleep(0.001)
for i in range({count}):
    accounts.save_account({{"label": "{prefix}-%d" % i,
                           "host": "smtp.example.com", "port": 587,
                           "user": "me", "from_addr": "me@example.com",
                           "display_name": "", "security": "starttls"}})
"""


def test_saves_from_two_processes_all_survive(tmp_path):
    go = tmp_path / "go"
    count = 30
    children = [spawn(SAVE_MANY.format(go=str(go), count=count, prefix=p))
                for p in ("app", "mcp")]
    go.touch()
    for child in children:
        finish(child)
    labels = sorted(a["label"] for a in accounts.list_accounts())
    assert len(labels) == 2 * count
    assert labels == sorted([f"app-{i}" for i in range(count)]
                            + [f"mcp-{i}" for i in range(count)])


def test_a_save_waits_for_another_process_holding_the_lock(tmp_path):
    held, release = tmp_path / "held", tmp_path / "release"
    child = spawn(f"""\
        with accounts._PROCESS_LOCK.held():
            pathlib.Path({str(held)!r}).touch()
            while not pathlib.Path({str(release)!r}).exists():
                time.sleep(0.01)
        """)
    wait_for(held, child)
    done = threading.Event()
    saver = threading.Thread(
        target=lambda: (accounts.save_account(account("Waited")), done.set()))
    saver.start()
    try:
        assert not done.wait(0.5), "the save ran while another process held the lock"
    finally:
        release.touch()
    saver.join(10)
    finish(child)
    assert done.is_set()
    assert [a["label"] for a in accounts.list_accounts()] == ["Waited"]


REPOINT = """\
stop = pathlib.Path({stop!r})
data = {{"id": {account_id!r}, "label": "Flip", "port": 587, "user": "me",
        "from_addr": "me@example.com", "display_name": "",
        "security": "starttls"}}
while not stop.exists():
    for host in ("smtp.one.example", "smtp.two.example"):
        accounts.save_with_password({{**data, "host": host}}, "pw-" + host)
"""


def test_settings_and_password_always_come_from_one_saved_version(
        tmp_path, monkeypatch):
    # Widen the gap between reading the settings and reading the password,
    # so a save landing between them is likely instead of rare.
    read_account = accounts.get_account

    def slow_get_account(account_id):
        found = read_account(account_id)
        time.sleep(0.005)
        return found

    monkeypatch.setattr(accounts, "get_account", slow_get_account)
    saved, _ = accounts.save_with_password(
        account("Flip", host="smtp.one.example"), "pw-smtp.one.example")
    stop = tmp_path / "stop"
    child = spawn(REPOINT.format(stop=str(stop), account_id=saved["id"]))
    mixed, reads = [], 0
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            got, password = accounts.get_credentials(saved["id"])
            reads += 1
            if password is not None and password != "pw-" + got["host"]:
                mixed.append((got["host"], password))
    finally:
        stop.touch()
    finish(child)
    assert reads > 50
    assert mixed == []


HOLD = """\
from htmail.mail.process_lock import ProcessLock
lock = ProcessLock(lambda: pathlib.Path({target!r}))
with lock.held():
    pathlib.Path({held!r}).touch()
    while not pathlib.Path({release!r}).exists():
        time.sleep(0.01)
"""


def test_a_save_gives_up_when_another_process_keeps_the_lock(
        tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "LOCK_TIMEOUT", 0.3)
    held, release = tmp_path / "held", tmp_path / "release"
    home = accounts.config.accounts_path().parent
    child = spawn(HOLD.format(target=str(home), held=str(held),
                              release=str(release)))
    try:
        wait_for(held, child)
        started = time.monotonic()
        with pytest.raises(accounts.AccountError, match="busy"):
            accounts.save_account(account("Never"))
        assert time.monotonic() - started < 3
    finally:
        release.touch()
    finish(child)


@pytest.mark.skipif(os.name == "nt",
                    reason="Windows will not rename a directory in use")
def test_a_lock_target_replaced_while_waiting_is_locked_afresh(tmp_path):
    from htmail.mail.process_lock import ProcessLock
    target = tmp_path / "home"
    target.mkdir()
    held, release = tmp_path / "held", tmp_path / "release"
    child = spawn(HOLD.format(target=str(target), held=str(held),
                              release=str(release)))
    wait_for(held, child)
    lock = ProcessLock(lambda: target)
    locked = {}

    def waiter():
        with lock.held(timeout=20):
            locked["inode"] = os.fstat(lock._fd).st_ino

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.3)            # the waiter has opened the old directory
    target.rename(tmp_path / "old-home")
    target.mkdir()
    release.touch()
    thread.join(20)
    finish(child)
    assert locked["inode"] == target.stat().st_ino


# A keychain both processes share, kept in a JSON file. Its first write
# can be held: it marks `inside`, then waits for `go` before landing.
KEYCHAIN = """\
import json, pathlib, time

class FileKeychain:
    def __init__(self, path, inside=None, go=None):
        self.path = pathlib.Path(path)
        self.inside, self.go = inside, go

    def _all(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}

    def set_password(self, service, name, password):
        if self.inside:
            pathlib.Path(self.inside).touch()
            while not pathlib.Path(self.go).exists():
                time.sleep(0.01)
            self.inside = None
        self.path.write_text(json.dumps({**self._all(), name: password}))

    def get_password(self, service, name):
        return self._all().get(name)

    def delete_password(self, service, name):
        self.path.write_text(json.dumps(
            {k: v for k, v in self._all().items() if k != name}))
"""


def test_a_late_keychain_write_in_another_process_is_never_sent(
        tmp_path, monkeypatch):
    # The other process moves a file password into the keychain, and its
    # write lands only after this one has pointed the account at a new
    # server with a new password. One entry per account let that late
    # write replace the new password, and the old server's went to the new.
    shared = {}
    exec(KEYCHAIN, shared)  # noqa: S102 - the same class the child runs
    store = tmp_path / "keychain.json"
    saved, _ = accounts.save_with_password(account("Work", "smtp.one.test"),
                                           "pw-one")
    inside, go = tmp_path / "inside", tmp_path / "go"
    child = spawn(KEYCHAIN + f"""
accounts._keyring = FileKeychain({str(store)!r}, {str(inside)!r},
                                 {str(go)!r})
accounts.migrate_plaintext()
""")
    wait_for(inside, child)
    monkeypatch.setattr(accounts, "_keyring", shared["FileKeychain"](store))
    accounts.save_with_password(
        {**account("Work", "smtp.two.test"), "id": saved["id"]}, "pw-two")
    go.touch()
    finish(child)
    found, password = accounts.get_credentials(saved["id"])
    assert (found["host"], password) == ("smtp.two.test", "pw-two")
