"""Who a typed To, Cc, Bcc or Reply-To reaches, and who a reader sees.

Every expected value is written out. A list is either refused with a
sentence that says what to change, or it reaches exactly the people typed,
and the SMTP recipients, the header on the wire and message details agree.
"""
import random
import re
import smtplib
import time
from email import errors
from email.headerregistry import AddressHeader
from email.message import EmailMessage
from email.parser import Parser
from email.policy import default
from email.utils import getaddresses

import pytest

from htmail.mail import recipients
from htmail.mail.message import (
    MAX_ADDRESS_FIELD,
    MessageError,
    build_message,
    envelope,
    message_details,
    needs_smtputf8,
    wire_bytes,
)
from htmail.mail.sender import SMTPTransport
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


ACCEPTED = [
    # One address, in each form.
    ("a@x.com", [("", "a@x.com")]),
    ("<a@x.com>", [("", "a@x.com")]),
    ('"a@x.com"', [("", "a@x.com")]),
    ("Ann <a@x.com>", [("Ann", "a@x.com")]),
    ("Ann<a@x.com>", [("Ann", "a@x.com")]),
    ("a@x.com (Ann)", [("Ann", "a@x.com")]),
    ("a@x.com(Ann (at home; now))", [("Ann (at home; now)", "a@x.com")]),
    ("a@x.com ()", [("", "a@x.com")]),
    ('"" <a@x.com>', [("", "a@x.com")]),
    # Lists.
    ("a@x.com, b@x.com", [("", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com ,b@x.com", [("", "a@x.com"), ("", "b@x.com")]),
    ("A <a@x.com>, b@x.com,", [("A", "a@x.com"), ("", "b@x.com")]),
    (",, a@x.com,, b@x.com ,", [("", "a@x.com"), ("", "b@x.com")]),
    ('"ann@x.com", "bob@x.com"', [("", "ann@x.com"), ("", "bob@x.com")]),
    ('"a@x.com", b@x.com', [("", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com, a@x.com", [("", "a@x.com"), ("", "a@x.com")]),
    ("Ann@X.com, ann@x.com", [("", "Ann@X.com"), ("", "ann@x.com")]),
    # A ; after the last address separates nothing and loses no one.
    ("a@x.com;", [("", "a@x.com")]),
    ("a@x.com, b@x.com;", [("", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com;\u00a0,", [("", "a@x.com")]),
    ("a@x.com ;, ;", [("", "a@x.com")]),
    # Any space around an entry, a no-break space included.
    ("a@x.com\u00a0, b@x.com", [("", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com,\u00a0b@x.com\u3000", [("", "a@x.com"), ("", "b@x.com")]),
    ("\ta@x.com\t,\tb@x.com", [("", "a@x.com"), ("", "b@x.com")]),
    ("Ann < a@x.com >", [("Ann", "a@x.com")]),
    ('" a@x.com "', [("", "a@x.com")]),
    # A line break around the whole list: a script passes it with its line.
    ("a@x.com\n", [("", "a@x.com")]),
    ("\r\n a@x.com, b@x.com;\r\n\n", [("", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com\x85", [("", "a@x.com")]),
    # Names.
    ('"Doe, J" <j@x.com>, k@x.com', [("Doe, J", "j@x.com"), ("", "k@x.com")]),
    ('"Doe, J"<j@x.com>,"Roe, K"<k@x.com>',
     [("Doe, J", "j@x.com"), ("Roe, K", "k@x.com")]),
    ('"j@work; me" <j@x.com>', [("j@work; me", "j@x.com")]),
    ('"Ann \\"Bob\\" \\\\ Smith" <a@x.com>', [('Ann "Bob" \\ Smith',
                                               "a@x.com")]),
    ("Ann [EXT] <a@x.com>", [("Ann [EXT]", "a@x.com")]),
    ("Ann (Acme, London) <a@x.com>", [("Ann (Acme, London)", "a@x.com")]),
    ('Ann "Bob" Smith <a@x.com>', [('Ann "Bob" Smith', "a@x.com")]),
    ("DOMAIN\\ann <a@x.com>", [("DOMAIN\\ann", "a@x.com")]),
    ("O'Brien <o'brien@x.com>", [("O'Brien", "o'brien@x.com")]),
    ("Mr. J. Doe <j@x.com>", [("Mr. J. Doe", "j@x.com")]),
    ("Ann \u00a0 \t Smith <a@x.com>", [("Ann Smith", "a@x.com")]),
    ('" Ann\u2003 Smith " <a@x.com>', [("Ann Smith", "a@x.com")]),
    ("Zo\u00eb <zo\u00eb@stra\u00dfe.de>, B@X.com",
     [("Zo\u00eb", "zo\u00eb@stra\u00dfe.de"), ("", "B@X.com")]),
    ('"D\u00f6e, J" <j@x.com>', [("D\u00f6e, J", "j@x.com")]),
    ("\U0001f600 Fun <a@x.com>", [("\U0001f600 Fun", "a@x.com")]),
    # The address as its own name, the way mail programs copy a contact.
    ("ann@x.com <ann@x.com>, bob@x.com",
     [("ann@x.com", "ann@x.com"), ("", "bob@x.com")]),
    ("ann@X.com <ann@x.com>", [("ann@X.com", "ann@x.com")]),
    ("Ann@X.com <ann@x.com>", [("Ann@X.com", "ann@x.com")]),
    ("'ann@x.com' <ann@x.com>", [("'ann@x.com'", "ann@x.com")]),
    ('"ann@x.com" <ann@x.com>', [("ann@x.com", "ann@x.com")]),
    ("ann@x.com (ann@x.com)", [("ann@x.com", "ann@x.com")]),
    ('ann@x.com ("Ann@x.com")', [('"Ann@x.com"', "ann@x.com")]),
    # Local parts.
    ('"foo@bar"@x.com', [("", '"foo@bar"@x.com')]),
    ('Foo <"foo> bar"@x.com>', [("Foo", '"foo> bar"@x.com')]),
    ('"a\\"b\\\\c"@x.com', [("", '"a\\"b\\\\c"@x.com')]),
    ('"abc"@x.com', [("", "abc@x.com")]),
    # The space keeps these quotes on, so the stray dots are safe in them.
    ('"a..b c"@x.com', [("", '"a..b c"@x.com')]),
    ("a..b@x.com, .c@x.com, d.@x.com",
     [("", "a..b@x.com"), ("", ".c@x.com"), ("", "d.@x.com")]),
    ("a!#$%&'*+-/?=^_`{|}~b@x.com", [("", "a!#$%&'*+-/?=^_`{|}~b@x.com")]),
    # Domains.
    ("me@localhost", [("", "me@localhost")]),
    ("a@my_host-1.x.com", [("", "a@my_host-1.x.com")]),
    ("\u00e9@x.com, Zo\u00eb <z@b\u00fccher.de>",
     [("", "\u00e9@x.com"), ("Zo\u00eb", "z@b\u00fccher.de")]),
    # A combining accent and a vowel sign: letters to their readers.
    ("e\u0301@x.com, a@\u0939\u093f\u0902.com",
     [("", "e\u0301@x.com"), ("", "a@\u0939\u093f\u0902.com")]),
    ("a\u0663@x.com", [("", "a\u0663@x.com")]),     # an Arabic digit
    # An invisible mark in a name, and its visible neighbours in an address.
    ("Ann\ufe0f <a@x.com>", [("Ann\ufe0f", "a@x.com")]),
    ("\u034e\u0350\u115e\u1161\u17b3\u17b6@x.com",
     [("", "\u034e\u0350\u115e\u1161\u17b3\u17b6@x.com")]),
    # Groups.
    ("Team: a@x.com, B <b@x.com>;", [("", "a@x.com"), ("B", "b@x.com")]),
    ("Team: a@x.com;, b@x.com", [("", "a@x.com"), ("", "b@x.com")]),
    ("Team: a@x.com,,;, Other:b@x.com;;",
     [("", "a@x.com"), ("", "b@x.com")]),
    ("Undisclosed:;, a@x.com", [("", "a@x.com")]),
    ("\u00c9quipe: a@x.com;", [("", "a@x.com")]),
]


@pytest.mark.parametrize("field", ["to", "cc", "bcc"])
@pytest.mark.parametrize("typed, expected", ACCEPTED)
def test_an_accepted_list_reaches_exactly_the_people_typed(
        field, typed, expected):
    msg = build(**{field: typed})
    addresses = [address for _, address in expected]
    everyone = addresses if field == "to" else ["first@y.example", *addresses]
    assert envelope(msg) == ("me@sender.example", everyone)
    assert message_details(msg)["recipients"] == everyone
    assert people(msg[HEADERS[field]]) == expected
    if field == "bcc":
        assert as_read(msg, "Bcc") is None
        assert not any(a.encode() in wire_bytes(msg) for a in addresses)
    else:
        assert people(as_read(msg, HEADERS[field])) == expected


@pytest.mark.parametrize("typed, expected", ACCEPTED)
def test_an_accepted_reply_to_names_the_same_people(typed, expected):
    msg = build(reply_to=typed)
    assert people(as_read(msg, "Reply-To")) == expected
    assert envelope(msg)[1] == ["first@y.example"]


# Written as groups, these two put their ; on a new line, encoded, FIVE from
# Python 3.15 on. Other mail programs then lost or invented someone.
TWO = [("Carol Jones", "carol@example.com"),
       ("Zo\u00eb Martin", "zo@example.com")]
FIVE = [("Carol", "carol@example.com"), ("Dave", "dave@example.com"),
        ("Erin", "erin@example.com"), ("Frank", "frank@example.com"),
        ("Grace", "grace@example.com")]


def a_team(members) -> str:
    return f"Team: {', '.join(f'{n} <{a}>' for n, a in members)};"


@pytest.mark.parametrize("field", ["to", "cc", "reply_to"])
@pytest.mark.parametrize("typed, expected", [
    ("Team: a@x.com, b@x.com;, c@x.com",
     [("", "a@x.com"), ("", "b@x.com"), ("", "c@x.com")]),
    ("Nobody:;, a@x.com, \u00c9quipe: B <b@x.com>;",
     [("", "a@x.com"), ("B", "b@x.com")]),
    (a_team(TWO), TWO), (a_team(FIVE), FIVE)])
def test_the_members_of_a_group_are_written_as_a_plain_list(
        field, typed, expected):
    msg = build(**{field: typed})
    assert people(as_read(msg, HEADERS[field])) == expected
    sent = raw_value(msg, HEADERS[field])
    assert [mark for mark in (":", ";", "=3B", "=3A", "Team", "Nobody",
                              "quipe") if mark in sent] == []


@pytest.mark.parametrize("typed, names", [
    ("undisclosed-recipients:;", ["undisclosed-recipients"]),
    ('"Sales, EU":;, Dev  Team:,;', ["Sales, EU", "Dev Team"])])
def test_groups_without_any_address_keep_their_names(typed, names):
    msg = build(to=typed, bcc="hidden@x.com")
    assert [g.display_name for g in as_read(msg, "To").groups] == names


def test_an_empty_group_in_to_with_the_real_people_in_bcc():
    msg = build(to="undisclosed-recipients:;", bcc="a@x.com, b@x.com")
    assert envelope(msg)[1] == ["a@x.com", "b@x.com"]
    assert str(as_read(msg, "To")) == "undisclosed-recipients:;"
    assert b"a@x.com" not in wire_bytes(msg)


# Many of these lists once lost someone, added someone, changed an address or
# put the user's text into the SMTP command, on some version of Python. The
# others are not clear enough to be sure whom they name.
REFUSED = [
    # Several addresses, or an address and more, in one pair of quotes.
    '"ann@x.com bob.org"', '"john smith"', '"a@x.com (b@y.com)"',
    '"<a@x.com> NOTIFY=NEVER"', '"a@x.com, b@x.com"', '"a@x.com; b@x.com"',
    'Ann <"a@x.com, b@x.com">', 'Ann <"a@x.com; b@x.com">',
    'Ann <"<a@x.com> NOTIFY=NEVER">', '"Ann <a@x.com>"',
    # Quotes that the address needs and Python would drop.
    '"a..b"@x.com', '""@x.com', '".a"@x.com', '"a."@x.com',
    'Ann <"a..b"@x.com>',
    # Python's getaddresses finds no one in these.
    '"[a]"@x.com', '"a[b"@x.com', 'b@x.com, Ann <"["@x.com>',
    # Quotes around what no address may hold, dropped or not.
    '"a\u200bb"@x.com', '"a\u00a0b"@x.com', '"a\tb"@x.com',
    # A line break, another control character, half of a surrogate pair.
    "a@x.com,\nb@x.com", "a@x.com\n,", ",\r\na@x.com", "Ann\n<a@x.com>",
    '"Ann\nBob" <a@x.com>', "a@x.com\x00", "Ann\x1b <a@x.com>",
    "a@x.com,\x85b@x.com", "a\ud800@x.com", "Ann \udc00 <a@x.com>",
    # Names in their encoded form, also spelled so that unescaping makes one.
    "=?utf-8?Q?Doe=2C_John?= <j@x.com>",
    "=?utf-8?Q?boss=40x.com?= <j@x.com>",
    '"=?utf-8?Q?boss=40x.com?=" <j@x.com>',
    '"=\\?utf-8\\?Q\\?boss=40x.com\\?=" <j@x.com>',
    "a@x.com (=?utf-8?Q?boss?=)", "=?utf-8?Q?Team?=: a@x.com;",
    # An entry without an address.
    "Doe, John <j@x.com>", "'Doe, John' <j@x.com>", "bob", "a@x.com, bob",
    "Ann <>", "<>", "Ann <bob>", "a@x.com, (bye)", "(a@x.com)", '""',
    # A semicolon between addresses.
    "a@x.com; b@x.com", "Ann <a@x.com>; Bob <b@x.com>", "a@x.com; bob",
    'a@x.com; "bob@x.com"', "; a@x.com", "a@x.com;, b@x.com",
    "a@x.com;: b@x.com;", "Team: a@x.com; b@x.com",
    "Team: a@x.com; Other: b@x.com;", "Team: a@x.com;: b@x.com;",
    # Two addresses without a comma.
    "a@x.com b@x.com", "<a@x.com><b@x.com>", "<a@x.com> <b@x.com>",
    "a@x.com/b@x.com", 'a@x.com "b@x.com"', '<a@x.com> "b@x.com"',
    '"a@x.com" "b@x.com"', '"a@x.com""b@x.com"', "a@x.com\u00a0b@x.com",
    '"ann@x.com", bob@x.com "c d"@z.com', "a@x.com\uff0cb@x.com",
    # An @ in a name that is not in quotes.
    "j@work <j@x.com>", "ann@x.com bob@y.com <ann@x.com>",
    "ann@x.com and bob@y.com <ann@x.com>", '"ann@x.com" Bob <b@x.com>',
    'Bob "ann@x.com" <b@x.com>', "Bob (ann@x.com) <b@x.com>",
    "a@x.com (b@y.com)", 'a@x.com ("b@y.com")', "a@x.com (Bob, b@y.com)",
    "''ann@x.com'' <ann@x.com>",
    # Two domains, though casefold() takes them for one.
    "ann@stra\u00dfe.de <ann@strasse.de>", "\u212aim@x.com <kim@x.com>",
    "\u00c9@x.com <\u00e9@x.com>",
    # A name or other text next to an address without angle brackets.
    "Bob Smith bob@x.com", "a@x.com bob", '"Bob"bob@x.com',
    '"Doe, J".j@x.com', "(Jo)j@x.com", "<a@x.com> Ann",
    "Ann <a@x.com> (work)", "a@x.com (x) (y)", '"a@x.com" (Ann)',
    "a@x.com (Ann) Lee",
    '"a@x.com" Ann',
    # Never closed, or closing nothing.
    'a@x.com "; b@x.com', "a@x.com (; b@x.com", "Ann <a@x.com",
    'a@x.com, "b@x.com', '"Ann\\" <a@x.com>', "a@x.com, (b@x.com",
    'a@x.com \\" ; b@x.com "', "a@x.com \\( b@x.com)", "a@x.com)",
    "a@x.com>", "<<a@x.com>>", "Ann :) <a@x.com>", 'Ann <"a>@x.com>',
    # Colons.
    "mailto:a@x.com", '"a@x.com": b@x.com', "Team: a@x.com, b@x.com",
    "Team: Sub: a@x.com;;", "mailto:a@x.com, mailto:b@x.com;",
    ": a@x.com;", '"": a@x.com;', "a@x.com: b@x.com;",
    '"a@x.com": b@x.com;', '"Sales @ Acme": b@x.com;', ":),?=a@[\t",
    # Not an address.
    "a @x.com", "a@ x.com", "a @ x.com", "a@", "@x.com", "@", "a@@x.com",
    "a@b@x.com", "a@x..com", "a@.x.com", "a@x.com.", "a@[1.2.3.4]",
    "Ann <a@[IPv6:::1]>", "a@x.com\u200b", "\ufeffa@x.com", "a\\b@x.com",
    "a[b]@x.com", "a@x!.com", "a@x\u3002com", "\U0001f600@x.com",
]


@pytest.mark.parametrize("field", ["to", "cc", "bcc", "reply_to"])
@pytest.mark.parametrize("typed", REFUSED)
def test_a_list_that_is_not_clear_is_refused(field, typed):
    # The guard on Python's parser is not what refuses any of these.
    assert recipients.READ_BACK_FAILED not in refusal(**{field: typed})


@pytest.mark.parametrize("typed", ["", "  ", "\u00a0", ",", ";", " ,; ,;", "\r\n"])
def test_a_field_without_an_entry(typed):
    msg = build(cc=typed, bcc=typed, reply_to=typed)
    assert (msg["Cc"], msg["Bcc"]) == (None, None)
    assert msg["Reply-To"] == "me@sender.example"
    assert envelope(msg)[1] == ["first@y.example"]
    assert refusal(to=typed, cc="a@x.com") == "a recipient is required"


def test_a_message_that_reaches_no_one_is_refused():
    empty = "undisclosed-recipients:;"
    assert refusal(to=empty) == "a recipient is required"
    assert refusal(to=empty, cc=empty, bcc=empty) == "a recipient is required"


NAMED = ", as in \"Doe, John\" <john@example.com>"


@pytest.mark.parametrize("typed, said", [
    ("a@x.com; b@x.com", ["before 'b@x.com'", COMMAS]),
    ("Team: a@x.com; b@x.com", ["before 'b@x.com'", COMMAS]),
    ("a@x.com b@x.com", ["'a@x.com b@x.com'", COMMAS]),
    ("<a@x.com><b@x.com>", ["'<a@x.com><b@x.com>'", COMMAS]),
    ("j@work <j@x.com>", ["'j@work <j@x.com>'", COMMAS, '"name" <address>']),
    ("a@x.com (b@y.com)", ["'a@x.com (b@y.com)'", COMMAS]),
    ("Doe, John <j@x.com>", ["'Doe' has no email address", NAMED]),
    ('"john smith"', ["has no email address", NAMED]),
    ("Bob Smith bob@x.com", ["'Bob Smith bob@x.com'", "angle brackets",
                             "Bob Smith <bob@example.com>"]),
    ('"a@x.com, b@x.com"', ["one pair of quotes", COMMAS]),
    ('"Ann <a@x.com>"', ["quotes", '"Ann" <ann@example.com>']),
    ('a@x.com, "b@x.com', ["the \"", "never closed"]),
    ("a@x.com (b", ["the (", "'(b'", "never closed"]),
    ("Ann <a@x.com", ["the <", "'<a@x.com'", "never closed"]),
    ("a@x.com)", ["the )", "'a@x.com)'", "closes nothing"]),
    ("=?utf-8?Q?Doe?= <j@x.com>", ["'=?utf-8?Q?Doe?= <j@x.com>'",
                                  "encoded form", "plain text"]),
    ("mailto:a@x.com", ["the colon after 'mailto'", "remove 'mailto:'",
                        'as in "Team: ann@example.com;"; if']),
    ("A: b: a@x.com;", ["the colon after 'A'", "remove 'A:'"]),
    (": a@x.com;", ["the colon in ': a@x.com;'", "needs the name of a group",
                      'as in "Team: ann@example.com;"']),
    ('"a@x.com": b@x.com', ["a group's name", COMMAS]),
    ("a@[1.2.3.4]", ["'a@[1.2.3.4]'", "domain literal", "a domain name"]),
    ("a@x.com,\nb@x.com", ["line break", r"'a@x.com,\nb@x.com'", "remove"]),
    ("a\ufe0f@x.com", ["U+FE0F", "'a\ufe0f@x.com'", "remove"]),
    ("Ann\ufe0f <a@x\U000e0100.com>", ["U+E0100", "remove"]),
    ('"a@x.com\u3164"', ["U+3164", "remove"]),
    ('"a[b"@x.com', ["a [ in", "'\"a[b\"@x.com'", "without it"]),
    ("a\ud800@x.com", ["cannot be sent", r"\ud800", "remove"]),
    ("a@x.com\u200b", [r"'a@x.com\u200b'", "is not one email address"]),
    ('"a..b"@x.com', ["without the quotes"]),
    ("Ann <a@x.com> (work)", ["'(work)'", "in front of it"]),
    ("Ann <>", ["'Ann <>'", "between < and >"])])
def test_a_refusal_names_the_entry_and_says_what_to_change(typed, said):
    for field, label in (("to", "the recipient list"), ("cc", "cc"),
                         ("bcc", "bcc"), ("reply_to", "reply-to")):
        message = refusal(**{field: typed})
        assert message.startswith(f"{label}: ")
        assert [part for part in said if part not in message] == []


@pytest.mark.parametrize("typed", [
    "Doe, John <j@x.com>", "Bob Smith bob@x.com", "mailto:a@x.com",
    "a@x.com bob", "a@[1.2.3.4]", "a @x.com", '"john smith"'])
def test_no_advice_about_commas_where_it_would_add_someone(typed):
    assert COMMAS not in refusal(to=typed)


def test_no_address_holds_a_character_that_nobody_can_see():
    # They count as letters or marks. All of Unicode that does and has the
    # property Default_Ignorable_Code_Point.
    unseen = [0x34f, 0x115f, 0x1160, 0x17b4, 0x17b5, 0x180b, 0x180c, 0x180d,
              0x180f, 0x3164, *range(0xfe00, 0xfe10), 0xffa0,
              *range(0xe0100, 0xe01f0)]
    for number in unseen:
        for typed in (f"a{chr(number)}@x.com", f"a@{chr(number)}x.com"):
            with pytest.raises(MessageError, match=f"U\\+{number:04X} "):
                recipients.parse_recipients(typed, "to", "To")


def test_a_refusal_cuts_a_long_entry():
    message = refusal(to="Bob " * 900)
    assert "'" + "Bob " * 14 + "B...'" in message
    assert len(message) < 300


# --- the commands sent ---

class FakeSocket:
    """A mail server's end of the connection. smtplib writes its own lines."""

    def __init__(self):
        self.lines, self.replies, self.in_body = [], [b"220 hi\r\n"], False

    def sendall(self, data: bytes):
        if self.in_body:
            self.in_body = False
            self.replies.append(b"250 queued\r\n")
            return
        # A command is the same in any case, and Python's versions differ.
        command, colon, argument = data.decode("utf-8").partition(":")
        self.lines.append(command.upper() + colon
                          + argument.removesuffix("\r\n"))
        verb = command.split()[0].upper()
        self.in_body = verb == "DATA"
        self.replies += {
            "EHLO": [b"250-hi\r\n", b"250-SMTPUTF8\r\n", b"250-8BITMIME\r\n",
                     b"250 AUTH PLAIN\r\n"],
            "AUTH": [b"235 ok\r\n"], "DATA": [b"354 go\r\n"],
            "QUIT": [b"221 bye\r\n"]}.get(verb, [b"250 ok\r\n"])

    def makefile(self, _mode):
        return self

    def readline(self, _limit=-1) -> bytes:
        return self.replies.pop(0)

    def close(self):
        pass


@pytest.fixture
def commands(monkeypatch):
    """Sends a message through the real smtplib, and returns its lines."""
    server = FakeSocket()
    monkeypatch.setattr(smtplib.SMTP, "_get_socket", lambda *_: server)
    monkeypatch.setattr(smtplib.socket, "getfqdn", lambda: "me.example")

    def send(**options):
        account = {"host": "mail.example", "port": 25, "user": "me",
                   "security": "none"}
        assert SMTPTransport().send(account, "pw", build(**options)) == {}
        return [line for line in server.lines
                if line.startswith(("MAIL", "RCPT"))]
    return send


def test_the_commands_name_each_recipient_and_nothing_else(commands):
    assert commands(
        to='"Doe, J" <j@x.com>, "k@x.com"', cc='"a> NOTIFY=NEVER"@x.com',
        bcc="Team: b@x.com, c@x.com;") == [
            "MAIL FROM:<me@sender.example>", "RCPT TO:<j@x.com>",
            "RCPT TO:<k@x.com>", 'RCPT TO:<"a> NOTIFY=NEVER"@x.com>',
            "RCPT TO:<b@x.com>", "RCPT TO:<c@x.com>"]


@pytest.mark.parametrize("reply_to", ["zo\u00eb@x.com", "z@b\u00fccher.de"])
def test_a_non_ascii_reply_to_asks_the_server_for_smtputf8(
        commands, reply_to):
    msg = build(reply_to=f"Zo\u00eb <{reply_to}>")
    assert needs_smtputf8(msg) is True
    assert (f"\r\nReply-To: Zo\u00eb <{reply_to}>\r\n".encode()
            in wire_bytes(msg))
    assert commands(reply_to=reply_to) == [
        "MAIL FROM:<me@sender.example> SMTPUTF8 BODY=8BITMIME",
        "RCPT TO:<first@y.example>"]


def test_a_non_ascii_name_alone_does_not_ask_for_smtputf8(commands):
    assert commands(to="Zo\u00eb <z@x.com>", reply_to="Zo\u00eb <z@x.com>") == [
        "MAIL FROM:<me@sender.example>", "RCPT TO:<z@x.com>"]


# --- the read back ---

def test_the_read_back_refuses_when_getaddresses_disagrees(monkeypatch):
    monkeypatch.setattr(recipients, "getaddresses",
                        lambda _: [("", "a@x.com"), ("", "c@x.com")])
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_the_read_back_refuses_when_the_header_parser_disagrees(monkeypatch):
    whole = AddressHeader.addresses.fget
    monkeypatch.setattr(AddressHeader, "addresses",
                        property(lambda header: whole(header)[:1]))
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_the_read_back_refuses_an_address_smtplib_would_change(monkeypatch):
    monkeypatch.setattr(smtplib, "quoteaddr", lambda _: "<other@x.com>")
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com")


@pytest.mark.parametrize("broken", range(4))
def test_each_of_the_four_readings_counts(monkeypatch, broken):
    """In both modes getaddresses reads the header as Python's modern parser
    gives it back, and as it is sent."""
    readings = []

    def loses_b_once(values):
        readings.append(values)
        found = getaddresses(values)
        return found[:1] if len(readings) == broken + 1 else found
    monkeypatch.setattr(recipients, "getaddresses", loses_b_once)
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_a_quoted_name_longer_than_a_line_is_read_back():
    # Folded inside its quotes, where getaddresses would stop reading.
    name = "Doe, " + "John " * 30 + "Jr."
    msg = build(to=f'"{name}" <j@x.com>, b@x.com')
    assert people(as_read(msg, "To")) == [(name, "j@x.com"), ("", "b@x.com")]
    assert b'"Doe, John' in wire_bytes(msg)


def test_the_read_back_reads_the_header_as_it_is_sent(monkeypatch):
    """Python's modern parser repairs this Cc and finds both people. Any
    other program finds no one, or b@x.com=?utf-8?q?=3B?=."""
    whole = EmailMessage.as_bytes

    def as_bytes(self, *args, **kwargs):
        raw = whole(self, *args, **kwargs)
        return raw.replace(b"Cc: A <a@x.com>, B <b@x.com>\r\n",
                           b"Cc: Team: A <a@x.com>, B <b@x.com>\r\n"
                           b" =?utf-8?q?=3B?=\r\n")
    monkeypatch.setattr(EmailMessage, "as_bytes", as_bytes)
    assert recipients.READ_BACK_FAILED in refusal(
        cc="A <a@x.com>, B <b@x.com>")


@pytest.mark.parametrize("fault", [
    ValueError("no"), errors.HeaderParseError("no"), AttributeError("no"),
    IndexError("no")])
def test_a_fault_in_pythons_parser_is_a_refusal(monkeypatch, fault):
    def fails(_):
        raise fault
    monkeypatch.setattr(recipients, "getaddresses", fails)
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com")


@pytest.fixture
def losing_b(monkeypatch):
    """Breaks the writing of a header in one of the two modes: b is lost."""
    whole = EmailMessage.as_bytes

    def break_mode(utf8: bool):
        def as_bytes(self, *args, policy=None, **kwargs):
            raw = whole(self, *args, policy=policy, **kwargs)
            lost = policy is not None and policy.utf8 is utf8
            return raw.replace(b", b@x.com", b"") if lost else raw
        monkeypatch.setattr(EmailMessage, "as_bytes", as_bytes)
    return break_mode


@pytest.mark.parametrize("utf8", [False, True])
@pytest.mark.parametrize("field", ["to", "cc", "bcc", "reply_to"])
def test_a_list_is_read_back_in_both_modes(losing_b, field, utf8):
    losing_b(utf8)
    # Another field can turn utf8 on for the whole message, so a list with
    # ASCII addresses may be written either way, whatever its names hold.
    for typed in ("a@x.com, b@x.com", "Zo\u00eb <a@x.com>, b@x.com"):
        assert recipients.READ_BACK_FAILED in refusal(**{field: typed})


def test_a_non_ascii_address_is_read_back_as_it_is_sent(losing_b):
    losing_b(False)
    msg = build(to="zo\u00eb@x.com, b@x.com")
    assert envelope(msg)[1] == ["zo\u00eb@x.com", "b@x.com"]
    losing_b(True)
    assert recipients.READ_BACK_FAILED in refusal(to="zo\u00eb@x.com, b@x.com")


# --- random lists ---

# A list is put together from pieces, each a text and the addresses in it.
# What the list must reach is worked out from the pieces alone, so nothing
# here repeats how htmail reads the text.
# Lists, not sets: a set of strings has another order in every run of Python,
# and the seed would no longer give the same lists.
SEPARATORS = [",", ";", ":"]
SPACES = [" ", "\t", "\u00a0"]
WORDS = ["Bob", "Zo\u00eb", "J.", "x.com", "\\w", "'", "/", "|", "=", "-", "."]
ODD = ["(", ")", "<", ">", "[", "]", '"', "\u200b", "\uff0c", *SPACES,
       *SEPARATORS, *WORDS]
# Next to one of these a piece ends. Any other two pieces get a space
# between them, or u1@x.com and Bob would be typed as the address u1@x.comBob.
ENDS_A_PIECE = {*'()<>[],;:"', "\u200b", "\uff0c", *SPACES}


class Pieces:
    def __init__(self, rng):
        self.rng, self.made = rng, 0

    def address(self):
        self.made += 1
        text = self.rng.choice([
            "u{}@x.com", "u{}@x.com", "\u00e9{}@b\u00fccher.de", '"u {}"@x.com',
            "u..{}@localhost"]).format(self.made)
        return text, [text]

    def copied(self):
        text, addresses = self.address()
        return f"{text} <{text}>", addresses

    def word(self):
        return self.rng.choice(WORDS), []

    def wrapped(self, opening, closing):
        inner = [self.rng.choice([self.address, self.word])()
                 for _ in range(self.rng.choice([1, 1, 1, 2, 3]))]
        return (opening + " ".join(text for text, _ in inner) + closing,
                [a for _, addresses in inner for a in addresses])

    def quoted(self):
        text = self.rng.choice(["Doe, J", "j@work; me", 'a \\"b\\" \\\\',
                                "<Ann>, (", "u{}@x.com", "Bob u{}@x.com"])
        if "{}" not in text:
            return f'"{text}"', []
        self.made += 1
        text = text.format(self.made)
        return f'"{text}"', [text.split()[-1]]

    def mailbox(self):
        angle = [(f"<{text}>", a) for text, a in [self.address()]]
        return self.rng.choice([
            lambda: [self.address()], lambda: angle,
            lambda: [self.word(), self.word(), *angle],
            lambda: [self.quoted(), *angle], lambda: [self.copied()],
            lambda: [self.address(), ("(Bob, x)", [])],
            lambda: [self.quoted()], lambda: [self.wrapped("<", ">")],
            lambda: [self.address(), self.wrapped("(", ")")]])()

    def entry(self):
        if self.rng.random() < 0.8:
            return self.mailbox()
        members = [p for _ in range(self.rng.randint(0, 2))
                   for p in [*self.mailbox(), (",", [])]]
        return [self.word(), (":", []), *members, (";", [])]

    def list(self):
        pieces = [p for _ in range(self.rng.randint(1, 4))
                  for p in [*self.entry(), (",", [])]]
        for _ in range(self.rng.choice([0, 0, 1, 1, 2, 3])):
            at = self.rng.randrange(len(pieces))
            if self.rng.random() < 0.3:
                pieces.append(pieces.pop(at))
            else:
                pieces.insert(at, (self.rng.choice(ODD), []))
        return pieces


def typed_as(pieces) -> str:
    text = ""
    for piece, _ in pieces:
        apart = text and not {text[-1], piece[0]} & ENDS_A_PIECE
        text += " " + piece if apart else piece
    return text


def must_reach(pieces) -> list[str]:
    """The addresses outside a name."""
    solid = [p for p in pieces if p[0] not in SPACES]
    reached = []
    for before, (text, addresses), after in zip(
            [(",", []), *solid], solid, [*solid[1:], (",", [])], strict=False):
        # A quoted string is a name only between a separator and a <.
        if not (text.endswith('"') and before[0] in SEPARATORS
                and after[0].startswith("<")):
            reached += addresses
    return reached


def test_random_lists_reach_everyone_typed_or_are_refused():
    pieces = Pieces(random.Random(20261231))
    accepted = 0
    for _ in range(6000):
        made = pieces.list()
        # Two loose quotes make a name of whatever is between them.
        if sum(text == '"' for text, _ in made) > 1:
            continue
        typed = typed_as(made)
        try:
            entries = recipients.parse_recipients(typed, "to", "To")
        except MessageError as exc:
            # The rules refuse, not the guard: what is left for it are
            # groups without an address, where a long header folds.
            assert recipients.READ_BACK_FAILED not in str(exc), typed
            continue
        reached = [address.addr_spec for entry in entries
                   for address in getattr(entry, "addresses", (entry,))]
        assert reached == must_reach(made), typed
        accepted += len(reached) > 1
    assert accepted > 600


def test_a_group_that_python_folds_wrongly_is_never_sent():
    """Python writes an empty group whose name is not ASCII as one encoded
    word, with its colon and semicolon, if it lands on a fold. A reader
    then finds one more address."""
    for length in range(1, 80):
        local = "a" * length
        msg = build(to=f"J. Bob <{local}@x.com>, Zo\u00eb:;")
        assert people(as_read(msg, "To")) == [("J. Bob", f"{local}@x.com")]
    sent = 0
    for length in range(1, 80):
        # Without an address in the field the groups are written.
        try:
            msg = build(cc=f"{'a' * length}:;, Zo\u00eb:;")
        except MessageError as exc:
            assert recipients.READ_BACK_FAILED in str(exc)
        else:
            assert people(as_read(msg, "Cc")) == []
            sent += 1
    assert sent > 40


# --- size ---

@pytest.mark.parametrize("repeated", [
    "(", '"', "<", ",", ":", ";", ")", "\\", "@", " ", "()", '""', "<>",
    '<"', "a:;,", "=", "(\"", "a@x.com,", "a@x.com;", '"a"<a@x.com>,',
    "a@x.com ", "a.", "\u00e9@x.com,", "\u00e9"])
def test_a_long_hostile_list_is_answered_quickly(repeated):
    typed = (repeated * MAX_ADDRESS_FIELD)[:MAX_ADDRESS_FIELD]
    start = time.perf_counter()
    try:
        build(cc=typed, bcc=typed, reply_to=typed)
    except MessageError:
        pass
    assert time.perf_counter() - start < 1


def test_the_length_limit_comes_first():
    message = refusal(cc="(" * (MAX_ADDRESS_FIELD + 1))
    assert message == "cc is 4,001 characters, over the 4,000 limit"
