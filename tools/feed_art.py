"""The pictures a preset pack takes from the feed's own art/ folder.

They live on the website, beside the manifest, and not in this repository.
Every email made from a preset points at them for as long as somebody keeps
it, so a published picture never changes: a new drawing gets a new name.
Pictures hosted anywhere else are not the feed's and are not looked at.
"""
import posixpath
import re
import zlib
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from feed_previews import PNG_SIGNATURE

from htmail import config
from htmail.render.document import iter_blocks

FOLDER = "art"
ART_URL = urljoin(config.DEFAULT_FEED_URL, f"{FOLDER}/")
# Lower case only: a Mac opens Hero.png when asked for hero.png, and the web
# server does not.
FILENAME = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\.png")


class ArtError(Exception):
    """What is wrong with the pictures, one problem a line."""


def _is_ours(url: str) -> bool:
    """Whether a URL leads into the feed's own folder, however it is spelled.
    There, anything but art/ is a mistake, such as Art/ or arts/, that would
    leave a hole in the email."""
    parts, home = urlsplit(url), urlsplit(config.DEFAULT_FEED_URL)
    path = "/" + posixpath.normpath(unquote(parts.path)).lstrip("/")
    folder = posixpath.dirname(home.path) + "/"
    return (parts.hostname == home.hostname
            and path.lower().startswith(folder.lower()))


def _urls(document: dict) -> list[str]:
    return list(dict.fromkeys(
        block["src"] for _, block in iter_blocks(document)
        if block["type"] == "image" and _is_ours(block["src"])))


def _names(folder: Path | None) -> set[str]:
    """The files in a folder as they are spelled there, which exists() does
    not tell on a disk that ignores case."""
    if folder is None or not folder.is_dir():
        return set()
    return {path.name for path in folder.iterdir() if path.is_file()}


def is_png(body: bytes) -> bool:
    """Whether this is a whole PNG and nothing else: every chunk intact
    through to IEND, and no bytes after it that would be published unseen."""
    if not body.startswith(PNG_SIGNATURE):
        return False
    kinds, at = [], len(PNG_SIGNATURE)
    while at + 12 <= len(body):
        end = at + 8 + int.from_bytes(body[at:at + 4], "big")
        if body[end:end + 4] != zlib.crc32(body[at + 4:end]).to_bytes(4, "big"):
            return False
        kinds = [*kinds, body[at + 4:at + 8]]
        if kinds[-1] == b"IEND":
            return (kinds[0] == b"IHDR" and b"IDAT" in kinds
                    and end + 4 == len(body))
        at = end + 4
    return False


def collect(documents: dict[str, dict], supplied: Path | None,
            published: Path) -> tuple[dict[str, bytes], set[str]]:
    """Every picture the documents use as {filename: bytes}, and the names
    of those not published yet. Raises ArtError with all the problems."""
    here, there = _names(supplied), _names(published)
    problems = [
        f"{name}: the picture in {supplied} is not the one already "
        "published. Emails already sent show the published one, so give the "
        "new picture a new name"
        for name in sorted(here & there) if name.endswith(".png")
        and (supplied / name).read_bytes() != (published / name).read_bytes()]

    pictures, missing = {}, []
    for preset, document in documents.items():
        for url in _urls(document):
            name = url.removeprefix(ART_URL)
            if not FILENAME.fullmatch(name):
                problems.append(
                    f"{preset}: {url} must be {ART_URL} and then a plain "
                    "lower-case filename ending in .png")
            elif name not in here | there:
                missing.append(f"{preset}: {name} is missing")
            elif name not in pictures:
                folder = published if name in there else supplied
                body = (folder / name).read_bytes()
                if is_png(body):
                    pictures[name] = body
                else:
                    problems.append(
                        f"{preset}: {folder / name} is not a whole PNG file")
    if missing:
        looked = f"looked in {published}" + (
            f" and {supplied}" if supplied else
            "; give the folder of new pictures with --art")
        problems = [*problems, *missing, looked]
    if problems:
        raise ArtError("\n".join(problems))
    return pictures, set(pictures) - there
