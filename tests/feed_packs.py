"""Preset packs and pictures made for a test, so no test depends on which
presets feed/ holds today or on a picture kept in the repository."""
import json
import subprocess
import sys
import zlib

from tests.paths import REPO_ROOT

ART_URL = "https://orhansaid.com/htmail/presets/art/"

# 12 occasions of 13 presets, the size of the real pack.
OCCASIONS = ("Anniversary", "Birthday", "Christmas", "Easter",
             "Fourth of July", "Halloween", "Lunar New Year", "New Year",
             "Nowruz", "School", "Valentine's Day", "Wedding")
EACH = 13


def write_preset(directory, slug, name, *, subject="Hello", pictures=()):
    """A preset file with one line of text and an image block per URL."""
    images = [{"id": f"i{n}", "type": "image", "src": url, "alt": "",
               "width": 300} for n, url in enumerate(pictures)]
    document = {
        "name": name, "description": f"About {slug}.", "version": 1,
        "subject": subject, "theme": {}, "header": {"blocks": []},
        "body": {"blocks": [{"id": "b1", "type": "paragraph", "text": "Hi"},
                            *images]},
        "footer": {"blocks": []},
    }
    path = directory / f"{slug}.json"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def build(directory, *args):
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "build_feed.py"),
         str(directory), *args], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def write_big_pack(directory):
    """157 presets: 13 for each of the 12 occasions, and Black Friday,
    which belongs to none. A slug is the occasion's first word and a number,
    so christmas-01 is "Christmas: Design 01"."""
    for occasion in OCCASIONS:
        prefix = occasion.lower().replace("'", "").replace(" ", "-")
        for number in range(1, EACH + 1):
            write_preset(directory, f"{prefix}-{number:02}",
                         f"{occasion}: Design {number:02}")
    write_preset(directory, "black-friday", "Black Friday")
    build(directory)


def _chunk(kind, data):
    return (len(data).to_bytes(4, "big") + kind + data
            + zlib.crc32(kind + data).to_bytes(4, "big"))


def png(width=300, height=200, rgb=(200, 16, 46)):
    """A whole PNG file of one colour."""
    header = (width.to_bytes(4, "big") + height.to_bytes(4, "big")
              + bytes([8, 2, 0, 0, 0]))
    rows = (b"\0" + bytes(rgb) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(rows)) + _chunk(b"IEND", b""))
