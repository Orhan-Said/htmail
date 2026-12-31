"""The typed lists that are refused, and what each refusal says."""
import pytest

from htmail.mail import recipients
from htmail.mail.message import MAX_ADDRESS_FIELD, MessageError
from tests.recipient_lists import COMMAS, refusal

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


def test_the_length_limit_comes_first():
    message = refusal(cc="(" * (MAX_ADDRESS_FIELD + 1))
    assert message == "cc is 4,001 characters, over the 4,000 limit"
