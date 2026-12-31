"""Document plus send options to an EmailMessage.

The nesting is built only as deep as the content needs:
  alternative                    plain message
  alternative > related          inline images
  mixed > alternative            attachments
  mixed > alternative > related  both

Message details and sending are separate requests, so the message is built
twice. Both builds have to produce the same bytes, or details describes a
message that is never sent: the Message-ID is carried from one to the other,
MIME boundaries are derived from the content rather than drawn at random, and
both read the one serialisation in wire_bytes(). Only the Date differs, because
it is stamped when the message is built.
"""
import copy
import hashlib
import io
import re
import secrets
from email import errors as email_errors
from email.generator import BytesGenerator
from email.headerregistry import Address
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as default_policy
from email.utils import formatdate, getaddresses

from htmail.render.document import render_document
from htmail.render.text import render_text

# The document's subject is capped by document validation, but the subject
# actually sent comes from the request options, which validation never sees.
MAX_SUBJECT = 998        # RFC 5322 line limit
MAX_ADDRESS_FIELD = 4_000
MAX_REFERENCES = 50
MAX_MESSAGE_ID = 250
# RFC 5322 msg-id, restricted to printable ASCII with no angle brackets, no
# whitespace and exactly one @. Strict on purpose: it goes into a header.
MESSAGE_ID = re.compile(r"\A<[!-;=?A-~]+@[!-;=?A-~]+>\Z")
# The patterns below read a masked recipient list, see
# _mask_quotes_and_comments, where "___" stands for one quoted string.
# A space, in them and in the code that goes with them, is whatever
# str.isspace says, a no-break space included; \s is the same set.
# One address: local@domain, or a word or a quoted string on its own.
ONE_ADDRESS = re.compile(
    r'("_*"|[^\s()<>\[\]:;,@\\"]+)'
    r'(?:\s*(@)\s*(\[[^\]]*\]|[^\s()<>\[\]:;,@\\"]+))?')
# A name, if any, then <address> at the end.
NAME_AND_ADDRESS = re.compile(r"([^<>]*)<([^<>]*)>")
GROUP_NAME = re.compile(r"[^:<>@\[\]]*:")
# C0, DEL and C1: Unicode category Cc.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class MessageError(ValueError):
    pass


def _bounded(value, limit, field):
    text = value or ""
    if not isinstance(text, str):
        raise MessageError(f"{field} must be text")
    if len(text) > limit:
        raise MessageError(
            f"{field} is {len(text):,} characters, over the {limit:,} limit")
    return text


def _mask_quotes_and_comments(text: str) -> str:
    """text, same length, with quoted strings and comments blanked out.

    A quoted string becomes "___" and a (nested) comment a run of spaces,
    so nothing inside either counts as part of the list's punctuation, and a
    place in the result is the same place in text. One that never closes is
    left as typed, or it would hide the addresses after it from the checks.
    """
    masked = list(text)
    quoted, depth, opened, i = False, 0, 0, 0
    while i < len(text):
        char = text[i]
        if char == "\\":
            # An escaped quote or bracket opens and closes nothing.
            i += 2
            continue
        if quoted:
            if char == '"':
                quoted = False
                masked[opened:i + 1] = '"' + "_" * (i - opened - 1) + '"'
        elif char == "(":
            opened = opened if depth else i
            depth += 1
        elif depth:
            if char == ")":
                depth -= 1
                if not depth:
                    masked[opened:i + 1] = " " * (i + 1 - opened)
        elif char == '"':
            quoted, opened = True, i
        i += 1
    return "".join(masked)


def _has_stray_semicolon(masked: str) -> bool:
    """Whether a ; separates addresses, where it would cut the list short."""
    # A ; after the last address separates nothing and so loses no one.
    end = len(masked)
    while end and (masked[end - 1].isspace() or masked[end - 1] in ",;"):
        end -= 1
    in_group = False
    for index, char in enumerate(masked):
        if char == ":":
            in_group = True
        elif char == ";":
            # Elsewhere the only ; that means anything ends a group.
            if not in_group and index < end:
                return True
            in_group = False
    return False


def _trimmed(masked: str, start: int, end: int) -> tuple[int, int]:
    """The span without the spaces around it or a group's closing ;."""
    while start < end and masked[start].isspace():
        start += 1
    while start < end and (masked[end - 1].isspace() or masked[end - 1] == ";"):
        end -= 1
    return start, end


def _item_spans(masked: str):
    """Where each comma-separated item is, group names and blanks left out."""
    offset = 0
    for piece in masked.split(","):
        start, end = offset, offset + len(piece)
        offset = end + 1
        name = GROUP_NAME.match(masked, start, end)
        start, end = _trimmed(masked, name.end() if name else start, end)
        if start < end:
            yield start, end


