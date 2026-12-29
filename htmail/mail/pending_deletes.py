"""Keychain entries htmail tried to delete and could not.

An entry no account record names is never read, but it still holds a
password in the user's keychain. A locked keychain refuses deletes, and
giving up on those for good left the password of a store refused with
"nothing was changed" in the keychain indefinitely. The names wait here,
in the data directory, until a later delete succeeds.

Only names are kept, never passwords, each with the number of times a
retry has failed, so one the keychain will never delete is given up on.
Callers hold the data directory lock: these functions read and write the
file and nothing else.
"""
import json

from htmail import config
from htmail.mail.private_file import write_private


def load() -> dict[str, int]:
    """Each waiting name and how many retries of it have failed."""
    try:
        data = json.loads(config.keychain_pending_path().read_text(
            encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    if isinstance(data, list):         # names only, as first written
        data = dict.fromkeys(data, 0)
    if not isinstance(data, dict):
        return {}
    return {name: count for name, count in data.items()
            if isinstance(name, str) and isinstance(count, int)
            and not isinstance(count, bool)}


def save(waiting: dict[str, int]) -> None:
    payload = (json.dumps(dict(sorted(waiting.items()))) + "\n").encode(
        "utf-8")
    write_private(config.keychain_pending_path(), payload)
