"""A feed host made of a directory, for tests that read a real built feed.

feed.py takes an opener in place of urllib's, so a test can serve the files a
publish wrote, byte for byte, without a socket. Anything outside the base URL
or missing on disk answers 404, the way a static host does.
"""
import urllib.error
from pathlib import Path

BASE = "https://feed.test/htmail/presets/"
MANIFEST_URL = BASE + "index.json"


class _Response:
    def __init__(self, url, body):
        self.url = url
        self.headers = {"Content-Length": str(len(body))}
        self._body = body

    def read(self, limit=-1):
        return self._body if limit < 0 else self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def directory_opener(directory: Path, base: str = BASE):
    """An opener serving `directory` at `base`, recording every URL asked."""
    root = Path(directory).resolve()
    requested = []

    def opener(request, timeout=None):
        url = request.full_url
        requested.append(url)
        if url.startswith(base):
            path = (root / url[len(base):]).resolve()
            if path.is_relative_to(root) and path.is_file():
                return _Response(url, path.read_bytes())
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    opener.requested = requested
    return opener
