"""Who a typed To, Cc, Bcc or Reply-To reaches, and who a reader sees."""
import pytest

from htmail.mail.message import envelope, message_details, wire_bytes
from tests.recipient_lists import (
    HEADERS,
    as_read,
    build,
    people,
    raw_value,
    read_people,
    refusal,
)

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
    # In a comment a backslash belongs to the character after it, so \) does
    # not end one, and what follows is no recipient.
    ("ann@example.com (old \\), bob (backup \\()), jane@example.com",
     [("old ), bob (backup ()", "ann@example.com"),
      ("", "jane@example.com")]),
    ("Team: ann@example.com (old \\), bob (backup \\()), jane@example.com;",
     [("old ), bob (backup ()", "ann@example.com"),
      ("", "jane@example.com")]),
    ("a@x.com (Ann \\) Smith)", [("Ann ) Smith", "a@x.com")]),
    ("a@x.com (Ann \\(Bob\\)), b@x.com",
     [("Ann (Bob)", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com (Ann \\\\), b@x.com", [("Ann \\", "a@x.com"), ("", "b@x.com")]),
    ("a@x.com (\\A(\\\\\\)\\\\n))", [("A(\\)\\n)", "a@x.com")]),
    ("Team: a@x.com (old \\);, bob (backup \\()), b@x.com;",
     [("old );, bob (backup ()", "a@x.com"), ("", "b@x.com")]),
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
    # No =? in it: the backslash belongs to the other one, not to the ?.
    (r'"a=\\?b" <ann@x.com>, b@x.com (c=\\?d), "e=\\?f"@x.com',
     [(r"a=\?b", "ann@x.com"), (r"c=\?d", "b@x.com"),
      ("", r'"e=\\?f"@x.com')]),
    ("Who = ? <a@x.com>, b?=c@x.com", [("Who = ?", "a@x.com"),
                                      ("", "b?=c@x.com")]),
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
    # Names written from right to left, one with the mark U+200F that keeps a
    # full stop on their side, and the marks U+200E and U+061C.
    ("\u05d3\u05e0\u05d4 \u05db\u05d4\u05df <dana@x.com>, bob@x.com",
     [("\u05d3\u05e0\u05d4 \u05db\u05d4\u05df", "dana@x.com"),
      ("", "bob@x.com")]),
    ("dana@x.com (\u05d3\u05e0\u05d4 \u05db.\u200f)",
     [("\u05d3\u05e0\u05d4 \u05db.\u200f", "dana@x.com")]),
    ('"\u0645\u062d\u0645\u062f\u060c \u0639\u0644\u064a\u061c" <ali@x.com>',
     [("\u0645\u062d\u0645\u062f\u060c \u0639\u0644\u064a\u061c", "ali@x.com")]),
    ("\u0639\u0644\u064a (IBM\u200e) <ali@x.com>",
     [("\u0639\u0644\u064a (IBM\u200e)", "ali@x.com")]),
    # The address as its own name, the way mail programs copy a contact, says
    # nothing: it is left out.
    ("ann@x.com <ann@x.com>, bob@x.com", [("", "ann@x.com"), ("", "bob@x.com")]),
    ("ann@X.com <ann@x.com>", [("", "ann@x.com")]),
    ("Ann@X.com <Ann@x.com>", [("", "Ann@x.com")]),
    ('"ann@x.com" <ann@x.com>', [("", "ann@x.com")]),
    ("'ann@x.com' <ann@x.com>", [("", "ann@x.com")]),
    ("\"'ann@x.com'\" <ann@X.com>", [("", "ann@X.com")]),
    ('" ann@x.com " <ann@x.com>', [("", "ann@x.com")]),
    ("ann@x.com (ann@x.com)", [("", "ann@x.com")]),
    ('ann@x.com ("ann@X.com")', [("", "ann@x.com")]),
    ("ann@x.com ( 'ann@x.com' )", [("", "ann@x.com")]),
    ("Team: ann@x.com <ann@x.com>, a..b@x.com (a..b@x.com);",
     [("", "ann@x.com"), ("", '"a..b"@x.com')]),
    # As a name it would have one space, which is another address.
    ('"Mary  Jane"@x.com <"Mary  Jane"@x.com>', [("", '"Mary  Jane"@x.com')]),
    ('"Ann  Lee"@x.com <"Ann  Lee"@X.com>', [("", '"Ann  Lee"@X.com')]),
    ('"\\"Mary  Jane\\"@x.com" <"Mary  Jane"@x.com>',
     [("", '"Mary  Jane"@x.com')]),
    ('\'"Mary  Jane"@x.com\' <"Mary  Jane"@x.com>',
     [("", '"Mary  Jane"@x.com')]),
    ('"Mary  Jane"@x.com ("Mary  Jane"@x.com)', [("", '"Mary  Jane"@x.com')]),
    # Another address in quotes is a name like any other.
    ('"Ann@X.com" <ann@x.com>', [("Ann@X.com", "ann@x.com")]),
    ('"ann@x.com" <ann@y.com>', [("ann@x.com", "ann@y.com")]),
    ("\"'ann@x.com\" <ann@x.com>", [("'ann@x.com", "ann@x.com")]),
    ('"\\"Mary Jane\\"@x.com" <"Mary  Jane"@x.com>',
     [('"Mary Jane"@x.com', '"Mary  Jane"@x.com')]),
    # Local parts.
    ('"foo@bar"@x.com', [("", '"foo@bar"@x.com')]),
    ('Foo <"foo> bar"@x.com>', [("Foo", '"foo> bar"@x.com')]),
    ('"a\\"b\\\\c"@x.com', [("", '"a\\"b\\\\c"@x.com')]),
    (r'"a\"b"@x.com, "a\\b"@x.com, Ann <"DOMAIN\\bob"@x.com>',
     [("", r'"a\"b"@x.com'), ("", r'"a\\b"@x.com'),
      ("Ann", r'"DOMAIN\\bob"@x.com')]),
    # In a name a backslash may stand in front of anything.
    (r'"Ann \Lee\ " <a@x.com>, b@x.com (\B)', [("Ann Lee", "a@x.com"),
                                               ("B", "b@x.com")]),
    ('"abc"@x.com', [("", "abc@x.com")]),
    ('"a..b c"@x.com', [("", '"a..b c"@x.com')]),
    # Such mailboxes exist, and the standard wants quotes around them.
    ("a..b@x.com, .c@x.com, d.@x.com",
     [("", '"a..b"@x.com'), ("", '".c"@x.com'), ("", '"d."@x.com')]),
    ('"a..b"@x.com, ".c"@x.com, Dan <"d."@x.com>',
     [("", '"a..b"@x.com'), ("", '".c"@x.com'), ("Dan", '"d."@x.com')]),
    ('"a..b@x.com", .\u00e9@x.com',
     [("", '"a..b"@x.com'), ("", '".\u00e9"@x.com')]),
    ("a!#$%&'*+-/?=^_`{|}~b@x.com", [("", "a!#$%&'*+-/?=^_`{|}~b@x.com")]),
    # Domains.
    ("me@localhost", [("", "me@localhost")]),
    ("a@my_host-1.x.com", [("", "a@my_host-1.x.com")]),
    ("a@_a.x--y_.com", [("", "a@_a.x--y_.com")]),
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
    ("\u00c9quipe:;, a@x.com", [("", "a@x.com")]),
    ("Team:a@x.com;", [("", "a@x.com")]),
    # A link too, but more likely the name of a group.
    ("News: ann@x.com;", [("", "ann@x.com")]),
    # In quotes it is a name, even one that a link could start with.
    ('"mailto": a@x.com;, "Im" : b@x.com;', [("", "a@x.com"), ("", "b@x.com")]),
    ("Mail to: a@x.com;, HTTP team: b@x.com;",
     [("", "a@x.com"), ("", "b@x.com")]),
    ('"Contact mailto": a@x.com;, "Web":/b@x.com;',
     [("", "a@x.com"), ("", "/b@x.com")]),
    ('"Automailto": a@x.com;', [("", "a@x.com")]),
    # Only mailto counts at the end of a longer name, and only there.
    ("Team IM: ann@x.com;", [("", "ann@x.com")]),
    ("Mailto list: ann@x.com;", [("", "ann@x.com")]),
    # A colon in brackets or quotes is not the group's own.
    ("Team (see http://wiki/team): ann@example.com, bob@example.com;",
     [("", "ann@example.com"), ("", "bob@example.com")]),
    ('Team "a://b": a@x.com;', [("", "a@x.com")]),
    # A line separator and a paragraph separator around the whole list.
    ("\u2028a@x.com, b@x.com\u2029\u2028", [("", "a@x.com"), ("", "b@x.com")]),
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
        assert read_people(msg, HEADERS[field]) == expected


@pytest.mark.parametrize("typed, expected", ACCEPTED)
def test_an_accepted_reply_to_names_the_same_people(typed, expected):
    msg = build(reply_to=typed)
    assert read_people(msg, "Reply-To") == expected
    assert envelope(msg)[1] == ["first@y.example"]


# Python wrote these two as groups with the ; on a new line, encoded, FIVE
# from 3.15 on. Other mail programs then lost or invented someone.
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
    assert read_people(msg, HEADERS[field]) == expected
    sent = raw_value(msg, HEADERS[field])
    assert [mark for mark in (":", ";", "=3B", "=3A", "Team", "Nobody",
                              "quipe") if mark in sent] == []


@pytest.mark.parametrize("typed, names", [
    ("undisclosed-recipients:;", ["undisclosed-recipients"]),
    ('"Sales, EU":;, "Dev  Team":,;', ["Sales, EU", "Dev Team"]),
    ('"a \\"b\\" \\\\c":;, J. Bob:;, "x: y;":;',
     ['a "b" \\c', "J. Bob", "x: y;"]),
    ('"mailto":;', ["mailto"]),
    ("a:;," * 900, ["a"] * 900),
    ("Team " * 199 + ":;", [("Team " * 199).strip()])])
def test_groups_without_any_address_keep_their_names(typed, names):
    msg = build(to=typed, bcc="hidden@x.com")
    assert [g.display_name for g in as_read(msg, "To").groups] == names
    assert as_read(msg, "To").addresses == ()


def test_groups_without_any_address_of_every_length_are_sent():
    """Python wrote the ; of such a group as an encoded word where a line
    folds, and other programs then found an address."""
    for length in range(1, 80):
        name = "a" * length
        msg = build(cc=f"{name}:;, {name} b:;")
        assert [g.display_name for g in as_read(msg, "Cc").groups] == [
            name, f"{name} b"]
        assert read_people(msg, "Cc") == []


def test_an_empty_group_in_to_with_the_real_people_in_bcc():
    msg = build(to="undisclosed-recipients:;", bcc="a@x.com, b@x.com")
    assert envelope(msg)[1] == ["a@x.com", "b@x.com"]
    assert str(as_read(msg, "To")) == "undisclosed-recipients:;"
    assert b"a@x.com" not in wire_bytes(msg)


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
