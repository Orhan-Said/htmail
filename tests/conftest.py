import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GOLDEN_DIR = Path(__file__).resolve().parent / "goldens"


def pytest_addoption(parser):
    parser.addoption("--update-goldens", action="store_true",
                     help="rewrite golden fixtures from current output")


REAL_HOME = Path.home() / ".htmail"


def _real_home_contents():
    if not REAL_HOME.exists():
        return frozenset()
    return frozenset(p.relative_to(REAL_HOME) for p in REAL_HOME.rglob("*"))


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    """No test may touch the real ~/.htmail.

    The tripwire is not paranoia. A test that called monkeypatch.undo() to
    drop its own patch also dropped this fixture's HTMAIL_HOME, escaped the
    sandbox, and wrote a preset into the developer's actual home directory --
    silently, while passing. Scope patches with pytest.MonkeyPatch.context()
    rather than undoing the shared monkeypatch.
    """
    monkeypatch.setenv("HTMAIL_HOME", str(tmp_path / "htmail-home"))
    before = _real_home_contents()
    yield
    after = _real_home_contents()
    escaped = after - before
    assert not escaped, (
        f"a test wrote into the real ~/.htmail: {sorted(map(str, escaped))}. "
        "Something dropped the HTMAIL_HOME override -- check for "
        "monkeypatch.undo().")


@pytest.fixture(autouse=True)
def no_real_keyring(monkeypatch):
    """keyring may be installed on this machine; never touch a real keychain."""
    try:
        from htmail.mail import accounts
    except ImportError:
        return
    monkeypatch.setattr(accounts, "_keyring", None, raising=False)
    # Failed deletes this process could not record: per test, not shared.
    monkeypatch.setattr(accounts, "_UNRECORDED", set(), raising=False)


@pytest.fixture
def client():
    from htmail import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


@pytest.fixture
def token():
    """The headers every /api/ call needs. Reads are guarded too."""
    from htmail import app as app_module
    return {"Origin": "http://127.0.0.1:8000",
            "X-HTMail-Token": app_module.SESSION_TOKEN}


@pytest.fixture
def installable(monkeypatch, token):
    """A feed offering one preset, served by a fake opener. No socket opens."""
    import hashlib
    import json as _json

    from htmail import app as app_module
    from htmail import feed as feed_module

    document = {"version": 1, "subject": "Downloaded", "theme": {},
                "header": {"blocks": []}, "body": {"blocks": []},
                "footer": {"blocks": []}}
    body = _json.dumps(document).encode("utf-8")
    manifest = {"schema": 1, "updated": "2026-01-01", "presets": [
        {"id": "one", "name": "One", "revision": 9, "file": "one.json",
         "sha256": hashlib.sha256(body).hexdigest()}]}
    manifest_body = _json.dumps(manifest).encode("utf-8")

    class Response:
        def __init__(self, payload):
            self.payload = payload
            self.headers = {}
            self.url = "https://feed.test/index.json"

        def read(self, limit=-1):
            return self.payload

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(request, timeout=None):
        return Response(body if request.full_url.endswith("one.json")
                        else manifest_body)

    monkeypatch.setattr(app_module, "FEED_OPENER", opener)
    feed_module.write_cache(manifest=feed_module.validate_manifest(manifest))
    return token


@pytest.fixture
def golden(request):
    updating = request.config.getoption("--update-goldens")

    def check(name, actual):
        path = GOLDEN_DIR / name
        if updating:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(actual, encoding="utf-8")
            return
        if not path.exists():
            # Creating it silently meant deleting a golden made its test pass.
            raise AssertionError(
                f"{name} has no golden fixture. If this block type is new, "
                "generate it with --update-goldens and read the diff.")
        expected = path.read_text(encoding="utf-8")
        assert actual == expected, (
            f"{name} changed. Review the diff; if intended, rerun with "
            "--update-goldens"
        )

    return check
