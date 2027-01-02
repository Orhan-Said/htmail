"""SMTP accounts. Settings live in a JSON file; the password goes to the OS
keychain when `keyring` is installed and to that same file when it is not."""
import contextlib
import json
import uuid

from htmail import config
from htmail.mail import pending_deletes
from htmail.mail.account_fields import (  # noqa: F401 - part of this API
    LOOPBACK_HOSTS,
    PROVIDERS,
    SECURITY_MODES,
    AccountError,
    security_of,
    validated,
)
from htmail.mail.data_lock import DATA_LOCK, LockTimeout
from htmail.mail.private_file import write_private

try:  # optional dependency, detected once at import
    import keyring as _keyring
except Exception:  # noqa: BLE001  # pragma: no cover - a broken backend raises anything
    _keyring = None

SERVICE = "htmail"
# Set on a record when it is pointed at a new server or user. The keychain
# entry may still hold the previous server's password: a locked keychain
# refuses the delete, and keyring's null backend accepts it and does nothing,
# so a delete that returns proves nothing. While it is set the keychain is
# never read for that account, and only a new password stored there clears it.
STALE = "keychain_stale"
# Counts the saved versions of a record. Every write that changes a record
# raises it, so a reader that let go of the lock can tell whether the record
# it started from is still the one on disk -- even after a re-point there
# and back that leaves every other field as it was. It is public: the
# account form sends back the revision it was loaded from, and a save from
# an older one is refused (see save_with_password).
REVISION = "revision"
# The keychain entry holding the account's current password. Each password
# stored gets an entry of its own, named here only once the record is saved
# with it. Keychain writes run with the lock released, and when every
# password for an account shared one entry, a write that landed late -- a
# migration, or a password refused for a server the account had just left
# -- replaced the newer password, which was then read back and sent. A late
# write now lands in an entry no record names. A record without this field
# was saved by an earlier version, which kept the password under the
# account id itself.
ENTRY = "keychain_entry"
PRIVATE_FIELDS = frozenset({"password", STALE, ENTRY})
# What a stored password depends on: the mailbox it is for, and whatever
# already holds a password. A store is refused if any of these changed
# while its keychain entry was written, or the security mode: a password
# typed for one port and mode must not go out over another. A rename is not
# a reason.
CREDENTIAL_FIELDS = ("host", "port", "user", "password", STALE, ENTRY)

# Every change to accounts.json reads the file, changes the list and writes
# it back, and two saves at once lost one of them. Flask serves requests on
# threads, and the MCP server is a second process on the same file, so the
# lock is held across processes.
#
# No keychain call is made while it is held. A keychain call can wait on a
# macOS prompt for as long as the user leaves it, and held across that, one
# front end's prompt froze the other. Deleting is safe outside it too: an
# entry is deleted only once no record names it, and no entry is ever
# written again after it is first stored (see ENTRY).
_PROCESS_LOCK = DATA_LOCK
LOCK_TIMEOUT = 10.0     # seconds; then the caller is told to try again
_ATTEMPTS = 5           # re-reads when the record changes during a keychain read


class AccountsBusy(AccountError):
    """Another htmail process or request kept the accounts file locked."""


class AccountChanged(AccountError):
    """The account was saved again while a password for it was being
    stored. Nothing was changed: the newer save stands."""

    def __init__(self):
        super().__init__(
            "the account was saved again, in another window or process, "
            "while this was being stored, so nothing was changed; reload "
            "and try again")


class KeychainRefused(AccountError):
    """The keychain is locked, or the user said no at its prompt. The
    password is still there, so this is not an account without one."""

    def __init__(self):
        super().__init__(
            "Your system keychain did not let htmail read the saved "
            "password. Unlock the keychain or allow htmail to use it, and "
            "try again. If that does not help, enter the password again in "
            "the account settings.")


@contextlib.contextmanager
def _locked():
    # Only taking the lock can time out; a holder takes it again at once.
    try:
        with _PROCESS_LOCK.held(timeout=LOCK_TIMEOUT):
            yield
    except LockTimeout:
        raise AccountsBusy(
            "the accounts file is busy in another htmail window or process; "
            "try again in a moment") from None



def keyring_installed() -> bool:
    return _keyring is not None


