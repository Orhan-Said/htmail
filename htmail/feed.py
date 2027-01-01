"""The preset feed: fetching a remote manifest and the presets it lists.

Everything here treats the endpoint as untrusted. It is the only part of the
app that reads bytes it did not produce, in a program that holds mail
credentials, so the limits below are the point rather than housekeeping.

What is downloaded is never executed and never rendered as-is: callers put
every preset through render.document.validate_document before it reaches
disk, which is what stops a compromised feed from injecting markup or a
javascript: link.
"""
import hashlib
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from htmail import config, tags
from htmail.mail.data_lock import data_locked
from htmail.mail.private_file import write_private
from htmail.render.document import validate_document
from htmail.shown import shown

TIMEOUT = 10
MANIFEST_MAX = 256 * 1024
PRESET_MAX = 256 * 1024
INSTALL_MAX = 5 * 1024 * 1024
SCHEMA = 1

USER_AGENT = f"htmail/{config.VERSION}"

# Same shape store.py enforces for slugs. A manifest id becomes a filename,
# so anything outside this set is refused before it can traverse anywhere.
SLUG = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
# The pattern says nothing about length, and a slug becomes a filename. A
# 300-character id is legal by the pattern and unwritable on every common
# filesystem, which failed mid-install and left earlier presets on disk.
MAX_SLUG = 64
# The page searches and draws these at every start. Longer ones are cut.
MAX_NAME = 200
MAX_DESCRIPTION = 1000


class FeedError(RuntimeError):
    pass


def _open(url: str, limit: int, opener=None) -> bytes:
    if not url.lower().startswith("https://"):
        raise FeedError(
            f"the preset feed must be served over https, got {url!r}")

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    fetch = opener or _default_opener()
    try:
        with fetch(request, timeout=TIMEOUT) as response:
            declared = response.headers.get("Content-Length")
            if declared:
                try:
                    announced = int(declared)
                except ValueError:
                    announced = None      # unparseable; the read cap still applies
                if announced is not None and announced > limit:
                    raise FeedError(
                        f"{url} declares {announced:,} bytes, over the "
                        f"{limit:,} byte limit")
            # Read one byte past the cap so a missing or lying Content-Length
            # cannot stream an unbounded body into memory.
            body = response.read(limit + 1)
            final = getattr(response, "url", None) or url
            if not str(final).lower().startswith("https://"):
                raise FeedError(
                    f"the feed ended up at {final!r}, which is not https")
    except urllib.error.HTTPError as exc:
        raise FeedError(f"{url} returned {exc.code} {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise FeedError(f"could not reach {url}: {exc.reason}") from exc
    except OSError as exc:
        raise FeedError(f"could not reach {url}: {exc}") from exc

    if len(body) > limit:
        raise FeedError(f"{url} is larger than the {limit:,} byte limit")
    return body


class _HTTPSOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses a redirect that leaves https.

    Python permits redirect targets with scheme http, https or ftp, so an
    https feed answering 302 -> http:// would be followed in plaintext.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise urllib.error.HTTPError(
                newurl, code,
                f"refused a redirect from https to {newurl!r}; the feed must "
                "stay on https end to end",
                headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_opener():
    context = ssl.create_default_context()
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED

    # OpenerDirector, not build_opener: build_opener installs the FULL default
    # handler set on top of anything passed in -- HTTPHandler, FTPHandler,
    # FileHandler, DataHandler and the permissive redirect handler. Built by
    # hand there is simply no handler able to serve http, ftp, file or data,
    # so a downgrade fails for want of a handler as well as by the check above.
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPSHandler(context=context))
    opener.add_handler(_HTTPSOnlyRedirect())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    # Serves nothing; it turns "no handler for this scheme" into a proper
    # URLError instead of an AttributeError from deep inside urllib.
    opener.add_handler(urllib.request.UnknownHandler())
    return opener.open


