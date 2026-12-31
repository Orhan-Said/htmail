"""Helpers shared by the test_recipients*.py modules.

Every expected value there is written out. A list is either refused with a
sentence that says what to change, or it reaches exactly the people typed,
and the SMTP recipients, the header on the wire and message details agree.
"""
import re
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


def raw_value(msg, header) -> str | None:
    """The header as it is sent, with nothing decoded, on one line."""
    value = Parser().parsestr(wire_bytes(msg).decode("utf-8"))[header]
    return value and re.sub(r"[\r\n]", "", value)


def as_read(msg, header):
    """The header as a mail program finds it in the bytes that are sent.

    Python's modern parser repairs what it reads, so a program that does
    not has to find the same addresses.
    """
    sent = wire_bytes(msg).decode("utf-8")
    read = Parser(policy=default).parsestr(sent)[header]
    if read is not None:
        plain = getaddresses([raw_value(msg, header)])
        assert ([address for _, address in plain if address]
                == [address.addr_spec for address in read.addresses])
    return read


def people(header) -> list[tuple[str, str]]:
    return [(a.display_name, a.addr_spec) for a in header.addresses]