def _one_address(text: str, masked: str, start: int, end: int) -> str | None:
    """The span as one address, if that is all it is."""
    start, end = _trimmed(masked, start, end)
    found = ONE_ADDRESS.fullmatch(masked, start, end)
    if not found:
        return None
    # Taken from text, without any spaces around the @.
    return "".join(text[found.start(part):found.end(part)]
                   for part in (1, 2, 3) if found.group(part))


def _item_address(text: str, masked: str, start: int, end: int) -> str | None:
    """The one address an item of the list stands for, if it is one."""
    bracketed = NAME_AND_ADDRESS.fullmatch(masked, start, end)
    if not bracketed:
        return _one_address(text, masked, start, end)
    address = _one_address(text, masked, *bracketed.span(2))
    # An @ in the name may be a second recipient, unless the whole name is
    # the address again.
    if "@" in bracketed.group(1):
        name = _one_address(text, masked, *bracketed.span(1))
        if (name is None or address is None
                or _unquoted(name) != _unquoted(address)):
            return None
    return address


def _unquoted(address: str) -> str:
    # The header drops quotes a local part did not need, so compare without.
    return re.sub(r'\\(.)|"', lambda m: m.group(1) or "", address)


def _read_back(value: str) -> list[str] | None:
    """The addresses mail software finds in value, or None if it gives up."""
    probe = EmailMessage()
    try:
        probe["To"] = value
        found = getaddresses([str(probe["To"])])
    except (AttributeError, IndexError, RecursionError, UnboundLocalError,
            email_errors.MessageError):
        # On malformed lists the header parser fails with whatever its bug
        # happens to raise. A line break is a ValueError and stays one.
        return None
    return [address for _, address in found if address]


def _recipients(value: str, field: str) -> str:
    """value, unless mail software would read other recipients from it.

    The rule: one item between commas is one recipient, and what is read back
    must be exactly those recipients, in order. An item is one address, or a
    name followed by one <address>. Such a name has no @ outside quotes and
    comments unless all of it is that same address. A group's name and its
    closing ; belong to no item. Without this, a@x.com; b@x.com and
    a@x.com "b@x.com" would go to a@x.com alone and be reported as sent.
    """
    masked = _mask_quotes_and_comments(value)
    typed = [_item_address(value, masked, start, end)
             for start, end in _item_spans(masked)]
    read_back = _read_back(value)
    if (_has_stray_semicolon(masked) or None in typed or read_back is None
            or list(map(_unquoted, typed)) != list(map(_unquoted, read_back))):
        raise MessageError(
            f"{field} would lose an address; separate addresses with commas")
    return value


def bracket_id(message_id: str) -> str:
    """A Message-ID in the form a message carries it: trimmed, bracketed."""
    mid = message_id.strip()
    return mid if mid.startswith("<") else f"<{mid}>"


def _checked_id(value, field="the message id") -> str:
    mid = bracket_id(_bounded(value, MAX_MESSAGE_ID, field))
    if not MESSAGE_ID.match(mid):
        raise MessageError(
            f"{field} {mid!r} is not a message id of the form <local@domain>")
    return mid


def _sender_domain(from_addr: str) -> str:
    """The sender's domain in the ASCII form a Message-ID can carry.

    An internationalised domain is accepted by the account form, and the
    raw name in the id broke both details and send with an ascii codec error.
    """
    _, at, domain = from_addr.rpartition("@")
    if not at or not domain:
        raise MessageError(f"the from address {from_addr!r} has no domain")
    # getaddresses refuses me@[1.2.3.4] only from some patch releases on
    # (3.11.9 accepts it), so the rule is stated here, not inherited.
    if domain.startswith("["):
        raise MessageError(
            f"the from address {from_addr!r} uses a domain literal; "
            "use a domain name")
    try:
        return domain.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise MessageError(
            f"the from address {from_addr!r} has a domain that cannot be "
            f"written in ASCII ({exc})") from None


def _message_id(value, from_addr: str) -> str:
    """The caller's id, checked, or a new one on the sender's own domain.

    email.utils.make_msgid would put this machine's hostname into every
    message sent, and its process id beside it. A supplied id is the one
    details minted for this draft, so it has to be on the same domain: one
    carried across a change of account would claim the wrong sender.
    """
    domain = _sender_domain(from_addr)
    if value is None or value == "":
        return _checked_id(f"<{secrets.token_hex(16)}@{domain}>",
                           "the generated message id")
    mid = _checked_id(value)
    if mid[1:-1].rpartition("@")[2].lower() != domain:
        raise MessageError(
            f"the message id {mid} is not on the sending domain {domain}; "
            "it was made for a different from address")
    return mid