def storage_mode() -> str:
    """Where passwords actually live right now.

    Reporting "keyring" merely because the package imports was misleading: a
    locked keychain leaves the password in the file while the interface tells
    the user it is in their keychain.
    """
    if _keyring is None:
        return "file"
    if any(r.get("password") for r in _load()):
        return "file"      # migration has not happened, or could not
    return "keyring"


def migrate_plaintext() -> int:
    """Move every file-mode password into the keychain.

    Run whenever accounts are listed, so a user who installs keyring and never
    sends again does not keep plaintext on disk while the app reports
    "keyring" mode.

    Each password goes to a new keychain entry with the lock released; the
    record is pointed at it, and its file copy dropped, only if the record is
    unchanged since it was read. Otherwise the new entry is deleted and the
    file copy stays, and since a file copy wins, nothing is lost: the move is
    simply tried again next time.
    """
    if _keyring is None:
        return 0
    _retry_failed_deletes()
    with _locked():
        pending = [r for r in _load() if r.get("password")]
    staged = []
    entry = None
    try:
        for record in pending:
            entry = _new_entry(record["id"])
            if not _keychain_store(entry, record["password"]):
                # A locked keychain is ordinary on macOS. This is an
                # opportunistic improvement on a read path: if it cannot
                # run, the password stays where it already was and the app
                # carries on. Raising here would turn "open the accounts
                # screen" into a 500.
                _forget([entry])
                entry = None
                break
            staged.append((record, entry))
            entry = None
    except BaseException:
        # Nothing names these yet: no record has been written.
        _forget([e for _, e in staged] + ([entry] if entry else []))
        raise
    if not staged:
        return 0
    moves, dropped = {}, []
    try:
        # All of them in one write, under one hold of the lock.
        with _locked():
            records = _load()
            on_disk = {r["id"]: r for r in records}
            moves = {record["id"]: {**_public(record), ENTRY: entry}
                     for record, entry in staged
                     if on_disk.get(record["id"]) == record}
            if moves:
                dropped = _write([moves.get(r["id"], r) for r in records])
    except BaseException as exc:
        # The batch write may have failed after its rename, so the file
        # decides which entries were saved, not the exception.
        kept = sum(_discard_unless_named(record["id"], entry)
                   for record, entry in staged)
        if isinstance(exc, OSError):
            return kept     # a password not moved is still in the file
        raise
    _forget([entry for record, entry in staged if record["id"] not in moves]
            + dropped)
    return len(moves)


def _load() -> list[dict]:
    path = config.accounts_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AccountError(f"{path} is not valid JSON: {exc}") from exc
    return data if isinstance(data, list) else []


def _write(records: list[dict]) -> list[str]:
    """Put the list on disk, raising the revision of each record it changes.

    Callers hold the lock and pass records with or without a revision; the
    one on disk decides. write_private says how the file is replaced: one
    failed save on a full disk once left accounts.json empty, every account
    and every file-mode password gone.

    Returns the keychain entries the records on disk named and these do
    not, for the caller to delete once its save is done (_forget). They are
    queued in keychain_pending.json first, before the rename: deleted only
    after it, an interrupt in between once left a password in the keychain
    that nothing remembered. If the rename fails they are still named, and
    the next retry drops them from the queue unread.

    A record from before per-password entries (no ENTRY field) may have a
    password under its bare id even while marked stale, so that id goes too
    once the record is deleted or names an entry: a null keychain backend
    once "deleted" it while the real one kept it.
    """
    old = _load()
    on_disk = {r["id"]: r for r in old}
    revised = [_revised(r, on_disk.get(r["id"])) for r in records]
    dropped = []
    if _keyring is not None:
        after = {r["id"]: r for r in revised}
        retired = {r["id"] for r in old if ENTRY not in r
                   and ENTRY in after.get(r["id"], {ENTRY: None})}
        dropped = sorted(retired | (_named_entries(old)
                                    - _named_entries(revised)))
    if dropped:
        pending_deletes.save({**dict.fromkeys(dropped, 0), **_waiting()})
    payload = (json.dumps(revised, indent=2) + "\n").encode("utf-8")
    write_private(config.accounts_path(), payload)
    return dropped


def _revised(record: dict, before: dict | None) -> dict:
    fields = {k: v for k, v in record.items() if k != REVISION}
    if before is None:
        return {**fields, REVISION: 1}
    revision = before.get(REVISION, 0)
    if fields == {k: v for k, v in before.items() if k != REVISION}:
        return {**fields, REVISION: revision}
    return {**fields, REVISION: revision + 1}


