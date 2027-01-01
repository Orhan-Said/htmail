"""The local web app. Binds to 127.0.0.1 and guards mutating requests with
an Origin check and a per-process token."""
import argparse
import base64
import json
import mimetypes
import secrets
import time
import webbrowser
from functools import wraps
from urllib.parse import urlsplit

from flask import Flask, jsonify, render_template, request

from htmail import config, feed, marks, store, tags
from htmail.mail import accounts, draft_ids, sender
from htmail.mail.data_lock import DataBusy, data_locked
from htmail.mail.message import MessageError, build_message, message_details
from htmail.render.document import (
    DocumentError,
    render_document,
    validate_document,
)
from htmail.render.inline import InvalidURL
from htmail.render.text import render_text

SESSION_TOKEN = secrets.token_urlsafe(32)
TRANSPORT = None  # tests substitute a fake; None means the real SMTP transport
FEED_OPENER = None  # likewise: None means a real HTTPS request

DEFAULT_PORT = 8000
MAX_TOTAL_BYTES = 25 * 1024 * 1024
# Flask buffers the whole body before a handler runs, so without this a single
# POST can exhaust memory. Sized to admit the largest legitimate request: a
# document plus base64 attachments, which inflate by ~4/3.
MAX_REQUEST_BYTES = 40 * 1024 * 1024

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]", "::1"})


def _error(message, status=400, path=None):
    return jsonify({"error": message, "path": path}), status


def _hostname(url: str) -> str:
    """Hostname of a URL or authority, or "" if it cannot be parsed.

    urlsplit rather than string splitting: "http://127.0.0.1@evil.test" splits
    naively into something that looks like an allowed host, and it unwraps
    bracketed IPv6 literals correctly.
    """
    # Python and the WHATWG URL parser disagree about backslashes: browsers
    # normalise them before emitting Origin, Python does not, and the two
    # readings pick different hosts. Refuse rather than pick a side.
    if "\\" in url:
        return ""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def check_host() -> bool:
    """The DNS-rebinding defence.

    A rebound page is same-origin with this server and can read anything not
    checked, including the token embedded in the served page. What it cannot
    change is the Host header: it still carries the attacker's name. Applied
    to every request, GET included, because GET / is where the token lives.

    Parsed with urlsplit rather than rsplit(":"): a bracketed IPv6 host with
    no port, "[::1]", splits on the last colon into "[:" and is refused.
    """
    return _hostname(f"//{request.host or ''}") in ALLOWED_HOSTS


