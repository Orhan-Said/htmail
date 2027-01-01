"""The pictures a preset pack takes from the feed's own art/ folder.

They live on the website, beside the manifest, and not in this repository.
Every email made from a preset points at them for as long as somebody keeps
it, so a published picture never changes: a new drawing gets a new name.
Pictures hosted anywhere else are not the feed's and are not looked at.
"""
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import png_file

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


def urls(document: dict) -> list[str]:
    """The addresses of the feed's own pictures in a preset, each once."""
    return list(dict.fromkeys(
        block["src"] for _, block in iter_blocks(document)
        if block["type"] == "image" and _is_ours(block["src"])))


def _names(folder: Path | None) -> set[str]:
    """The files in a folder as they are spelled there, which exists() does
    not tell on a disk that ignores case."""
    if folder is None or not folder.is_dir():
        return set()
    return {path.name for path in folder.iterdir() if path.is_file()}


def _taken(name: str, published: set[str]) -> list[str]:
    """Published names that differ from a new one only in capitals. A Mac
    would write the new picture over the published one."""
    return sorted(other for other in published
                  if other != name and other.lower() == name)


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
        for url in urls(document):
            name = url.removeprefix(ART_URL)
            if not FILENAME.fullmatch(name):
                problems.append(
                    f"{preset}: {url} must be {ART_URL} and then a plain "
                    "lower-case filename ending in .png")
            elif name not in here | there:
                missing.append(f"{preset}: {name} is missing")
            elif name not in there and _taken(name, there):
                problems.append(
                    f"{preset}: {name} differs only in capitals from "
                    f"{', '.join(_taken(name, there))}, which is already "
                    "published. Give the new picture a new name")
            elif name not in pictures:
                folder = published if name in there else supplied
                body = (folder / name).read_bytes()
                wrong = png_file.problem(body)
                if wrong:
                    problems.append(f"{preset}: {folder / name} must be a "
                                    f"whole PNG file, and it {wrong}")
                else:
                    pictures[name] = body
    if missing:
        looked = f"looked in {published}" + (
            f" and {supplied}" if supplied else
            "; give the folder of new pictures with --art")
        problems = [*problems, *missing, looked]
    if problems:
        raise ArtError("\n".join(problems))
    return pictures, set(pictures) - there
