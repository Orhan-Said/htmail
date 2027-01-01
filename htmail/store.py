"""Preset storage. Built-ins are read-only files in the repo; user presets
live under HTMAIL_HOME. Ids are namespaced so the two can share a slug."""
import errno
import json
import os
import pathlib
import re
import tempfile

from htmail import config, marks, tags
from htmail.mail.data_lock import data_locked
from htmail.render.document import DocumentError, validate_document
from htmail.shown import shown

SLUG = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
MAX_SLUG = 64
SOURCES = ("builtin", "remote", "user")


class PresetError(ValueError):
    pass


def parse_id(preset_id: str) -> tuple[str, str]:
    if not isinstance(preset_id, str) or ":" not in preset_id:
        raise PresetError(
            f"{preset_id!r} is not a preset id; expected builtin:slug or "
            "user:slug")
    source, _, slug = preset_id.partition(":")
    if source not in SOURCES:
        raise PresetError(f"unknown preset source {source!r}")
    if not SLUG.match(slug) or len(slug) > MAX_SLUG:
        raise PresetError(f"{shown(slug)} is not a valid preset slug")
    return source, slug


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not SLUG.match(slug or ""):
        raise PresetError(f"{name!r} has no characters usable in a name")
    return slug[:MAX_SLUG].rstrip("-")


_DIRS = {
    "builtin": lambda: config.presets_dir(),
    "remote": lambda: config.remote_presets_dir(),
    "user": lambda: config.user_presets_dir(),
}


def _dir_for(source: str):
    return _DIRS[source]()


def _path_for(source: str, slug: str):
    directory = _dir_for(source).resolve()
    path = (directory / f"{slug}.json").resolve()
    # parse_id already rejects traversal; this is the belt to that braces.
    if directory not in path.parents:
        raise PresetError(f"{slug!r} resolves outside the presets directory")
    return path


def _atomic_write_bytes(path, data: bytes, label: str, *,
                        exclusive: bool = False) -> None:
    """Write via a temporary file and one rename.

    Path.write_text and Path.write_bytes both open with truncation, destroying
    the target before writing a byte. A failure after that point -- a full disk
    is the obvious one -- leaves the original destroyed rather than merely
    un-updated. os.replace is atomic on POSIX, so the original survives intact
    until the new content is completely on disk.

    The temporary name is unique per call. A single shared "<name>.tmp" meant
    two writers of the same slug shared one scratch file: one could report
    success while the other's bytes landed, and either could delete the other's
    temporary out from under it.
    """
    # Same directory as the target, so os.replace stays within one filesystem.
    fd, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    temporary = pathlib.Path(temporary_name)
    try:
        try:
            written = os.write(fd, data)
        finally:
            os.close(fd)
        if written != len(data):
            raise OSError(
                f"wrote {written:,} of {len(data):,} bytes; the disk is "
                "probably full")
        # These are drafts of the user's mail; the enclosing directory is
        # already 0700 but the files should not rely on it alone. mkstemp
        # already opens 0600 -- this keeps that true if it ever stops.
        os.chmod(temporary, 0o600)
        if exclusive:
            place_exclusively(temporary, path)
        else:
            os.replace(temporary, path)
    except FileExistsError:
        temporary.unlink(missing_ok=True)
        raise
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise PresetError(f"could not write {label!r}: {exc}") from exc


# What link() says on a filesystem without hard links: exFAT, FAT and some
# network mounts.
_NO_HARD_LINKS = frozenset({errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP,
                            errno.ENOSYS})


def place_exclusively(temporary, path) -> None:
    """Move `temporary` to `path` only if nothing is there yet.

    link() refuses an existing target, so the check and the write are one
    step and two racing savers cannot both win. Where there are no hard
    links, an exclusive create claims the name instead and the content is
    then moved over the claim: a reader may briefly find the file empty,
    but a second saver is still refused.
    """
    try:
        os.link(temporary, path)
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINKS:
            raise
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        try:
            os.replace(temporary, path)
        except OSError:
            path.unlink(missing_ok=True)   # give the claimed name back
            raise
        return
    temporary.unlink()


def _atomic_write(path, text: str, label: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), label)


