"""Helpers shared by the test_recipients*.py modules.

Every expected value there is written out. A list is either refused with a
sentence that says what to change, or it reaches exactly the people typed,
and the SMTP recipients, the header on the wire and message details agree.
"""
import re
from email.errors import NonASCIILocalPartDefect
from email.parser import Parser
from email.policy import default
from email.utils import getaddresses

import pytest

from htmail.mail.message import MessageError, build_message, wire_bytes
from htmail.render.document import empty_document

DOCUMENT = empty_document()
HEADERS = {"to": "To", "cc": "Cc", "bcc": "Bcc", "reply_to": "Reply-To"}
COMMAS = "separate addresses with commas"


def build(**options):
    # The sender's domain appears in no list below, so an address found in
    # the message can only have come from the list.
    return build_message(DOCUMENT, {
        "to": "first@y.example", "from_addr": "me@sender.example",
        "subject": "Hi", **options})


def refusal(**options) -> str:
    with pytest.raises(MessageError) as caught:
        build(**options)
    return str(caught.value)


def raw_header(msg, header) -> str:
    """The header's lines as they are sent, folds included."""
    head = wire_bytes(msg).decode("utf-8").partition("\r\n\r\n")[0] + "\r\n"
    return re.search(rf"^{header}:.*\r\n(?:[ \t].*\r\n)*", head, re.MULTILINE)[0]


def raw_value(msg, header) -> str | None:
    """The header as it is sent, with nothing decoded, on one line."""
    value = Parser().parsestr(wire_bytes(msg).decode("utf-8"))[header]
    return value and re.sub(r"[\r\n]", "", value)


def as_read(msg, header):
    """The header as a mail program finds it in the bytes that are sent."""
    sent = wire_bytes(msg).decode("utf-8")
    read = Parser(policy=default).parsestr(sent)[header]
    if read is not None:
        assert [defect for defect in read.defects
                if not isinstance(defect, NonASCIILocalPartDefect)] == []
    return read


def read_people(msg, header) -> list[tuple[str, str]]:
    """The names and addresses that a mail program finds in those bytes.

    Python's modern parser repairs what it reads, so a program that does not
    has to find the same addresses. They are given as that one finds them:
    the modern parser drops the quotes of an address such as "a..b"@x.com.
    """
    read = as_read(msg, header).addresses
    plain = [address for _, address in getaddresses([raw_value(msg, header)])
             if address]
    assert [(a.username, a.domain) for a in read] == list(map(parts, plain))
    return [(a.display_name, address)
            for a, address in zip(read, plain, strict=True)]


def parts(address: str) -> tuple[str, str]:
    """The local part, out of its quotes, and the domain."""
    local, _, domain = address.rpartition("@")
    if local.startswith('"'):
        local = re.sub(r"\\(.)", r"\1", local[1:-1])
    return local, domain


def people(header) -> list[tuple[str, str]]:
    return [(a.display_name, a.addr_spec) for a in header.addresses]