def _json(body: bytes, what: str) -> dict:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError(f"{what} is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise FeedError(f"{what} is nested too deeply to read") from exc


def validate_manifest(raw) -> dict:
    if not isinstance(raw, dict):
        raise FeedError("the manifest must be a JSON object")
    if raw.get("schema") != SCHEMA:
        raise FeedError(
            f"unsupported manifest schema {shown(raw.get('schema'))}; "
            "this build "
            f"understands schema {SCHEMA}")

    entries_raw = raw.get("presets")
    if not isinstance(entries_raw, list):
        raise FeedError("the manifest needs a 'presets' list")

    entries, seen = [], set()
    for i, entry in enumerate(entries_raw):
        where = f"presets[{i}]"
        if not isinstance(entry, dict):
            raise FeedError(f"{where} must be an object")

        slug = entry.get("id")
        if not isinstance(slug, str) or not SLUG.match(slug):
            raise FeedError(
                f"{where}.id {shown(slug)} is not a valid preset id")
        if len(slug) > MAX_SLUG:
            raise FeedError(
                f"{where}.id is {len(slug)} characters, over the {MAX_SLUG} "
                "limit; it has to work as a filename")
        if slug in seen:
            raise FeedError(f"{where}.id {shown(slug)} appears twice")
        seen.add(slug)

        revision = entry.get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) \
                or revision < 1:
            raise FeedError(
                f"{where}.revision must be a positive integer, got "
                f"{shown(revision)}")

        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise FeedError(f"{where}.name is required")

        filename = entry.get("file", f"{slug}.json")
        if not isinstance(filename, str) or "/" in filename \
                or "\\" in filename or filename.startswith("."):
            raise FeedError(
                f"{where}.file {shown(filename)} must be a plain filename")

        # Required, not optional. A manifest entry without a digest means a
        # preset file that nothing can be checked against, and the failure is
        # silent -- you get whatever the host happened to serve.
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not digest.strip():
            raise FeedError(
                f"{where}.sha256 is required; generate the manifest with "
                "tools/build_feed.py rather than by hand")
        if not re.fullmatch(r"[0-9a-f]{64}", digest.strip().lower()):
            raise FeedError(
                f"{where}.sha256 is not a sha-256 digest: {shown(digest)}")

        entries.append({
            "id": slug,
            "name": name.strip()[:MAX_NAME],
            "description": str(
                entry.get("description", "")).strip()[:MAX_DESCRIPTION],
            "revision": revision,
            "file": filename,
            "sha256": digest.strip().lower(),
            # Only for show, so a bad one is dropped, never an error. Left
            # out when the entry has none, because the list that htmail 0.1.0
            # keeps has none either, and that says nothing about the feed.
            **({"tags": tags.clean(entry["tags"])} if "tags" in entry
               else {}),
        })

    return {"schema": SCHEMA, "updated": str(raw.get("updated", "")),
            "presets": entries}


# What a feed preset carries for the picker and the manifest, on top of the
# document itself. They are not part of the document schema.
FEED_FIELDS = ("name", "description", "revision")


def preset_document(raw: dict) -> dict:
    """A feed preset as a document, validated like anything typed into the
    editor. Raises DocumentError (or InvalidURL for a bad link).

    The one gate a downloaded preset passes before it reaches disk, and the
    check the publish script and the pack tests run on the files themselves,
    so a preset that a client would refuse never gets published.
    """
    return validate_document(
        {k: v for k, v in raw.items() if k not in FEED_FIELDS})


def fetch_manifest(url: str | None = None, opener=None) -> dict:
    url = url or config.feed_url()
    body = _open(url, MANIFEST_MAX, opener)
    manifest = validate_manifest(_json(body, "the manifest"))
    # From the feed itself, an entry without tags has none.
    return {**manifest, "presets": [{"tags": [], **entry}
                                    for entry in manifest["presets"]]}


def fetch_preset(entry: dict, manifest_url: str | None = None,
                 opener=None) -> dict:
    """Download one preset. Returns raw JSON; the caller validates it as a
    document before it is allowed anywhere near the disk."""
    base = manifest_url or config.feed_url()
    url = urllib.parse.urljoin(base, entry["file"])
    body = _open(url, PRESET_MAX, opener)

    # Always verified. This does not protect against a rewritten manifest --
    # that is the trust root and arrives over the same connection -- but it
    # does catch the file diverging from what the manifest claims: a stale CDN
    # edge, a partial upload, or a host serving something that was not
    # published.
    actual = hashlib.sha256(body).hexdigest()
    if actual != entry["sha256"]:
        raise FeedError(
            f"{entry['id']} failed its integrity check: the manifest lists "
            f"{entry['sha256'][:12]}... but the file is {actual[:12]}...")

    document = _json(body, entry["id"])
    # A digest proves the file is the one the manifest named, not that it is
    # shaped like a preset. A JSON array passed the digest and then reached
    # .items() in the caller, turning a compromised feed into an unhandled 500
    # instead of a sentence. The caller's validation only starts one line
    # later; this is the type check it assumes has happened.
    if not isinstance(document, dict):
        raise FeedError(
            f"{entry['id']} is not a JSON object; the feed served a "
            f"{type(document).__name__}")
    return document


# ---------------------------------------------------------------------------
# Sync: comparing the feed against what is installed, and installing from it.
# ---------------------------------------------------------------------------

CHECK_INTERVAL = 24 * 60 * 60

# "checks" counts the checks that were started, and "manifest_check" is the
# one that the manifest came from.
_EMPTY = {"last_checked": 0, "manifest": None, "auto_check": True,
          "ever_installed": False, "checks": 0, "manifest_check": 0}