def _read(path):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PresetError(f"preset not found: {path.stem}") from exc
    except OSError as exc:
        # list_presets skips a PresetError and carries on; a bare OSError went
        # straight past it, so one unreadable file in the directory turned the
        # whole catalogue into a 500 and the app had no preset list at all.
        raise PresetError(f"could not read {path.name}: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PresetError(f"{path.name} is not valid JSON: {exc}") from exc
    return raw


def list_presets() -> list[dict]:
    """Every installed preset, with its tags and whether it is a favorite."""
    recorded = marks.read()
    entries = []
    for source in SOURCES:
        directory = _dir_for(source)
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            if path.name.endswith(".tmp.json"):
                continue
            try:
                raw = _read(path)
            except PresetError:
                continue
            entries.append({
                "id": f"{source}:{path.stem}",
                "slug": path.stem,
                "name": raw.get("name") or path.stem.replace("-", " ").title(),
                "description": raw.get("description", ""),
                "revision": raw.get("revision", 1),
                "source": source,
                **marks.of(recorded, source, path.stem),
                **({"tags": tags.clean(raw.get("tags"))}
                   if source == "builtin" else {}),
            })
    return _tagged(_shadow(entries), entries)


def _shadow(entries: list[dict]) -> list[dict]:
    """A downloaded preset replaces the bundled one of the same name rather
    than sitting beside it, so installing an update does not leave the user
    choosing between two things called Newsletter. The user's own presets are
    a separate namespace and are never shadowed."""
    remote = {e["slug"] for e in entries if e["source"] == "remote"}
    return [e for e in entries
            if not (e["source"] == "builtin" and e["slug"] in remote)]


def _tagged(entries: list[dict], unshadowed: list[dict]) -> list[dict]:
    """A download with no tags recorded, as htmail 0.1.0 leaves it, has the
    tags of the built-in preset it stands in for."""
    shipped = {e["slug"]: e["tags"] for e in unshadowed
               if e["source"] == "builtin"}
    return [{**e, "tags": shipped.get(e["slug"], [])
             if e["tags"] is None and e["source"] == "remote"
             else e["tags"] or []} for e in entries]


def is_installed(preset_id: str) -> bool:
    return _path_for(*parse_id(preset_id)).exists()


def installed_revisions() -> dict:
    """slug -> revision for everything the catalogue currently offers,
    ignoring the user's own presets. This is what a manifest is compared
    against to decide what counts as an update."""
    return {e["slug"]: e["revision"] for e in list_presets()
            if e["source"] in ("builtin", "remote")}


def install_remote(entry: dict, document: dict) -> dict:
    """Write a downloaded preset. `document` must already have been through
    validate_document -- this is the last step, not the checkpoint."""
    slug = entry["id"]
    if not SLUG.match(slug) or len(slug) > MAX_SLUG:
        raise PresetError(f"{slug!r} is not a valid preset slug")

    payload = {
        "name": entry["name"],
        "description": entry.get("description", ""),
        "revision": entry["revision"],
        **document,
    }
    payload.pop("preset", None)
    _atomic_write(_path_for("remote", slug),
                  json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                  slug)
    return {"id": f"remote:{slug}", "slug": slug, "name": entry["name"],
            "description": payload["description"],
            "revision": entry["revision"], "source": "remote"}


def load_preset(preset_id: str) -> dict:
    source, slug = parse_id(preset_id)
    raw = _read(_path_for(source, slug))
    # Only a built-in file may have tags. One among the downloads or the
    # person's own would be refused by htmail 0.1.0, so it is here too.
    beside = {"name", "description", "revision",
              *(["tags"] if source == "builtin" else [])}
    document = {k: v for k, v in raw.items() if k not in beside}
    try:
        doc = validate_document(document)
    except DocumentError as exc:
        raise PresetError(f"{preset_id} is not a valid document: {exc}") from exc
    doc["preset"] = preset_id
    return doc


def save_preset(name: str, doc: dict, *, replace: bool = True) -> dict:
    """Save `doc` as the user's preset `name`. With replace=False an
    existing preset of that name is kept and PresetError is raised."""
    slug = slugify(name)
    try:
        validated = validate_document(doc)
    except DocumentError as exc:
        raise PresetError(f"cannot save an invalid document: {exc}") from exc

    payload = {"name": name.strip(), "description": "", **validated}
    payload.pop("preset", None)
    data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode()
    path = _path_for("user", slug)
    try:
        # One step, or a window that saves and marks a preset of this name
        # in between would have its marks taken for an old one's.
        with data_locked():
            if not path.exists():
                # Left by a deleted preset of this name: htmail 0.1.0 clears
                # none, and a delete goes on without. This one must not get
                # them, so failing to clear them fails the save.
                marks.forget("user", slug)
            _atomic_write_bytes(path, data, slug, exclusive=not replace)
    except FileExistsError:
        raise PresetError(
            f"user:{slug} already exists; pass replace=true to overwrite it, "
            "or choose another name") from None
    return {"id": f"user:{slug}", "name": payload["name"],
            "description": "", "source": "user"}


def delete_preset(preset_id: str) -> None:
    source, slug = parse_id(preset_id)
    if source == "builtin":
        raise PresetError(
            "built-in presets cannot be deleted; save a copy and edit that")
    # Deletes from whichever source the id names -- a downloaded preset can be
    # removed, which reveals the bundled one it was shadowing.
    path = _path_for(source, slug)
    with data_locked():
        if not path.exists():
            raise PresetError(f"preset not found: {preset_id}")
        path.unlink()
        if source != "user":
            return
        try:
            marks.forget("user", slug)
        except marks.MarksError:
            # The preset is gone all the same. Nothing shows the marks of one
            # that is not there, and saving a new one of this name has to
            # clear them first.
            pass


def snapshot_remote(slug: str) -> bytes | None:
    """Current bytes of a downloaded preset, or None if it is not installed.

    Taken before an install so a failure can put back what was there. Deleting
    unconditionally destroyed a preset the user already had whenever an
    UPDATE to it failed part-way through -- a rollback worse than the problem.

    Only absence returns None. Flattening every read error to None meant a
    preset that existed but could not be read was snapshotted as "was not
    there", and the rollback then deleted it. Anything other than absence is
    raised, so the install is refused while a working undo is still possible.
    """
    path = _path_for("remote", slug)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PresetError(
            f"{slug!r} is installed but could not be read, so an install that "
            f"replaces it could not be undone: {exc}") from exc


def restore_remote(slug: str, previous: bytes | None) -> None:
    """Put a preset back the way `snapshot_remote` found it.

    Through the same temporary-file-and-rename path as the install. write_bytes
    truncates its target first, so a rollback that failed part-way -- on the
    same full disk that caused the rollback -- destroyed the very preset it was
    restoring, and the error was swallowed. Failures are raised now; the caller
    decides what to tell the user.
    """
    path = _path_for("remote", slug)
    if previous is None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise PresetError(f"could not remove {slug!r}: {exc}") from exc
        return
    _atomic_write_bytes(path, previous, slug)