def _from_header(display: str, from_addr: str):
    """The From header, naming exactly the account's address.

    The address is put in a header and read back the way envelope() reads
    it, and has to come back unchanged. user@foo>bar.com comes back as
    user@foo, and me@example.com. as <>, which sent with an empty envelope
    sender while details showed From: <>. A quoted local part such as
    "foo,bar"@example.com comes back whole and is kept.

    Address quotes the display name, so a name like
    "Real Person <attacker@evil.com>" cannot replace the real mailbox, and,
    unlike formataddr, it accepts an internationalised domain. Its parser
    raises HeaderParseError, which is not a ValueError, so both are caught.
    """
    for text, field in ((from_addr, "the from address"),
                        (display, "the display name")):
        if CONTROL.search(text):
            raise MessageError(f"{field} {text!r} contains a control character")
    _sender_domain(from_addr)
    if getaddresses([from_addr]) != [("", from_addr)]:
        raise MessageError(
            f"the from address {from_addr!r} is not a single email address")
    probe = EmailMessage()
    probe["From"] = from_addr
    header = probe["From"]
    read_back = [a.addr_spec for a in header.addresses]
    # A non-ASCII local part is legal over SMTPUTF8, which the transport
    # asks for. Every other defect means the parser guessed.
    if any(not isinstance(d, email_errors.NonASCIILocalPartDefect)
           for d in header.defects):
        raise MessageError(
            f"the from address {from_addr!r} is not a valid email address")
    if read_back != [from_addr]:
        raise MessageError(
            f"the from address {from_addr!r} is read back by mail software "
            f"as {', '.join(read_back)}; write it that way")
    if not display:
        return from_addr
    try:
        sender = Address(display_name=display, addr_spec=from_addr)
        # Building the Address does not encode it. A lone surrogate got
        # this far and then failed writing the real header.
        EmailMessage()["From"] = sender
    except (ValueError, email_errors.MessageError) as exc:
        raise MessageError(
            f"the from address {from_addr!r} cannot be sent with the display "
            f"name {display!r}: {exc}") from None
    return sender


def check_sender(from_addr: str, display_name: str) -> None:
    """Raise MessageError unless build_message can send as this pair.

    The account form calls it, so an account that saves is one that sends.
    A trial Message-ID is minted too: the idna codec maps some characters
    to a space, and a long address makes an id over the limit, so an
    address can pass the From check and still fail every send.
    """
    _from_header(_bounded(display_name, MAX_ADDRESS_FIELD, "the display name"),
                 _bounded(from_addr, MAX_ADDRESS_FIELD, "the from address"))
    _message_id(None, from_addr)


def _reference_chain(parent: str, references) -> str:
    """RFC 5322 3.6.4: the parent's References, then the parent itself.

    Every id is checked: a pasted chain is the likeliest place for a stray
    word or a missing bracket, and a malformed References header is quietly
    ignored by the clients that thread on it.
    """
    if not isinstance(references, list):
        raise MessageError("references must be a list of message ids")
    if len(references) > MAX_REFERENCES:
        raise MessageError(
            f"the reference chain has {len(references)} entries, over "
            f"the {MAX_REFERENCES} limit")
    chain = []
    for reference in references:
        mid = _checked_id(reference, "a reference message id")
        if mid not in chain:
            chain.append(mid)
    if parent in chain:
        chain.remove(parent)
    return " ".join([*chain, parent])


def _seal_boundaries(msg) -> None:
    """Fix every multipart boundary from a digest of the content.

    Left unset, the generator draws a random boundary each time the message
    is flattened, so two builds of the same message can never be compared.
    The digest covers every leaf, so a body cannot contain its own boundary
    without a sha-256 preimage.
    """
    digest = hashlib.sha256(msg["Message-ID"].encode("ascii"))
    for part in msg.walk():
        if not part.is_multipart():
            digest.update(part.as_bytes())
    seed = digest.hexdigest()
    multiparts = (p for p in msg.walk() if p.is_multipart())
    for index, part in enumerate(multiparts):
        token = hashlib.sha256(f"{seed}:{index}".encode()).hexdigest()[:32]
        part.set_boundary(f"htmail-{token}")