def _flag(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _auto_check(cached: dict) -> bool:
    """True only when absent (the product default) or explicitly true."""
    if "auto_check" not in cached:
        return True
    return cached["auto_check"] is True


def _number(value, default: float) -> float:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    return value if ok else default


def _switched_off_here() -> bool:
    """Whether this version was told not to check by itself.

    htmail 0.1.0 takes no lock. It can write back a feed.json it read before
    the switch was turned off, so the answer is kept apart from that file as
    well. A record that cannot be read counts as off.
    """
    try:
        kept = json.loads(config.feed_settings_path().read_bytes())
    except FileNotFoundError:
        return False
    except (OSError, ValueError, RecursionError):
        return True
    return not isinstance(kept, dict) or not _auto_check(kept)


def read_cache() -> dict:
    cache = _read_shared_cache()
    return {**cache,
            "auto_check": cache["auto_check"] and not _switched_off_here()}


def _read_shared_cache() -> dict:
    """What feed.json says, which htmail 0.1.0 reads and writes too."""
    path = config.feed_cache_path()
    if not path.exists():
        return dict(_EMPTY)
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return dict(_EMPTY)
    manifest = cached.get("manifest")
    if manifest is not None:
        try:
            manifest = validate_manifest(manifest)
        except FeedError:
            # Structurally wrong but valid JSON would otherwise raise KeyError
            # deep in pending() on the next boot.
            manifest = None
    return {
        "last_checked": _number(cached.get("last_checked"), 0),
        "manifest": manifest,
        # bool("false") is True, so a hand-edited or corrupted cache could
        # turn every gate on. Only a real JSON boolean counts, and a value
        # that is present but not a boolean fails closed: the alternative is
        # a corrupted file silently switching network access back on.
        "auto_check": _auto_check(cached),
        "ever_installed": _flag(cached.get("ever_installed"), False),
        "checks": _number(cached.get("checks"), 0),
        "manifest_check": _number(cached.get("manifest_check"), 0),
    }


def write_cache(**changes) -> dict:
    """Change some of what is recorded and return all of it.

    Under the lock and in one step. A check that read the file before the
    automatic check was switched off would otherwise write it back on, and a
    file read half-written counts as missing, which is on as well.
    """
    with data_locked():
        cache = {**read_cache(), **changes}
        if "auto_check" in changes:
            # First, so a full disk between the two leaves the checks off,
            # whichever way the switch was going.
            _write_json(config.feed_settings_path(),
                        {"auto_check": changes["auto_check"]})
        _write_json(config.feed_cache_path(), cache)
        return cache


def _write_json(path, data: dict) -> None:
    write_private(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


def begin_check(*, automatic: bool = False) -> int | None:
    """Record that a check starts now, and return its number.

    None, and no check, if it is an automatic one that is not allowed. The
    page asked earlier whether it may, and another window can have checked
    or been told to stop since.

    Recorded before the request, not after it. Recording only successful
    checks left the 24-hour gate open whenever one failed, so an unreachable
    feed was contacted again on every start, against the promise of at most
    one automatic request a day.
    """
    with data_locked():
        cache = read_cache()
        if automatic and not should_auto_check(cache, time.time()):
            return None
        number = max(cache["checks"], cache["manifest_check"]) + 1
        write_cache(last_checked=int(time.time()), checks=number)
        return number


def finish_check(number: int, manifest: dict) -> dict:
    """Keep the manifest a check brought and return the one to go by.

    That is the one already kept if a check that started later was faster:
    the slow one's answer is the older of the two.
    """
    with data_locked():
        cache = read_cache()
        if cache["manifest"] and cache["manifest_check"] > number:
            return cache["manifest"]
        write_cache(last_checked=int(time.time()), manifest=manifest,
                    manifest_check=number)
        return manifest


def pending(manifest: dict, installed: dict) -> list[dict]:
    """What the feed offers that the catalogue does not already have.

    `kind` is "new" for something never installed and "update" for a higher
    revision of something that is, because those read very differently to
    someone deciding whether to press the button.
    """
    out = []
    for entry in manifest["presets"]:
        current = installed.get(entry["id"])
        if current is None:
            out.append({**entry, "kind": "new", "installed_revision": None})
        elif entry["revision"] > current:
            out.append({**entry, "kind": "update",
                        "installed_revision": current})
    return out


def should_auto_check(cache: dict, now: float) -> bool:
    """No automatic request until the user has installed something at least
    once. An email client that phones home before being asked is a different
    product from one that does not."""
    if not cache.get("ever_installed") or not cache.get("auto_check"):
        return False
    return (now - cache.get("last_checked", 0)) >= CHECK_INTERVAL