def _public(record: dict) -> dict:
    # A record saved before revisions existed reads as revision 0, as
    # _revised counts it, so a form loaded from it still sends one back.
    return {REVISION: 0, **{k: v for k, v in record.items()
                            if k not in PRIVATE_FIELDS}}


def _record(account_id: str) -> dict | None:
    return next((r for r in _load() if r["id"] == account_id), None)


def _replace(record: dict) -> list[str]:
    """Write one record over the saved one with its id. Caller holds the
    lock."""
    return _write([record if r["id"] == record["id"] else r
                   for r in _load()])


def _new_entry(account_id: str) -> str:
    return f"{account_id}:{uuid.uuid4().hex}"


_ID_ATTEMPTS = 5


def _unused_id(proposed: str) -> str:
    """Caller holds the lock. An id no account has and no keychain entry
    awaiting deletion starts with: a new account given a repeated id once
    replaced the account that had it, or read the login left under it."""
    taken = ({r["id"] for r in _load()}
             | {name.split(":")[0] for name in _waiting()})
    for _ in range(_ID_ATTEMPTS):
        if proposed not in taken:
            return proposed
        proposed = uuid.uuid4().hex[:12]
    raise AccountError("could not pick an unused account id; try again")


def _discard_unless_named(account_id: str, entry: str) -> bool:
    """Clean up a staged entry after an exception, unless it was saved.

    The rename that saves a record comes before the directory sync, so an
    exception from a save does not mean the record was not saved. Deleting
    the entry regardless once left a saved record naming an entry that was
    gone. The file is read without the lock: it is replaced in one rename,
    and only this call can name a new entry. If it cannot be read, the
    entry stays: a password left behind is better than a login lost.
    """
    try:
        named = (_record(account_id) or {}).get(ENTRY) == entry
    except Exception:  # noqa: BLE001 - unreadable: keep the entry
        return True
    if not named:
        _forget([entry])
    return named


def _live_entry(record: dict | None) -> str | None:
    """The keychain entry this record's password is read from, if any."""
    if record is None or record.get(STALE):
        return None
    if ENTRY in record:     # None on a record that never had a password
        return record[ENTRY]
    # Written before per-password entries: its password, if any, is under
    # the bare id. A record this version writes always carries ENTRY, so a
    # new account never reads an entry left under a reused id.
    return record["id"]


def _forget(names) -> None:
    """Delete keychain entries no record names any more.

    An entry no record names is never read, so nothing waits on this. A
    delete the keychain refuses -- it is locked -- is remembered and tried
    again later (see pending_deletes).
    """
    if _keyring is None or not names:
        return
    gone = {name for name in names if _delete(name)}
    _settle(done=gone, failed=set(names) - gone)


def _delete(name: str) -> bool:
    """True once the entry is gone, as read back after the delete.

    Neither outcome of the delete itself proves anything: keyring raises
    both for "nothing to delete" and for "the keychain is locked", and a
    backend may return normally and keep the entry.
    """
    try:
        _keyring.delete_password(SERVICE, name)
    except Exception:  # noqa: BLE001, S110 - any outcome: read back below
        pass
    try:
        return _keyring.get_password(SERVICE, name) is None
    except Exception:  # noqa: BLE001 - unreadable too: try again later
        return False


def _absent(name: str) -> bool:
    try:
        return _keyring.get_password(SERVICE, name) is None
    except Exception:  # noqa: BLE001 - unreadable: not known to be gone
        return False


MAX_DELETE_ATTEMPTS = 20     # retries of one delete before giving up on it
# Failed deletes that could not be written to keychain_pending.json either.
# Kept for this process's next retry rather than forgotten.
_UNRECORDED: set[str] = set()


def _remember_failed_deletes(names) -> None:
    _settle(done=(), failed=set(names))


def _waiting() -> dict[str, int]:
    """Caller holds the lock. A count on file wins over a name held in
    memory, so one cannot restart a count another process has run up."""
    return {**dict.fromkeys(_UNRECORDED, 0), **pending_deletes.load()}


