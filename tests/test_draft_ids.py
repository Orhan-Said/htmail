"""The Message-IDs htmail made, kept on disk for both front ends.

A supplied Message-ID is reused only by the account and address it was
made for. Kept in memory, that record was lost on every restart of the MCP
server, which then refused the very id its last error told the caller to
resend under.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from htmail import config
from htmail.mail import draft_ids

ROOT = Path(__file__).resolve().parent.parent

ALICE = {"id": "acct-alice", "from_addr": "alice@example.com"}
BOB = {"id": "acct-bob", "from_addr": "bob@example.com"}
MID = "<0123456789abcdef@example.com>"


def test_an_id_belongs_to_the_account_and_address_that_made_it():
    draft_ids.remember(MID, ALICE)
    assert draft_ids.made_for(MID, ALICE) is True
    assert draft_ids.made_for(MID, BOB) is False
    assert draft_ids.made_for(MID, {**ALICE, "from_addr": "a2@example.com"}) \
        is False
    assert draft_ids.made_for("<other@example.com>", ALICE) is False


def test_nothing_is_known_until_an_id_is_remembered():
    assert draft_ids.made_for(MID, ALICE) is False
    assert not config.message_ids_path().exists()


def test_a_fresh_process_still_knows_the_id():
    draft_ids.remember(MID, ALICE)
    script = ("import sys\nfrom htmail.mail import draft_ids\n"
              f"sys.exit(0 if draft_ids.made_for({MID!r}, {ALICE!r}) else 3)")
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr


def test_old_ids_are_dropped_when_a_new_one_is_remembered(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(draft_ids.time, "time", lambda: now[0])
    draft_ids.remember(MID, ALICE)
    now[0] += draft_ids.KEEP_SECONDS + 1
    draft_ids.remember("<newer@example.com>", ALICE)
    assert draft_ids.made_for(MID, ALICE) is False
    assert draft_ids.made_for("<newer@example.com>", ALICE) is True


def test_recent_ids_are_never_dropped_however_many_there_are():
    # An in-memory registry capped at 4096 dropped the oldest, including an
    # id the caller had just been told to resend under.
    now = time.time()
    entries = {f"<{i}@example.com>": {"account": ALICE["id"],
                                      "from": ALICE["from_addr"], "at": now}
               for i in range(5000)}
    config.message_ids_path().write_text(json.dumps(entries),
                                         encoding="utf-8")
    draft_ids.remember(MID, ALICE)
    assert draft_ids.made_for("<0@example.com>", ALICE) is True
    assert len(json.loads(config.message_ids_path().read_text())) == 5001


def test_a_damaged_file_is_treated_as_knowing_nothing():
    config.message_ids_path().write_text("{not json", encoding="utf-8")
    assert draft_ids.made_for(MID, ALICE) is False
    draft_ids.remember(MID, ALICE)
    assert draft_ids.made_for(MID, ALICE) is True


@pytest.mark.skipif(os.name == "nt", reason="no POSIX modes on Windows")
def test_the_file_is_owner_only():
    draft_ids.remember(MID, ALICE)
    assert config.message_ids_path().stat().st_mode & 0o777 == 0o600


def test_an_expired_id_is_refused_before_anything_prunes_it():
    old = time.time() - draft_ids.KEEP_SECONDS - 60
    config.message_ids_path().write_text(json.dumps({
        MID: {"account": ALICE["id"], "from": ALICE["from_addr"],
              "at": old}}), encoding="utf-8")
    assert draft_ids.made_for(MID, ALICE) is False


def test_each_account_keeps_only_its_newest_ids(monkeypatch):
    monkeypatch.setattr(draft_ids, "MAX_PER_ACCOUNT", 5)
    now = time.time()
    entries = {f"<{i}@example.com>": {"account": ALICE["id"],
                                      "from": ALICE["from_addr"],
                                      "at": now - 100 + i}
               for i in range(8)}
    entries["<bob@example.com>"] = {"account": BOB["id"],
                                    "from": BOB["from_addr"], "at": now - 500}
    config.message_ids_path().write_text(json.dumps(entries),
                                         encoding="utf-8")
    draft_ids.remember(MID, ALICE)
    kept = json.loads(config.message_ids_path().read_text())
    alice = sorted(k for k, v in kept.items() if v["account"] == ALICE["id"])
    assert alice == sorted([MID, "<4@example.com>", "<5@example.com>",
                            "<6@example.com>", "<7@example.com>"])
    assert "<bob@example.com>" in kept


def test_a_malformed_entry_is_dropped_rather_than_breaking_writes():
    config.message_ids_path().write_text(json.dumps({
        "<bad@example.com>": {"account": ALICE["id"],
                              "from": ALICE["from_addr"], "at": "yesterday"},
        "<worse@example.com>": "not an entry"}), encoding="utf-8")
    draft_ids.remember(MID, ALICE)
    assert set(json.loads(config.message_ids_path().read_text())) == {MID}
    assert draft_ids.made_for("<bad@example.com>", ALICE) is False


@pytest.mark.parametrize("supplied", ["0123456789abcdef@example.com",
                                      "  <0123456789abcdef@example.com> "])
def test_an_id_is_recognised_however_it_is_bracketed(supplied):
    # The web app looked the id up as sent and the MCP server as the
    # message carried it, bracketed, so the two disagreed.
    draft_ids.remember(MID, ALICE)
    assert draft_ids.made_for(supplied, ALICE) is True


@pytest.mark.parametrize("owner", [[], {}, None, 7])
def test_an_entry_with_a_malformed_owner_is_dropped(owner):
    config.message_ids_path().write_text(json.dumps({
        "<bad@example.com>": {"account": owner, "from": "a@example.com",
                              "at": time.time()}}), encoding="utf-8")
    draft_ids.remember(MID, ALICE)
    assert set(json.loads(config.message_ids_path().read_text())) == {MID}


@pytest.mark.parametrize("at", [time.time() + 2 * 30 * 24 * 3600, 10 ** 1000])
def test_a_future_or_huge_timestamp_is_not_honoured(at):
    config.message_ids_path().write_text(
        f'{{"{MID}": {{"account": "{ALICE["id"]}", '
        f'"from": "{ALICE["from_addr"]}", "at": {at!r}}}}}',
        encoding="utf-8")
    assert draft_ids.made_for(MID, ALICE) is False
    draft_ids.remember("<fresh@example.com>", ALICE)
    assert draft_ids.made_for("<fresh@example.com>", ALICE) is True


def test_the_id_just_recorded_is_never_capped_away(monkeypatch):
    monkeypatch.setattr(draft_ids, "MAX_PER_ACCOUNT", 3)
    now = time.time()
    entries = {f"<{i}@example.com>": {"account": ALICE["id"],
                                      "from": ALICE["from_addr"],
                                      "at": now + 30}
               for i in range(3)}
    config.message_ids_path().write_text(json.dumps(entries),
                                         encoding="utf-8")
    draft_ids.remember(MID, ALICE)
    kept = json.loads(config.message_ids_path().read_text())
    assert MID in kept
    assert sum(v["account"] == ALICE["id"] for v in kept.values()) == 3