def guarded(view):
    """Per-process token plus an Origin allowlist, on top of the Host check
    that runs for every request."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        origin = request.headers.get("Origin", "")
        if origin and _hostname(origin) not in ALLOWED_HOSTS:
            return _error("cross-origin requests are refused", 403)
        if request.headers.get("X-HTMail-Token") != SESSION_TOKEN:
            return _error("missing or stale session token; reload the page",
                          403)
        return view(*args, **kwargs)
    return wrapper


def _json_body():
    """A malformed or non-object body is an error, not an empty request."""
    try:
        payload = request.get_json(silent=True)
    except RecursionError as exc:
        # silent=True only swallows ValueError, and json.loads recurses.
        raise DocumentError("the request body is nested too deeply") from exc
    if payload is None:
        raise DocumentError("the request body must be a JSON object")
    if not isinstance(payload, dict):
        raise DocumentError(
            f"the request body must be a JSON object, got "
            f"{type(payload).__name__}")
    return payload


def _document_from(payload):
    return validate_document(payload.get("document") or {})


def _text_field(entry, key, where, default=""):
    value = entry.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str):
        raise MessageError(f"{where}.{key} must be text, got "
                           f"{type(value).__name__}")
    return value


def _decode_files(entries, *, inline, budget=None):
    """Browser uploads arrive as base64. Nothing reads a server-side path.

    `budget` is shared between attachments and inline images so the two
    categories cannot each spend the full allowance.

    Every field is type-checked. None of them were, so an attachment that was
    not an object -- or one whose `data` was a number, or an inline image with
    no `cid` -- reached the handler and came back as an unhandled 500 with a
    stack trace, where every other malformed input in the app returns a
    sentence and a 400.
    """
    field = "inline_images" if inline else "attachments"
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        raise MessageError(f"{field} must be a list, got "
                           f"{type(entries).__name__}")
    out = []
    total = 0 if budget is None else budget[0]
    for i, entry in enumerate(entries):
        where = f"{field}[{i}]"
        if not isinstance(entry, dict):
            raise MessageError(f"{where} must be an object, got "
                               f"{type(entry).__name__}")
        # binascii.Error is a ValueError, so bad base64 already reads as a 400.
        data = base64.b64decode(_text_field(entry, "data", where))
        total += len(data)
        filename = _text_field(entry, "filename", where, "file") or "file"
        content_type = (_text_field(entry, "content_type", where)
                        or mimetypes.guess_type(filename)[0]
                        or "application/octet-stream")
        record = {"filename": filename,
                  "content_type": content_type, "data": data}
        if inline:
            cid = _text_field(entry, "cid", where)
            if not cid:
                raise MessageError(
                    f"{where}.cid is required; it is what the HTML refers to")
            record["cid"] = cid
        out.append(record)
    if total > MAX_TOTAL_BYTES:
        raise MessageError(
            f"attachments total {total // 1024 // 1024}MB, over the "
            f"{MAX_TOTAL_BYTES // 1024 // 1024}MB limit")
    if budget is not None:
        budget[0] = total
    return out


def _account_id(payload):
    return payload.get("account_id", "")


def _build_from_payload(payload, account):
    """The message, sent from `account`. The caller reads the account so
    that a send can take it together with its password, in one read."""
    doc = _document_from(payload)
    # Identity comes last, so a request cannot claim to be from an address
    # the selected account does not own. Everything else is caller-supplied.
    requested = payload.get("options") or {}
    if not isinstance(requested, dict):
        raise DocumentError("options must be an object", "options")
    if not draft_ids.made_for(requested.get("message_id"), account):
        # The draft id goes out only from the account and address details
        # minted it for, as recorded on this side: message_from and
        # message_account come from the page, which can be stale -- edited
        # from another tab -- or say anything at all. An id reviewed for
        # one mailbox must not go out from another, nor from a second
        # account that shares its address, so a new one is minted instead.
        requested = {**requested, "message_id": None}
    options = {
        **requested,
        "from_addr": account["from_addr"],
        "display_name": account["display_name"],
    }
    budget = [0]
    msg = build_message(
        doc, options,
        inline_images=_decode_files(payload.get("inline_images"), inline=True,
                                    budget=budget),
        attachments=_decode_files(payload.get("attachments"), inline=False,
                                  budget=budget),
    )
    return msg


def _offers(manifest: dict) -> list[dict]:
    """What the feed has that is not installed, with the person's marks."""
    recorded = marks.read()
    return [{**marks.of(recorded, "remote", entry["id"]), "tags": [], **entry}
            for entry in feed.pending(manifest, store.installed_revisions())]


def _feed_status() -> dict:
    cache = feed.read_cache()
    manifest = cache["manifest"]
    return {
        "url": config.feed_url(),
        "last_checked": cache["last_checked"],
        "auto_check": cache["auto_check"],
        "ever_installed": cache["ever_installed"],
        # The privacy gate. Decided here, where it is tested, rather than in
        # the browser: the client asks whether it may check, it does not
        # decide for itself.
        "should_check": feed.should_auto_check(cache, time.time()),
        "available": _offers(manifest) if manifest else [],
    }