def _settle(done, failed, retried=()) -> None:
    """Record what deletes did: names `done` leave the queue, `failed` ones
    join it, and each name `retried` and still there counts one more
    failure."""
    try:
        with _locked():
            current = _waiting()
            settled = {name: count + (name in retried) for name, count
                       in {**dict.fromkeys(failed, 0), **current}.items()
                       if name not in done}
            if settled != pending_deletes.load():
                pending_deletes.save(settled)
        _UNRECORDED.difference_update(current)
    except (AccountError, OSError):
        _UNRECORDED.update(set(failed) - set(done))


def unremoved_keychain_entries() -> list[str]:
    """Entries htmail gave up deleting, for the user to remove by hand.

    Each holds a password no account uses. Forgetting them silently left
    that password in the keychain with nothing to say it was there.
    """
    try:
        waiting = pending_deletes.load()
    except OSError:
        return []
    return sorted(name for name, count in waiting.items()
                  if count >= MAX_DELETE_ATTEMPTS)


def _named_entries(records) -> set[str]:
    return ({r[ENTRY] for r in records if r.get(ENTRY)}
            | {_live_entry(r) for r in records} - {None})


def _retry_failed_deletes() -> None:
    """Try again to delete entries an earlier delete left behind.

    An entry a record names is never deleted, whatever the list says. Names
    are never reused -- each password gets a new entry, and a new account
    gets an id no record and no waiting name uses (_unused_id) -- so one
    that no record names now never will be.

    One the keychain has refused MAX_DELETE_ATTEMPTS times is no longer
    deleted, only read, so it leaves the list once removed by hand; until
    then the app shows it (unremoved_keychain_entries).
    """
    try:
        with _locked():
            waiting = _waiting()
            if not waiting:
                return
            named = _named_entries(_load())
    except (AccountError, OSError):
        return
    left = {name: count for name, count in waiting.items()
            if name not in named}
    due = {name for name, count in left.items()
           if count < MAX_DELETE_ATTEMPTS}
    gone = ({name for name in due if _delete(name)}
            | {name for name in left.keys() - due if _absent(name)})
    _settle(done=gone | named, failed=(), retried=due - gone)


def _keychain_read(name: str) -> tuple[str | None, bool]:
    """The password, if there is one, and whether the keychain refused."""
    try:
        return _keyring.get_password(SERVICE, name), False
    except Exception:  # noqa: BLE001 - a backend raises anything
        return None, True


def _mailbox(record: dict) -> tuple[str, str]:
    """What a stored password belongs to: a user on a server."""
    return record.get("host"), record.get("user")


def _keychain_store(name: str, password: str) -> bool:
    """Write to the keychain and read it back. True only when it kept it.

    keyring's null backend returns normally from every call and stores
    nothing, so a write that does not raise is not proof the password is
    there. Trusting it lost a migrated password and cleared a stale mark
    with the old server's password still in the real keychain.

    On False the caller still deletes the entry: a write that raised may
    have landed, and a keychain too locked to read cannot say. One never
    written leaves the queue at the first retry that can read.
    """
    try:
        _keyring.set_password(SERVICE, name, password)
        return _keyring.get_password(SERVICE, name) == password
    except Exception:  # noqa: BLE001 - any backend error means not stored
        return False


def list_accounts(*, migrate: bool = True) -> list[dict]:
    """Every account, without its password. Listing also moves passwords
    from the file into the keychain unless `migrate` is false, for a
    caller that has promised to change nothing.

    This and get_account read without the lock: the file is replaced in one
    rename, so a read sees one whole version. They are for display. Anything
    that connects needs the settings and the password together, and gets
    them from get_credentials."""
    if migrate:
        migrate_plaintext()
    return [_public(r) for r in _load()]


def get_account(account_id: str) -> dict:
    for record in _load():
        if record["id"] == account_id:
            return _public(record)
    raise AccountError(f"account not found: {account_id}")


