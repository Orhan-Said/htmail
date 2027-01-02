"""A message as the MCP server builds it, shows it, and previews it.

The server sends nothing the user has not confirmed, so the confirmation is
the part that matters: it is written from the built message's own headers
and its own plain-text part, never from anything the caller describes.
"""
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import unicodedata
from html.parser import HTMLParser

from htmail import config
from htmail.mail import draft_ids
from htmail.mail.accounts import security_of
from htmail.mail.message import MessageError, build_message
from htmail.render.document import (
    ZONES,
    DocumentError,
    render_document,
    validate_document,
)
from htmail.render.inline import BLANK

# Everything else the message needs comes from the account (who it is from)
# or the document (its subject and content). A caller cannot name a sender.
# A message_id is used only by the account and address it was made for.
OPTION_KEYS = ("to", "cc", "bcc", "reply_to", "in_reply_to", "references",
               "message_id")

# The longest gaps the form shows as they are. The presets that come with
# htmail have none over one blank line, or over two spaces in a line.
MOST_BLANK_LINES = 3
MOST_BLANKS = 40

SECURITY_NAMES = {"starttls": "STARTTLS", "tls": "SSL/TLS",
                  "none": "no encryption"}

# Lives as long as the server process, which is as long as any confirmation
# it asks can be answered.
_VERSION_KEY = secrets.token_bytes(32)

PREVIEW_CSP = ("default-src 'none'; img-src https: data:; "
               "style-src 'unsafe-inline'; base-uri 'none'; "
               "form-action 'none'")
_PREVIEW_HEAD = ('<head>'
                 f'<meta http-equiv="Content-Security-Policy" '
                 f'content="{PREVIEW_CSP}">'
                 '<meta name="referrer" content="no-referrer">')
PREVIEW_KEEP_SECONDS = 7 * 24 * 3600
_PREVIEW_NAME = re.compile(r"[0-9a-f]{32}\.html")


def validate(document: dict) -> dict:
    """The app's own validation, plus one rule of this server's.

    The app accepts cid: image sources because it attaches the image they
    name. Nothing sent through this server attaches anything, so such an
    image would arrive broken: refused here, at the field, instead.
    """
    doc = validate_document(document)
    for zone in ZONES:
        for i, block in enumerate(doc[zone]["blocks"]):
            src = block.get("src", "") if block["type"] == "image" else ""
            if src and not src.lower().startswith("https:"):
                raise DocumentError(
                    "images must be https: URLs here; a cid: image needs "
                    "an attachment, which only the htmail app can add",
                    f"{zone}.blocks[{i}].src")
    return doc


def build(account: dict, document: dict, options: dict):
    unknown = sorted(set(options) - set(OPTION_KEYS))
    if unknown:
        raise MessageError(
            f"unknown option '{unknown[0]}'; the options are "
            + ", ".join(OPTION_KEYS))
    doc = validate(document)
    msg = build_message(doc, {
        **options,
        "subject": doc["subject"],
        "from_addr": account["from_addr"],
        "display_name": account["display_name"],
    })
    if options.get("message_id"):
        # Checked as the message carries it, bracketed, whatever spacing the
        # caller sent. The draft_ids module says why an id is tied to its
        # account and address.
        message_id = str(msg["Message-ID"])
        if not draft_ids.made_for(message_id, account):
            raise MessageError(
                f"message_id {message_id} was not made for this account "
                f"and address ({account['from_addr']}) by htmail. Leave "
                "message_id out to have a new one made.")
    return msg


def _header_lines(msg) -> list[str]:
    lines = [f"From: {msg['From']}", f"To: {msg['To']}"]
    for name in ("Cc", "Bcc"):
        if msg[name]:
            lines.append(f"{name}: {msg[name]}")
    sender = msg["From"].addresses[0].addr_spec
    if str(msg["Reply-To"]) != sender:
        lines.append(f"Reply-To: {msg['Reply-To']}")
    for name in ("In-Reply-To", "References"):
        if msg[name]:
            lines.append(f"{name}: {msg[name]}")
    lines.append(f"Subject: {msg['Subject']}")
    return lines


