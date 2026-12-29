"""The Message-IDs htmail made for drafts, and which account made each.

A draft keeps one Message-ID from review to send, and a resend after a
send that may have arrived reuses it, so a recipient's mail system sees one
message rather than two. The id must still go out only from the account
and address it was made for: an id reviewed for one mailbox, sent from
another on the same domain, claims a sender that never wrote it.

The web app once took the caller's word for which account made an id, and
the MCP server kept its own record in memory, which a restart lost along
with the id its last error had told the caller to resend under. Both now
ask this file, in the data directory, under the data directory's lock.

An entry older than KEEP_SECONDS is no longer honoured, and is dropped from
the file when a new one is added. Each account also keeps only its newest
MAX_PER_ACCOUNT ids: generous, since an in-memory cap of 4096 across every
account once dropped an id the caller had just been told to resend under,
but bounded, because the whole file is rewritten on every id recorded. The
id just recorded is the newest, so it is never the one dropped.
"""
import heapq
import json
import math
import time

from htmail import config
from htmail.mail.data_lock import DATA_LOCK, LockTimeout
from htmail.mail.message import MessageError, bracket_id
from htmail.mail.private_file import write_private

KEEP_SECONDS = 30 * 24 * 3600
SKEW_SECONDS = 300      # a clock set back a little does not void a draft
MAX_PER_ACCOUNT = 10_000
LOCK_TIMEOUT = 10.0


def _owner(account: dict) -> dict:
    return {"account": account["id"], "from": account["from_addr"]}


def _load() -> dict:
    """Everything recorded. A damaged or missing file knows nothing, which
    only ever means a supplied id is replaced by a new one."""
    path = config.message_ids_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _current(entry, now: float) -> bool:
    """A well-formed entry made within the last KEEP_SECONDS.

    Anything else is ignored and dropped: a timestamp that was not a number,
    or an owner that was a list, once broke every later write, and one
    dated in the future stayed honoured for as long as it liked.
    """
    if not isinstance(entry, dict):
        return False
    if not all(isinstance(entry.get(k), str) for k in ("account", "from")):
        return False
    made = entry.get("at")
    if isinstance(made, bool) or not isinstance(made, int | float):
        return False
    try:
        age = now - float(made)
    except OverflowError:
        return False
    return math.isfinite(age) and -SKEW_SECONDS <= age <= KEEP_SECONDS


def made_for(message_id: str | None, account: dict) -> bool:
    """True only if htmail made this id for this account and address.

    The id is compared in the form a message carries it, bracketed and
    trimmed: the web app looked it up as sent and the MCP server as
    carried, and the two disagreed about the same id.
    """
    if not isinstance(message_id, str) or not message_id.strip():
        return False
    entry = _load().get(bracket_id(message_id))
    if not _current(entry, time.time()):
        return False
    return {k: entry.get(k) for k in ("account", "from")} == _owner(account)


def _capped(entries: dict, newest_id: str) -> dict:
    """Each account's newest MAX_PER_ACCOUNT entries, always including the
    one just recorded, whatever the timestamps of the others say."""
    by_owner: dict = {}
    for mid, entry in entries.items():
        if mid != newest_id:
            by_owner.setdefault(entry["account"], []).append((mid, entry))
    owner = entries[newest_id]["account"]
    kept = {newest_id: entries[newest_id]}
    for account, items in by_owner.items():
        room = MAX_PER_ACCOUNT - (account == owner)
        if len(items) > room:
            items = heapq.nlargest(room, items, key=lambda i: i[1]["at"])
        kept.update(items)
    return kept


def remember(message_id: str, account: dict) -> None:
    """Record an id handed to a caller, so a later send may reuse it.

    A MessageError if another htmail process holds the data directory for
    longer than LOCK_TIMEOUT: nothing has been sent at that point.
    """
    now = time.time()
    try:
        with DATA_LOCK.held(timeout=LOCK_TIMEOUT):
            kept = {mid: entry for mid, entry in _load().items()
                    if _current(entry, now)}
            newest_id = bracket_id(message_id)
            kept[newest_id] = {**_owner(account), "at": now}
            kept = _capped(kept, newest_id)
            payload = (json.dumps(kept) + "\n").encode("utf-8")
            write_private(config.message_ids_path(), payload)
    except LockTimeout:
        raise MessageError(
            "the htmail data directory is busy in another htmail window or "
            "process, so nothing was sent; try again in a moment") from None