def _record_tags(entries: list[dict]) -> None:
    """Keep the tags of downloaded presets. They are only for show, so not
    being able to is no reason to fail an install or a check."""
    try:
        marks.record_tags({e["id"]: e["tags"] for e in entries
                           if "tags" in e})
    except marks.MarksError:
        pass


def _downloaded(manifest: dict) -> list[dict]:
    """The manifest's entries for what is downloaded at that revision."""
    have = {(p["slug"], p["revision"]) for p in store.list_presets()
            if p["source"] == "remote"}
    return [e for e in manifest["presets"]
            if (e["id"], e["revision"]) in have]


def _check_feed(number: int) -> dict:
    """Fetch the manifest for a check that began, and return the latest."""
    fetched = feed.fetch_manifest(opener=FEED_OPENER)
    with data_locked():
        # One step. A newer revision installed in between would get the tags
        # this manifest has for the older one.
        manifest = feed.finish_check(number, fetched)
        _record_tags(_downloaded(manifest))
    return manifest


def _refuse_downgrades(entries: list[dict]) -> None:
    """Refuse to replace a preset with an older revision of itself. A feed
    rolled back to a previous version would otherwise quietly downgrade
    everyone who had already updated."""
    current = store.installed_revisions()
    for entry in entries:
        if entry["revision"] < current.get(entry["id"], 0):
            raise store.PresetError(
                f"the feed offers an older revision of {entry['id']!r} than "
                "the one installed; refusing to downgrade")


def _install(staged: list[tuple[dict, dict]]) -> list[dict]:
    """Write downloaded presets, all or none of them, in one step.

    Staging covers fetch and validation, but the writes themselves can still
    fail: a full disk, a revoked permission, a name the filesystem rejects.
    Undo what landed then. Recording the install is part of it, so that an
    answer that says it failed is never about presets that are there.
    """
    with data_locked():
        # Again, because another window may have installed a newer one while
        # this one was downloading.
        _refuse_downgrades([entry for entry, _ in staged])
        # Snapshot first: an install that replaces an existing preset must be
        # able to put the old one back, not delete it.
        before = {entry["id"]: store.snapshot_remote(entry["id"])
                  for entry, _ in staged}
        try:
            installed = [store.install_remote(entry, document)
                         for entry, document in staged]
            feed.write_cache(ever_installed=True)
        except Exception as exc:
            _put_back(before, exc)
            raise
        # A check that ended meanwhile may have brought newer tags.
        latest = feed.read_cache()["manifest"]
        _record_tags([*(entry for entry, _ in staged),
                      *(_downloaded(latest) if latest else [])])
        return installed


def _put_back(before: dict[str, bytes | None], cause: Exception) -> None:
    """Undo an install. Every staged slug, not only the ones whose write
    returned: a write that fails part-way has already touched its target.

    A rollback that itself fails used to be swallowed, so the user was told
    the install failed while a preset they already had was left damaged. Say
    so instead.
    """
    unrecovered = []
    for slug, previous in before.items():
        try:
            store.restore_remote(slug, previous)
        except store.PresetError as failure:
            unrecovered.append(str(failure))
    if unrecovered:
        raise store.PresetError(
            f"the install failed ({cause}) and putting the previous "
            f"presets back also failed: {'; '.join(unrecovered)}"
        ) from cause


def _require_preset(preset_id: str, *, offered: bool) -> tuple[str, str]:
    """The source and slug of a preset that is installed or, with
    `offered`, that the feed listed when it was last checked."""
    source, slug = store.parse_id(preset_id)
    if store.is_installed(preset_id):
        return source, slug
    manifest = feed.read_cache()["manifest"] if offered else None
    if source == "remote" and manifest and any(
            e["id"] == slug for e in manifest["presets"]):
        return source, slug
    raise store.PresetError(f"preset not found: {preset_id}")