def build_message(doc, options, inline_images=(), attachments=()):
    # Bounded before .strip(), not after: a non-string recipient reached
    # .strip() first and came back as an unhandled 500 instead of a 400.
    to = _bounded(options.get("to"), MAX_ADDRESS_FIELD,
                  "the recipient list").strip()
    if not to:
        raise MessageError("a recipient is required")

    from_addr = _bounded(options.get("from_addr"), MAX_ADDRESS_FIELD,
                         "the from address").strip()
    if not from_addr:
        raise MessageError("a from address is required")

    # Checked before the id is minted from its domain.
    display = _bounded(options.get("display_name"), MAX_ADDRESS_FIELD,
                       "the display name").strip()
    sender = _from_header(display, from_addr)
    msg = EmailMessage()
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = _message_id(options.get("message_id"), from_addr)
    msg["From"] = sender
    msg["To"] = _recipients(to, "the recipient list")
    for name, key in (("Cc", "cc"), ("Bcc", "bcc")):
        if options.get(key):
            msg[name] = _recipients(
                _bounded(options[key], MAX_ADDRESS_FIELD, key), key)
    msg["Subject"] = _bounded(options.get("subject", ""), MAX_SUBJECT,
                              "the subject")
    # The one caller-supplied header the bounds were written for and missed.
    msg["Reply-To"] = _bounded(options.get("reply_to"), MAX_ADDRESS_FIELD,
                               "reply-to").strip() or from_addr

    parent = _bounded(options.get("in_reply_to", ""), MAX_ADDRESS_FIELD,
                      "the message id").strip()
    references = options.get("references") or []
    if parent:
        parent = _checked_id(parent, "the in-reply-to message id")
        msg["In-Reply-To"] = parent
        msg["References"] = _reference_chain(parent, references)
    elif references:
        # Dropping the chain silently would send an unthreaded message the
        # user believes is a reply.
        raise MessageError(
            "a reference chain was given without the message it replies to; "
            "fill in In reply to with the parent's Message-ID")

    msg.set_content(render_text(doc))
    msg.add_alternative(render_document(doc), subtype="html")

    if inline_images:
        # Payload 1 is the HTML part. add_related turns it into a
        # multipart/related holding the HTML plus its images, which leaves
        # multipart/alternative outermost. That is the stdlib idiom and every
        # major client reads it.
        html_part = msg.get_payload()[1]
        for image in inline_images:
            maintype, _, subtype = image["content_type"].partition("/")
            html_part.add_related(
                image["data"], maintype=maintype, subtype=subtype,
                cid=f'<{image["cid"]}>', filename=image["filename"])

    for attachment in attachments:
        maintype, _, subtype = attachment["content_type"].partition("/")
        msg.add_attachment(attachment["data"], maintype=maintype,
                           subtype=subtype or "octet-stream",
                           filename=attachment["filename"])

    _seal_boundaries(msg)
    return msg


def envelope(msg) -> tuple[str, list[str]]:
    """SMTP MAIL FROM and RCPT TO, worked out the way smtplib does it.

    Bcc lives here and nowhere else: it is a recipient, not a header.
    """
    sender = getaddresses([str(msg["Sender"] or msg["From"])])[0][1]
    fields = [str(v) for name in ("To", "Cc", "Bcc")
              for v in msg.get_all(name, [])]
    return sender, [addr for _, addr in getaddresses(fields) if addr]


def needs_smtputf8(msg) -> bool:
    sender, recipients = envelope(msg)
    return not "".join([sender, *recipients]).isascii()


def wire_bytes(msg) -> bytes:
    """The exact DATA the transport sends: CRLF line endings, Bcc removed.

    Mirrors smtplib.SMTP.send_message, which the transport no longer calls,
    so that details, the size report and the socket all read one value.
    """
    stripped = copy.copy(msg)   # __delitem__ rebinds _headers; msg is intact
    del stripped["Bcc"]
    del stripped["Resent-Bcc"]
    policy = msg.policy.clone(utf8=True) if needs_smtputf8(msg) else msg.policy
    with io.BytesIO() as buffer:
        BytesGenerator(buffer, policy=policy).flatten(stripped,
                                                      linesep="\r\n")
        return buffer.getvalue()


def _tree(part) -> dict:
    node = {"type": part.get_content_type()}
    if part.is_multipart():
        node["children"] = [_tree(child) for child in part.iter_parts()]
        return node
    if part.get_filename():
        node["filename"] = part.get_filename()
    node["size"] = len(part.get_payload(decode=True) or b"")
    return node


def message_details(msg) -> dict:
    """Read back from the wire bytes, not from the object that produced them.

    Curating a handful of headers from the object hid the MIME headers,
    Date and Message-ID, and measured a size with LF line endings that the
    server never sees.
    """
    raw = wire_bytes(msg)
    sent = BytesParser(policy=default_policy).parsebytes(raw)
    _, recipients = envelope(msg)
    return {
        "headers": {name: str(value) for name, value in sent.items()},
        # The same headers as pairs, because JSON object order does not
        # survive jsonify: it sorts keys, and the dialog showed them sorted.
        "header_lines": [[name, str(value)] for name, value in sent.items()],
        "bcc": str(msg["Bcc"] or ""),
        "recipients": recipients,
        "message_id": str(sent["Message-ID"]),
        "tree": _tree(sent),
        "parts": [p.get_content_type() for p in sent.walk()],
        "size": len(raw),
    }
