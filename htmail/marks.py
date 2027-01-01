"""Which presets are favorites, and what presets are tagged with.

These are kept in one file in the data directory, not in the preset files.
htmail 0.1.0 refuses a preset file with a field it does not know, and people
may run two versions on one data directory.

A built-in preset and a download of the same name are one preset here, so a
mark stays through an update, a download over the built-in, and a delete. A
preset of the person's own is a separate one, and its marks go with it.

    {"presets": {"catalogue:easter-nest": {"favorite": true,
                                           "own_tags": ["Clients"],
                                           "tags": ["greeting", "light"]},
                 "user:team-note": {"favorite": true}}}

"tags" are the feed's, recorded when the preset is installed or the feed is
checked. An empty list says that the feed gives it none. Without one, nothing
is known of them. Keys that this version does not know are kept as they are.

A file that cannot be understood never stops the presets from being listed.
Before the first change replaces it, a copy goes beside it.
"""
import json
import os
from collections.abc import Callable

from htmail import config, tags
from htmail.mail.data_lock import data_locked
from htmail.mail.private_file import write_private


class MarksError(ValueError):
    """The marks could not be saved, for a reason that is not the request's."""


def _key(source: str, slug: str) -> str:
    return f"user:{slug}" if source == "user" else f"catalogue:{slug}"


def _texts(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


_SOUND = {"favorite": lambda value: isinstance(value, bool),
          "own_tags": _texts, "tags": _texts}


def _repaired(entry) -> dict:
    """The parts of an entry that can be used; the entry itself if sound."""
    if not isinstance(entry, dict):
        return {}
    kept = {}
    for field, value in entry.items():
        if field not in _SOUND or _SOUND[field](value):
            kept[field] = value
        elif isinstance(value, list) and field != "favorite":
            kept[field] = [v for v in value if isinstance(v, str)]
    return kept


def _whole_characters(data) -> tuple[object, bool]:
    """`data` with "?" for each half of a character, and whether it had any.
    JSON can spell a lone surrogate, but no file can be written with one."""
    written = json.dumps(data, ensure_ascii=False)
    whole = written.encode("utf-8", "replace").decode("utf-8")
    return (data, False) if whole == written else (json.loads(whole), True)


def _load() -> tuple[dict, bool]:
    """(what the file says, whether part of it could not be understood).
    Raises OSError if it is there and cannot be read at all."""
    try:
        data, halved = _whole_characters(
            json.loads(config.preset_marks_path().read_bytes()))
    except FileNotFoundError:
        return {"presets": {}}, False
    except (ValueError, RecursionError):
        return {"presets": {}}, True
    if not isinstance(data, dict):
        return {"presets": {}}, True
    presets = data.get("presets", {})
    if not isinstance(presets, dict):
        return {**data, "presets": {}}, True
    repaired = {key: _repaired(entry) for key, entry in presets.items()}
    return {**data, "presets": repaired}, halved or repaired != presets


def read() -> dict:
    """Everything recorded, for of(). Never raises over the file."""
    try:
        return _load()[0]["presets"]
    except OSError:
        return {}


def of(recorded: dict, source: str, slug: str) -> dict:
    """What `recorded` says of one preset. "tags" is None when no feed tags
    were recorded for it."""
    entry = recorded.get(_key(source, slug), {})
    known = entry.get("tags")
    return {"favorite": entry.get("favorite", False),
            "own_tags": list(entry.get("own_tags", [])),
            "tags": None if known is None else tags.clean(known)}


def problem() -> str | None:
    """What to tell the person about a file that is damaged, or None."""
    try:
        damaged = _load()[1]
    except OSError:
        damaged = True
    return ("Some of your favorites and tags could not be read from "
            f"{config.preset_marks_path()}." if damaged else None)


def _keep_copy() -> None:
    path = config.preset_marks_path()
    contents = path.read_bytes()
    number = 1
    while True:
        copy = path.with_name(f"{path.stem}.damaged-{number}{path.suffix}")
        try:
            fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            number += 1
            continue
        os.close(fd)
        write_private(copy, contents)
        return


def _change(update: Callable[[dict], dict]) -> dict:
    """Replace the recorded presets with update(them), if that differs.
    Raises DataBusy or MarksError."""
    try:
        with data_locked():
            data, damaged = _load()
            before = data["presets"]
            after = {key: entry for key, entry in update(before).items()
                     if entry}
            if after == before:
                return after
            if damaged:
                _keep_copy()
            write_private(config.preset_marks_path(), (json.dumps(
                {**data, "presets": after}, indent=2, ensure_ascii=False)
                + "\n").encode("utf-8"))
            return after
    except OSError as exc:
        raise MarksError(
            f"could not save your favorites and tags: {exc}") from exc


def _with(entry: dict, field: str, value) -> dict:
    """The entry with the field set, or without it when there is nothing."""
    rest = {k: v for k, v in entry.items() if k != field}
    return {**rest, field: value} if value else rest


def set_favorite(source: str, slug: str, favorite: bool) -> None:
    key = _key(source, slug)
    _change(lambda presets: {
        **presets, key: _with(presets.get(key, {}), "favorite", favorite)})


def change_own_tags(source: str, slug: str, *, add=(), remove=()) -> list[str]:
    """Add and remove the person's own tags, and return the ones left.

    Additions and removals rather than a whole new list: two windows open on
    one preset would otherwise undo each other's.
    """
    key = _key(source, slug)

    def update(presets):
        entry = presets.get(key, {})
        return {**presets, key: _with(entry, "own_tags", tags.changed_own(
            entry.get("own_tags", []), add=add, remove=remove))}
    return of(_change(update), source, slug)["own_tags"]


def record_tags(by_slug: dict[str, list[str]]) -> None:
    """Keep the feed's tags for presets that were downloaded. No tags is
    kept too, or the ones the feed took away would stay."""
    _change(lambda presets: {**presets, **{
        _key("remote", slug): {
            **presets.get(_key("remote", slug), {}), "tags": list(given)}
        for slug, given in by_slug.items()}})


def forget(source: str, slug: str) -> None:
    gone = _key(source, slug)
    if gone in read():
        _change(lambda presets: {
            key: entry for key, entry in presets.items() if key != gone})