def create_app() -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="static")
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES

    @app.before_request
    def _reject_foreign_host():
        if not check_host():
            return _error(
                "this server only answers to localhost; the request arrived "
                f"for host {request.host!r}", 403)

    @app.before_request
    def _require_token_for_the_api():
        """Reading was unauthenticated, so any process that could reach
        127.0.0.1 -- including one belonging to another account on a shared
        machine -- could list the user's accounts and read their drafts.

        Only the page itself is open, because that is what delivers the token
        to the browser.
        """
        if not request.path.startswith("/api/"):
            return None
        if request.headers.get("X-HTMail-Token") != SESSION_TOKEN:
            return _error("missing or stale session token; reload the page",
                          403)
        return None

    @app.after_request
    def _harden(response):
        # The UI can send mail, so it must not be framed and tricked into it.
        response.headers["X-Frame-Options"] = "DENY"
        # img-src admits https: because the preview is a srcdoc iframe, which
        # inherits this policy, and the email it shows is made of remote
        # images -- every shipped preset and the default image element. With
        # 'self' data: alone they rendered as broken boxes. Documents only
        # accept https and cid image URLs, so http: stays out. The browser
        # fetches them with no referrer, as a mail client loading images would.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; "
            "img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "base-uri 'none'; form-action 'none'")
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(DocumentError)
    def _document_error(exc):
        return _error(str(exc), 400, exc.path)

    @app.errorhandler(store.PresetError)
    def _preset_error(exc):
        status = 404 if "not found" in str(exc) else 400
        return _error(str(exc), status)

    @app.errorhandler(DataBusy)
    def _busy_error(exc):
        return _error(str(exc), 503)

    @app.errorhandler(marks.MarksError)
    def _marks_error(exc):
        return _error(str(exc), 500)

    @app.errorhandler(accounts.AccountError)
    def _account_error(exc):
        if isinstance(exc, accounts.AccountsBusy):
            return _error(str(exc), 503)
        if isinstance(exc, accounts.AccountChanged):
            return _error(str(exc), 409)
        status = 404 if "not found" in str(exc) else 400
        return _error(str(exc), status)

    @app.errorhandler(MessageError)
    def _message_error(exc):
        return _error(str(exc), 400)

    @app.errorhandler(sender.SendError)
    def _send_error(exc):
        # /api/send answers a maybe-delivered failure itself, with the
        # Message-ID; anything reaching here went nowhere.
        return jsonify({"error": str(exc), "path": None,
                        "maybe_delivered": exc.maybe_delivered}), 502

    @app.errorhandler(feed.FeedError)
    def _feed_error(exc):
        return _error(str(exc), 502)

    @app.errorhandler(InvalidURL)
    def _invalid_url(exc):
        # Raised at render time by an inline [label](url) that validation did
        # not see. Reported as a bad document rather than a crash.
        return _error(str(exc), 400)

    @app.errorhandler(ValueError)
    def _value_error(exc):
        # The stdlib refuses CR/LF in mail headers with a bare ValueError.
        # Without this it escapes as an unhandled 500.
        return _error(str(exc), 400)

    @app.errorhandler(OSError)
    def _io_error(exc):
        # A full disk or a revoked permission is a real server-side failure,
        # but it should read as one sentence rather than a stack trace.
        return _error(f"could not write to local storage: {exc}", 500)

    @app.errorhandler(413)
    def _too_large(exc):
        return _error(
            f"the request is larger than the "
            f"{MAX_REQUEST_BYTES // 1024 // 1024}MB limit", 413)

    @app.get("/")
    def index():
        return render_template("index.html", token=SESSION_TOKEN)

    @app.get("/api/presets")
    def list_presets():
        return jsonify({"presets": store.list_presets(),
                        "facets": tags.vocabulary(),
                        "notice": marks.problem()})

    @app.get("/api/presets/<path:preset_id>")
    def get_preset(preset_id):
        return jsonify({"document": store.load_preset(preset_id)})

    @app.post("/api/presets")
    @guarded
    def save_preset():
        payload = _json_body()
        entry = store.save_preset(payload.get("name", ""),
                                  _document_from(payload))
        return jsonify({"preset": entry})

    @app.delete("/api/presets/<path:preset_id>")
    @guarded
    def delete_preset(preset_id):
        store.delete_preset(preset_id)
        return jsonify({"deleted": preset_id})

    @app.post("/api/presets/<path:preset_id>/favorite")
    @guarded
    def favorite_preset(preset_id):
        wanted = _json_body().get("favorite")
        if not isinstance(wanted, bool):
            return _error("favorite must be true or false")
        # In one step with the look for the preset: another window may be
        # deleting it, and the star would wait for the next of that name.
        with data_locked():
            source, slug = _require_preset(preset_id, offered=True)
            marks.set_favorite(source, slug, wanted)
        return jsonify({"id": preset_id, "favorite": wanted})

    @app.post("/api/presets/<path:preset_id>/tags")
    @guarded
    def tag_preset(preset_id):
        payload = _json_body()
        with data_locked():
            source, slug = _require_preset(preset_id, offered=False)
            own = marks.change_own_tags(source, slug,
                                        add=payload.get("add", []),
                                        remove=payload.get("remove", []))
        return jsonify({"id": preset_id, "own_tags": own})

    @app.post("/api/render")
    @guarded
    def render():
        payload = _json_body()
        return jsonify({"html": render_document(_document_from(payload))})

    @app.post("/api/render/text")
    @guarded
    def render_plain():
        payload = _json_body()
        return jsonify({"text": render_text(_document_from(payload))})

    @app.get("/api/accounts")
    def list_accounts():
        listed = accounts.list_accounts()
        return jsonify({"accounts": listed,
                        "storage_mode": accounts.storage_mode(),
                        "unremoved_keychain_entries":
                            accounts.unremoved_keychain_entries(),
                        "providers": accounts.PROVIDERS})

    @app.post("/api/accounts")
    @guarded
    def save_account():
        payload = _json_body()
        if payload.get("id") and payload.get("revision") is None:
            # Without it a save from a form loaded long ago would replace
            # a newer one, from the other front end, unseen.
            raise accounts.AccountError(
                "revision is required to edit an account: reload it and "
                "save again")
        saved, stored = accounts.save_with_password(payload,
                                                    payload.get("password"))
        warning = None
        if stored == "file" and accounts.keyring_installed():
            warning = ("The keychain refused the password, so it is in "
                       "~/.htmail/accounts.json for now. It moves into the "
                       "keychain by itself once the keychain is unlocked.")
        return jsonify({"account": saved, "password_storage": stored,
                        "storage_mode": accounts.storage_mode(),
                        "warning": warning})

    @app.delete("/api/accounts/<account_id>")
    @guarded
    def delete_account(account_id):
        revision = request.args.get("revision")
        if revision is None:
            raise accounts.AccountError(
                "revision is required to delete an account: reload the "
                "list and try again")
        try:
            revision = int(revision)
        except ValueError:
            raise accounts.AccountError(
                f"revision must be an integer, got {revision!r}") from None
        accounts.delete_account(account_id, revision=revision)
        return jsonify({"deleted": account_id})

    @app.post("/api/accounts/<account_id>/test")
    @guarded
    def check_account(account_id):
        account, password = accounts.get_credentials(account_id)
        sender.check_connection(account, password, transport=TRANSPORT)
        return jsonify({"ok": True})

    @app.get("/api/feed")
    def feed_status():
        return jsonify(_feed_status())

    @app.post("/api/feed/check")
    @guarded
    def feed_check():
        payload = _json_body() if request.get_data() else {}
        automatic = payload.get("automatic", False)
        if not isinstance(automatic, bool):
            return _error("automatic must be true or false")
        number = feed.begin_check(automatic=automatic)
        if number is not None:
            _check_feed(number)
        return jsonify(_feed_status())

    @app.post("/api/feed/settings")
    @guarded
    def feed_settings():
        payload = _json_body()
        wanted = payload.get("auto_check")
        if not isinstance(wanted, bool):
            # bool("false") is True. A privacy switch must not be set by
            # whatever truthiness a caller happens to send.
            return _error("auto_check must be true or false")
        cache = feed.write_cache(auto_check=wanted)
        return jsonify({"auto_check": cache["auto_check"]})

    @app.post("/api/feed/install")
    @guarded
    def feed_install():
        payload = _json_body()
        wanted = payload.get("ids") or []
        if not isinstance(wanted, list) or not wanted:
            return _error("choose at least one preset to install")

        manifest = (feed.read_cache()["manifest"]
                    or _check_feed(feed.begin_check()))

        if not all(isinstance(i, str) for i in wanted):
            return _error("every preset id must be a string")
        if len(set(wanted)) != len(wanted):
            return _error("the same preset was requested more than once")

        by_id = {e["id"]: e for e in manifest["presets"]}
        unknown = [i for i in wanted if i not in by_id]
        if unknown:
            return _error(f"the feed does not offer {unknown[0]!r}", 404)

        _refuse_downgrades([by_id[i] for i in wanted])

        # Fetch and validate everything before writing anything. Writing as
        # we went meant a failure on the third preset left the first two on
        # disk while the UI reported the install had failed.
        staged, total = [], 0
        for preset_id in wanted:
            entry = by_id[preset_id]
            raw = feed.fetch_preset(entry, opener=FEED_OPENER)
            total += len(json.dumps(raw))
            if total > feed.INSTALL_MAX:
                return _error(
                    f"this install exceeds the "
                    f"{feed.INSTALL_MAX // 1024 // 1024}MB limit")
            # The gate. A downloaded preset is validated exactly like anything
            # typed into the editor before it is allowed onto disk.
            document = feed.preset_document(raw)
            staged.append((entry, document))

        return jsonify({"installed": _install(staged)})

    @app.post("/api/message/details")
    @guarded
    def details():
        payload = _json_body()
        account = accounts.get_account(_account_id(payload))
        msg = _build_from_payload(payload, account)
        draft_ids.remember(str(msg["Message-ID"]), account)
        return jsonify({**message_details(msg),
                        "message_from": account["from_addr"],
                        "message_account": account["id"]})

    @app.post("/api/send")
    @guarded
    def send():
        payload = _json_body()
        account, password = accounts.get_credentials(_account_id(payload))
        msg = _build_from_payload(payload, account)
        # Before delivery, so a resend after a failure that may have been
        # delivered finds the id recorded for this account.
        draft_ids.remember(str(msg["Message-ID"]), account)
        try:
            size, refused = sender.deliver(msg, account, password,
                                           transport=TRANSPORT)
        except sender.SendError as exc:
            if not exc.maybe_delivered:
                raise
            # The server may have it. The page keeps this id for the draft,
            # so a resend carries the same Message-ID and a recipient's mail
            # system can recognise the copy.
            return jsonify({"error": str(exc), "path": None,
                            "maybe_delivered": True,
                            "message_id": str(msg["Message-ID"]),
                            "message_from": account["from_addr"],
                            "message_account": account["id"]}), 502
        # The id goes back so the UI can show it: it is what a later reply
        # to this message has to name in In-Reply-To and References.
        # refused lists recipients the server turned away; everyone else
        # has the message, so sending again would duplicate it for them.
        return jsonify({"sent": True, "to": msg["To"], "size": size,
                        "message_id": msg["Message-ID"],
                        "refused": refused})

    return app


def main():
    parser = argparse.ArgumentParser(description="Compose and send HTML email")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    print(f"htmail running at {url}")
    if not args.no_browser:
        webbrowser.open(url)
    # 127.0.0.1 only. Never 0.0.0.0 -- there is no auth model that would make
    # exposing this sensible.
    create_app().run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