def get_credentials(account_id: str) -> tuple[dict, str | None]:
    """The account's settings and its password, from one saved version.

    Anything that connects needs both, and read in two calls a re-point
    could land between them: the old host with the new server's password.
    The record is read under the lock and the keychain with it released;
    then the record is read again, and if any saved version came in
    between, all of it is read again.

    A password in the file wins. It is only ever written there when the
    keychain was missing or refused, and a successful keychain write removes
    it, so a file copy is always the newer one -- the keychain may still
    hold the password it replaced. While it is there, try to move it across.

    Falls back to the file even when keyring is installed: a locked keychain
    is ordinary, and without this, installing keyring would break sending for
    anyone whose password had not migrated yet -- reporting "no password
    stored" while it sat in accounts.json. With no file copy either, a
    keychain that refuses is a KeychainRefused, not a missing password.
    """
    for _ in range(_ATTEMPTS):
        with _locked():
            record = _record(account_id)
        if record is None:
            raise AccountError(f"account not found: {account_id}")
        if record.get("password") is not None:
            # Moving it may save the record again, so what is returned is
            # read after the move: a new revision, and perhaps the
            # password from the keychain on the next pass.
            migrate_plaintext()
            with _locked():
                current = _record(account_id)
            if current is not None and current.get("password") is not None:
                return _public(current), current["password"]
            continue
        if _keyring is None or record.get(STALE):
            # A stale keychain entry may hold the previous server's
            # password, so it is never read. The mark stays until a new
            # password is stored for this server.
            return _public(record), None
        name = _live_entry(record)
        password, refused = _keychain_read(name) if name else (None, False)
        with _locked():
            unchanged = _record(account_id) == record
        if unchanged and refused:
            raise KeychainRefused
        if unchanged:
            return _public(record), password
    raise AccountsBusy("the account kept changing while its password was "
                       "read; try again in a moment")


def _get_password(account_id: str) -> str | None:
    """The password alone. Not for anything that connects: read apart from
    the settings, it may belong to another saved version of them."""
    try:
        return get_credentials(account_id)[1]
    except AccountError:
        return None


def save_account(data: dict) -> dict:
    return save_with_password(data, None)[0]


def save_with_password(data: dict, password: str | None):
    """Save an account and, if one is given, its password for it.

    Returns the saved account and where the password went: "keyring",
    "file", or None when none was given.

    The settings and the password are saved in one write. Saved one after
    the other, another request could re-point the account in between and
    get the password typed for the old server; and a re-point whose
    password then failed to save had already dropped the old login, leaving
    the account with none. The password goes to a new keychain entry first,
    with the lock released, or into the file if the keychain refuses it;
    the old entry is deleted only once the record no longer names it. If
    the account was saved again meanwhile, nothing is written and
    AccountChanged says so.

    `data` may carry the revision the caller's view of the account was
    loaded from, as the account form does. A save from an older revision is
    refused the same way: the form was showing an old server, or an old
    password, and saving it would put that back over the newer save.
    """
    record = validated(data)
    loaded_from = data.get("revision")
    if loaded_from is not None and (not isinstance(loaded_from, int)
                                    or isinstance(loaded_from, bool)):
        raise AccountError(
            f"revision must be an integer, got {loaded_from!r}")
    if not data.get("id"):
        with _locked():
            record = {**record, "id": _unused_id(record["id"])}
    entry = None
    staged = bool(password) and _keyring is not None
    try:
        # Inside the cleanup: an interrupt during the keychain write left
        # a password there that nothing tracked.
        if staged:
            with _locked():
                started_from = _record(record["id"])
            entry = _new_entry(record["id"])
            if not _keychain_store(entry, password):
                _forget([entry])
                entry = None
        with _locked():
            before = _record(record["id"])
            if before is None and data.get("id"):
                # Only an existing account can be edited by id. A new one
                # with the id of a deleted account picked up whatever
                # keychain entry that delete had failed to remove, and used
                # it on a new server.
                raise AccountError(f"account not found: {data['id']}")
            if before is not None and not data.get("id"):
                raise AccountChanged     # another new account took the id
            if (before is not None and loaded_from is not None
                    and before.get(REVISION, 0) != loaded_from):
                # Saved since the form was loaded: this form shows an old
                # version, and saving it would undo the newer one.
                raise AccountChanged
            if staged and before != started_from:
                # Saved again while the keychain was written: a re-point,
                # or another password, that finished first. Writing this
                # one now would undo it.
                raise AccountChanged
            record = {**record, **_credentials_kept(before, record,
                                                    password, entry)}
            records = _load()
            if before is None:
                records.append(record)
            else:
                records = [record if r["id"] == record["id"] else r
                           for r in records]
            dropped = _write(records)
            record = _record(record["id"])      # with its new revision
    except BaseException:
        if entry:
            _discard_unless_named(record["id"], entry)
        raise
    # After the write, so a save that fails leaves the old record and its
    # login both in place.
    _forget(dropped)
    where = None
    if password:
        where = "keyring" if entry else "file"
    return _public(record), where