class _Addresses(HTMLParser):
    """Every link target and image source in the HTML, in order, once."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        for attribute, kind in (("href", "link"), ("src", "image")):
            value = values.get(attribute)
            if value and (kind, value) not in self.found:
                self.found.append((kind, value))


def _addresses(msg) -> list[str]:
    """Read from the HTML part that will be delivered, not the document.

    The plain-text part names no image at all and drops the target of an
    inline [label](url) link, so a form showing only the text would let a
    tracking pixel or a misleading link through unseen. This list is never
    shortened.
    """
    parser = _Addresses()
    parser.feed(msg.get_payload()[1].get_content())
    parser.close()
    if not parser.found:
        return ["Links and images: none"]
    return ["Links and images:",
            *(f"- {kind}: {value}" for kind, value in parser.found)]


def _body(msg) -> str:
    """The plain-text part in full. Anything cut from it would be sent
    without the user having been shown it."""
    return msg.get_payload()[0].get_content().rstrip("\n")


def account_version(account: dict, password: str | None) -> str:
    """A short tag that changes whenever anything about the account does.

    The question has to change when the account does, or an edit made in
    the app while the form is open goes out unseen: a new server, login,
    encryption setting or password. Most of that cannot be shown, and the
    password must not be, so the question carries this instead. It is an
    HMAC under a key that exists only in this process, so the tag says
    nothing about the password to anyone who reads the form.
    """
    # Not the revision: it also changes when htmail itself moves the
    # password into the keychain, which the user did not do and which
    # changes nothing about what is sent.
    settings = {k: v for k, v in account.items() if k != "revision"}
    data = json.dumps({"account": settings, "password": password},
                      sort_keys=True).encode("utf-8")
    return hmac.new(_VERSION_KEY, data, "sha256").hexdigest()[:12]


def _account_line(account: dict, password: str | None) -> str:
    security = SECURITY_NAMES[security_of(account)]
    return (f"Account: {account['label']} -- {account['user']} on "
            f"{account['host']}:{account['port']}, {security} "
            f"(settings version {account_version(account, password)})")


def _code(char: str) -> str:
    """What the form shows for `char`, which is drawn as nothing: itself if
    it is a space or a line break, or belongs inside a word or an emoji."""
    if char in "\n\t\u200c\u200d" or unicodedata.category(char) in ("Zs", "Mn"):
        return char
    return f"[U+{ord(char):04X}]"


def _gap(blank: re.Match) -> str:
    """What the form shows for a run of such characters. A long one would
    push what follows out of sight, so it is counted."""
    run = blank[0]
    lines = run.count("\n") - 1
    if lines > MOST_BLANK_LINES:
        size, around = f"{lines} blank lines", "\n\n"
    elif len(run) > MOST_BLANKS:
        size, around = f"{len(run)} blank characters", " "
    else:
        return "".join(map(_code, run))
    hidden = dict.fromkeys(
        f"U+{ord(char):04X}" for char in run if not char.isspace())
    if hidden:
        size += ", with " + ", ".join(hidden)
    return f"{around}[{size}]{around}"


def confirmation(account: dict, msg, *, preview_path,
                 password: str | None) -> str:
    """The question put to the user before a send.

    It must come out identical for identical input: the SDK pins the
    user's answer to the exact text asked, so Date and Message-ID, minted
    afresh on every build, stay out of it.

    Nothing in it is hidden. A terminal code in a subject once rewrote the
    To line above it, and blank lines pushed the end of an email out of sight.
    """
    lines = ["Send this email?", "", *_header_lines(msg),
             _account_line(account, password)]
    if preview_path is not None:
        lines.append(f"HTML version: {preview_path.as_uri()}")
    lines += ["", *_addresses(msg),
              "", "--- Plain-text version ---", _body(msg)]
    return BLANK.sub(_gap, "\n".join(lines))


def _drop_old_previews(folder) -> None:
    """Delete each preview last written over PREVIEW_KEEP_SECONDS ago.

    It holds a whole email, and nothing else deletes it. A file with a name
    write_preview does not give stays, and one that cannot be deleted does
    not stop the preview being written now.
    """
    oldest = time.time() - PREVIEW_KEEP_SECONDS
    for path in folder.iterdir():
        if _PREVIEW_NAME.fullmatch(path.name):
            with contextlib.suppress(OSError):
                if path.lstat().st_mtime < oldest:
                    path.unlink()


def write_preview(document: dict):
    """The rendered HTML, as a file the user can open in a browser.

    Named by its content, so the same document always lands on the same
    path, which keeps a confirmation that names it the same text from one
    round to the next. A browser opening a local file applies no policy of
    its own, so the page carries one that admits images and nothing else.
    """
    html = render_document(validate(document))
    html = html.replace("<head>", _PREVIEW_HEAD, 1)
    data = html.encode("utf-8")
    name = hashlib.sha256(data).hexdigest()[:32] + ".html"
    folder = config.previews_dir()
    _drop_old_previews(folder)
    path = folder / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o600)   # O_CREAT's mode is ignored for an existing file
    return path
