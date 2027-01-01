#!/usr/bin/env python3
"""Check that the pictures in a folder of presets are online.

    python3.12 tools/check_pictures.py htmail/presets

The presets that ship with htmail show pictures from the website, and a
release cannot be taken back. Released before its pictures are published,
every email made from one of them has holes in it. So release.yml runs this
before it builds, and stops if a picture is missing or is not a whole PNG.

It looks only at htmail's own pictures, in art/ beside the preset feed. The
stand-ins at other addresses are there to be replaced. It reads from the
website and changes nothing. Standard library only: nothing is installed yet
when it runs.
"""
import argparse
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT / "tools"), str(REPO_ROOT)]

import feed_art
import png_file

AGENT = "htmail-release-check"
TIMEOUT = 30            # seconds
ATTEMPTS = 3
PAUSE = 5               # seconds between them
MOST_BYTES = 20_000_000
PASSING = {408, 425, 429, 500, 502, 503, 504}


def pictures(folder: Path) -> dict[str, list[str]]:
    """{address: the presets that show it}, for htmail's own pictures."""
    presets = sorted(folder.glob("*.json"))
    if not presets:
        raise SystemExit(f"error: there are no presets in {folder}")
    shown = [(url, path.stem) for path in presets
             for url in feed_art.urls(json.loads(path.read_text("utf-8")))]
    return {url: [preset for other, preset in shown if other == url]
            for url in sorted({url for url, _ in shown})}


def _wrong_with(answer) -> str | None:
    kind = answer.headers.get_content_type()
    if kind != "image/png":
        return f"the website sends it as {kind}, not image/png"
    body = answer.read(MOST_BYTES + 1)
    if len(body) > MOST_BYTES:
        return f"it is over {MOST_BYTES} bytes"
    wrong = png_file.problem(body)
    return f"the file there {wrong}" if wrong else None


def trouble(url: str, pause: float = PAUSE) -> str | None:
    """Why an email cannot show this picture, or None. Asks again only
    after a failure that may pass by itself."""
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
                return _wrong_with(answer)
        except urllib.error.HTTPError as exc:
            found = f"the website answered {exc.code}"
            if exc.code not in PASSING:
                return found
        except (OSError, http.client.HTTPException) as exc:
            found = f"it could not be fetched: {exc}"
        if attempt < ATTEMPTS:
            time.sleep(pause)
    return found


def main(argv: list[str] | None = None,
         trouble: Callable[[str], str | None] = trouble) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the folder of presets")
    folder = parser.parse_args(argv).folder

    wanted = pictures(folder)
    found = {url: trouble(url) for url in wanted}
    missing = {url: why for url, why in found.items() if why}
    if not missing:
        print(f"{len(wanted)} pictures, all online")
        return 0
    for url, why in missing.items():
        print(f"{url} ({', '.join(wanted[url])}): {why}", file=sys.stderr)
    print(f"error: {len(missing)} of {len(wanted)} pictures cannot be shown. "
          "Publish them with the website first: see Publishing the default "
          "feed in docs/feed.md", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
