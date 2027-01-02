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

from htmail.mail.address_header import AddressPolicy
from htmail.mail.recipients import CONTROL, MessageError, parse_recipients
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
# A main type that the header parser reads back exactly as written.
PLAIN_TOKEN = re.compile(r"[A-Za-z0-9!#$&^_.+-]+")
# Each header that holds a typed list: its option, and its name in messages.
LISTS = {"To": ("to", "the recipient list"), "Cc": ("cc", "cc"),
         "Bcc": ("bcc", "bcc"), "Reply-To": ("reply_to", "reply-to")}


def _bounded(value, limit, field):
    text = value or ""
    if not isinstance(text, str):
        raise MessageError(f"{field} must be text")
    if len(text) > limit:
        raise MessageError(
            f"{field} is {len(text):,} characters, over the {limit:,} limit")
    return text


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


def _file_type(content_type: str) -> tuple[str, str]:
    """The maintype and subtype an uploaded file is sent under.

    A file's bytes go out as base64, which RFC 2046 5.2 forbids for
    message/rfc822, partial and external-body, and RFC 2045 6.4 for
    multipart/*. The other message types are treated alike for simplicity.
    A mail program that follows the rule shows such a part as a broken nested
    mail, and the standard library fails on message/delivery-status. They
    travel as plain bytes, which keeps the file as it was.

    The header parser decodes encoded words and drops comments afterwards,
    so a main type that is not a plain token could still be read as one of
    these and is treated the same.
    """
    maintype, _, subtype = content_type.partition("/")
    name = maintype.partition(";")[0].strip()
    if name and (name.lower() in ("message", "multipart")
                 or not PLAIN_TOKEN.fullmatch(name)):
        return "application", "octet-stream"
    return maintype, subtype


def _typed_lists(options) -> dict[str, list]:
    return {header: parse_recipients(
                _bounded(options.get(key), MAX_ADDRESS_FIELD, field),
                field, header)
            for header, (key, field) in LISTS.items()}


def build_message(doc, options, inline_images=(), attachments=()):
    lists = _typed_lists(options)
    if not lists["To"]:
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
    for name in ("To", "Cc", "Bcc"):
        if lists[name]:
            msg[name] = lists[name]
    # undisclosed-recipients:; is a To, but someone has to get the message.
    if not envelope(msg)[1]:
        raise MessageError("a recipient is required")
    msg["Subject"] = _bounded(options.get("subject", ""), MAX_SUBJECT,
                              "the subject")
    msg["Reply-To"] = lists["Reply-To"] or from_addr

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
            maintype, subtype = _file_type(image["content_type"])
            html_part.add_related(
                image["data"], maintype=maintype, subtype=subtype,
                cid=f'<{image["cid"]}>', filename=image["filename"])

    for attachment in attachments:
        maintype, subtype = _file_type(attachment["content_type"])
        msg.add_attachment(attachment["data"], maintype=maintype,
                           subtype=subtype or "octet-stream",
                           filename=attachment["filename"])

    _seal_boundaries(msg)
    return msg


def _addresses(msg, *names) -> list[str]:
    return [address.addr_spec for name in names
            for header in msg.get_all(name, [])
            for address in header.addresses]


def envelope(msg) -> tuple[str, list[str]]:
    """SMTP MAIL FROM and RCPT TO. The recipients are the addresses that the
    headers were written from, not found again in their text.

    Bcc lives here and nowhere else: it is a recipient, not a header.
    """
    sender = getaddresses([str(msg["Sender"] or msg["From"])])[0][1]
    return sender, _addresses(msg, "To", "Cc", "Bcc")


def needs_smtputf8(msg) -> bool:
    """Whether an address in the message is not ASCII. Reply-To counts too:
    without SMTPUTF8 there is no way to write such an address in a header,
    and Python writes a broken one or, from 3.15 on, fails."""
    sender, recipients = envelope(msg)
    replies = _addresses(msg, "Reply-To")
    return not "".join([sender, *recipients, *replies]).isascii()


def wire_bytes(msg) -> bytes:
    """The exact DATA the transport sends: CRLF line endings, Bcc removed.

    Mirrors smtplib.SMTP.send_message, which the transport no longer calls,
    so that details, the size report and the socket all read one value.
    AddressPolicy also writes To, Cc and Reply-To in the read back of a typed
    list, so what is checked there is what is sent.
    """
    stripped = copy.copy(msg)   # __delitem__ rebinds _headers; msg is intact
    del stripped["Bcc"]
    del stripped["Resent-Bcc"]
    policy = AddressPolicy(utf8=needs_smtputf8(msg))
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

    Only the text of To, Cc and Reply-To is the message's own. Python's
    parser drops the quotes of "a..b"@example.com, and on 3.11 and 3.12 it
    puts a space into a long name, so its text is not what was sent. That
    the bytes hold these people is already proved: parse_recipients has read
    each typed list back from the bytes that wire_bytes writes for it, and
    _from_header the From address, which is the Reply-To if none is typed.
    """
    raw = wire_bytes(msg)
    sent = BytesParser(policy=default_policy).parsebytes(raw)
    lines = [[name, str(msg[name] if name in ("To", "Cc", "Reply-To")
                        else value)] for name, value in sent.items()]
    _, recipients = envelope(msg)
    return {
        "headers": dict(lines),
        # The same headers as pairs, because JSON object order does not
        # survive jsonify: it sorts keys, and the dialog showed them sorted.
        "header_lines": lines,
        "bcc": str(msg["Bcc"] or ""),
        "recipients": recipients,
        "message_id": str(sent["Message-ID"]),
        "tree": _tree(sent),
        "parts": [p.get_content_type() for p in sent.walk()],
        "size": len(raw),
    }