def _credentials_kept(before: dict | None, record: dict,
                      password: str | None, entry: str | None) -> dict:
    """The private fields the saved record carries.

    The stored password belongs to a mailbox on a server, not to a row in
    this file. Carrying it across an edit meant editing the host was enough
    to make the next Test Connection hand it to a server of the caller's
    choosing -- and the API deliberately never returns a password, so that
    was the one way to get it out. Renaming an account or changing its port
    keeps it; re-pointing it does not.
    """
    if before is None:
        kept = {ENTRY: None}     # see _live_entry
    elif _mailbox(before) == _mailbox(record):
        kept = {k: before[k] for k in ("password", STALE, ENTRY)
                if k in before}
    else:
        # See STALE. A record from before per-password entries stays one,
        # so _write still retires its bare id later.
        kept = {STALE: True, **({ENTRY: None} if ENTRY in before else {})}
    if not password:
        return kept
    if entry:
        return {ENTRY: entry}
    # The keychain is missing or refused it. A file copy wins over any
    # keychain entry, stale or not.
    return {**kept, "password": password}


def delete_account(account_id: str, *, revision: int | None = None) -> None:
    """Delete an account. With `revision`, the one the caller's view was
    loaded from, a delete of an account saved since is refused: the user
    confirmed deleting what they saw, not what it became."""
    with _locked():
        records = _load()
        before = _record(account_id)
        if before is None:
            raise AccountError(f"account not found: {account_id}")
        if revision is not None and before.get(REVISION, 0) != revision:
            raise AccountChanged
        dropped = _write([r for r in records if r["id"] != account_id])
    _forget(dropped)


def set_password(account_id: str, password: str, *,
                 mailbox: tuple[str, str] | None = None) -> str:
    """Store a password and say where it went: "keyring" or "file".

    The password is for one user on one server: `mailbox`, or the
    account's as it is now. If the account is re-pointed while the keychain
    is being written, it is refused rather than left on the new server.

    It goes to a new keychain entry with the lock released, and the record
    is then pointed at that entry and its file copy dropped, in one write.
    Whatever lands in the keychain late, the record names only the entry of
    the password stored last. If the account was saved again meanwhile --
    another password stored first, say -- nothing is written and
    AccountChanged says so.

    A keychain that refuses the write -- locked, or denied at the prompt --
    used to raise out of here after the account record was already saved,
    leaving a password stored nowhere and an HTML 500. It falls back to the
    0600 file now, and the next read moves it across once the keychain opens.
    """
    with _locked():
        started_from = _require(account_id, mailbox)
        mailbox = _mailbox(started_from)
        if _keyring is None:
            return _store_in_file(account_id, password)
    entry = _new_entry(account_id)
    dropped = []
    try:
        stored = _keychain_store(entry, password)
        with _locked():
            current = _require(account_id, mailbox)
            if _credentials(current) != _credentials(started_from):
                # Another password, or another save, finished first. This
                # one was typed earlier, so it must not replace it.
                raise AccountChanged
            if stored:
                dropped = _replace({**_public(current), ENTRY: entry})
            else:
                _store_in_file(account_id, password)
    except BaseException:
        _discard_unless_named(account_id, entry)
        raise
    if not stored:
        _forget([entry])
        return "file"
    _forget(dropped)
    migrate_plaintext()
    return "keyring"


def _credentials(record: dict) -> dict:
    return {**{k: record.get(k) for k in CREDENTIAL_FIELDS},
            "security": security_of(record)}


def _require(account_id: str, mailbox: tuple[str, str] | None) -> dict:
    record = _record(account_id)
    if record is None:
        raise AccountError(f"account not found: {account_id}")
    if mailbox is not None and _mailbox(record) != mailbox:
        raise AccountError(
            "the account was pointed at another server or user while its "
            "password was being stored, so the password was not saved for "
            "it. Enter the password again.")
    return record


def _store_in_file(account_id: str, password: str) -> str:
    records = _load()
    _write([{**r, "password": password} if r["id"] == account_id else r
            for r in records])
    return "file"
