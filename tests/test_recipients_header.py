"""The exact bytes of To, Cc and Reply-To.

Python folds a long header in ways that differ between its versions, and
some of them damage a name. htmail writes these three headers itself. The
expected lines are written out, so that any other program which has to write
the same message can be held to them.
"""
import base64
import re
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses

import pytest

from htmail.mail.message import build_message, needs_smtputf8, wire_bytes
from tests.recipient_lists import DOCUMENT, build, raw_header, read_people

X = "x" * 60
TWO_PEOPLE = "Ann Lee <ann.lee@example.com>, Bob Roe <bob.roe@example.com>, "
LAPTOP = "\U0001f469\u200d\U0001f4bb"       # one picture, three characters


@pytest.mark.parametrize("typed, lines", [
    ("bob@example.com", ["To: bob@example.com"]),
    ("Ann Lee <ann@example.com>, bob@example.com",
     ["To: Ann Lee <ann@example.com>, bob@example.com"]),
    # Quotes only where a character needs them, as Python's Address has it.
    ('"Ann Lee" <ann@example.com>', ["To: Ann Lee <ann@example.com>"]),
    ('"Lee, Ann" <ann@example.com>', ['To: "Lee, Ann" <ann@example.com>']),
    ("Dr. Lee <ann@example.com>", ['To: "Dr. Lee" <ann@example.com>']),
    ('"Ann \\"Bob\\" \\\\ Lee" <ann@example.com>',
     ['To: "Ann \\"Bob\\" \\\\ Lee" <ann@example.com>']),
    ("ann@example.com (Ann \\) Lee)", ['To: "Ann ) Lee" <ann@example.com>']),
    # A name with an accent is written in words of base64, all of it.
    ("Zo\u00eb Martin <zoe@example.com>",
     ["To: =?utf-8?b?Wm/DqyBNYXJ0aW4=?= <zoe@example.com>"]),
    ('"M\u00fcller, J\u00f6rg \\"JM\\"" <jm@example.com>, bob@example.com',
     ["To: =?utf-8?b?TcO8bGxlciwgSsO2cmcgIkpNIg==?= <jm@example.com>,",
      " bob@example.com"]),
    # Stray dots need the quotes. Other quotes that nothing needs are left.
    ('a..b@x.com, Ann <.a@x.com>, a.@x.com, "a..b"@x.com, "ab"@x.com',
     [('To: "a..b"@x.com, Ann <".a"@x.com>, "a."@x.com, "a..b"@x.com, '
      "ab@x.com")]),
    ('"a  \\"b\\"@"@x.com', ['To: "a  \\"b\\"@"@x.com']),
    ("Team: Ann <ann@example.com>, bob@example.com;",
     ["To: Ann <ann@example.com>, bob@example.com"]),
])
def test_the_header_as_it_is_sent(typed, lines):
    assert raw_header(build(to=typed), "To") == "\r\n".join(lines) + "\r\n"


@pytest.mark.parametrize("typed, lines", [
    # The first line, its header name included, holds 76 characters.
    (f"{X}@example.com", [f"To: {X}@example.com"]),
    (f"{X}x@example.com", ["To:", f" {X}x@example.com"]),
    # The comma counts.
    (f"{X[:-1]}@example.com, b@x.com", [f"To: {X[:-1]}@example.com,",
                                       " b@x.com"]),
    (f"{X}@example.com, b@x.com", ["To:", f" {X}@example.com,", " b@x.com"]),
    # Between two people, between a name and its address, and in a name.
    # The first line of these two has 76 characters, and 74.
    (TWO_PEOPLE + "Carol Moss <carol@example.com>",
     [f"To: {TWO_PEOPLE}Carol Moss", " <carol@example.com>"]),
    (TWO_PEOPLE + "Caroline Moss <carol@example.com>",
     [f"To: {TWO_PEOPLE}Caroline", " Moss <carol@example.com>"]),
    (("Ann Lee from the Department for International Development and "
      "Cooperation <ann@example.com>"),
     ["To: Ann Lee from the Department for International Development and",
      " Cooperation <ann@example.com>"]),
    # A quoted string is one word: other programs stop reading at a line
    # break in it. Two of these lines would have 77 characters, one has 76.
    (('"Department of International Relations, Development and Cooperation '
      'of the Region" <ann@example.com>, bob@example.com'),
     ["To:",
      (' "Department of International Relations, Development and Cooperation '
       'of the Region"'),
      " <ann@example.com>, bob@example.com"]),
    (('bob@example.com, "Lee, Ann M (Departments for International '
      'Development)" <ann@example.com>'),
     ["To: bob@example.com,",
      (' "Lee, Ann M (Departments for International Development)" '
       "<ann@example.com>")]),
    ('"Lee, ' + "x" * 43 + ' Ann" <ann@example.com>',
     ['To: "Lee, ' + "x" * 43 + ' Ann" <ann@example.com>']),
    ('"Lee, ' + "x" * 44 + ' Ann" <ann@example.com>',
     ['To: "Lee, ' + "x" * 44 + ' Ann"', " <ann@example.com>"]),
    # Words of at most 45 bytes, each 75 characters long or less.
    (('"Zo\u00eb Martin (Department for International Development and '
     'Cooperation)" <zoe@example.com>'),
     [("To: =?utf-8?b?Wm/DqyBNYXJ0aW4gKERlcGFydG1lbnQgZm9yIEludGVybmF0aW9u"
      "YWwgRGV2?="),
      " =?utf-8?b?ZWxvcG1lbnQgYW5kIENvb3BlcmF0aW9uKQ==?= <zoe@example.com>"]),
    (("Bob <bob@example.com>, "
     "\u682a\u5f0f\u4f1a\u793e\u6771\u4eac\u56fd\u969b\u7dcf\u5408\u7814"
     "\u7a76\u958b\u767a\u30bb\u30f3\u30bf\u30fc <info@example.com>"),
     ["To: Bob <bob@example.com>,",
      (" =?utf-8?b?5qCq5byP5Lya56S+5p2x5Lqs5Zu96Zqb57eP5ZCI56CU56m26ZaL55m6"
      "44K7?="),
      " =?utf-8?b?44Oz44K/44O8?= <info@example.com>"]),
    # A letter and its accent, and one picture, may go into two words. A
    # character may not.
    ("e" + "x" * 44 + "\u0301 Lee <e@example.com>",
     [("To: =?utf-8?b?ZXh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4"
      "eHh4eHh4?="),
      " =?utf-8?b?zIEgTGVl?= <e@example.com>"]),
    ("x" * 44 + "\u00e9 <e@example.com>",
     [("To: =?utf-8?b?eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4"
      "eHh4eHg=?="),
      " =?utf-8?b?w6k=?= <e@example.com>"]),
    (f"A {LAPTOP * 4} <a@example.com>",
     [("To: =?utf-8?b?QSDwn5Gp4oCN8J+Su/CfkanigI3wn5K78J+RqeKAjfCfkrvwn5Gp"
      "4oCN?="),
      " =?utf-8?b?8J+Suw==?= <a@example.com>"]),
    # What has no space in it is not broken, however long it is.
    ("a@x.com, " + "x" * 90 + " Lee <b@x.com>",
     ["To: a@x.com,", " " + "x" * 90, " Lee <b@x.com>"]),
])
def test_where_a_long_header_is_folded(typed, lines):
    assert raw_header(build(to=typed), "To") == "\r\n".join(lines) + "\r\n"


def test_with_smtputf8_names_and_addresses_are_written_as_they_are():
    msg = build(to='Zo\u00eb Martin <zo\u00eb@example.com>, "M\u00fcller, J" '
                   "<j@example.com>, a..\u00e9@x.com",
                cc="\u738b\u5c0f\u660e <wang@example.com>")
    assert needs_smtputf8(msg) is True
    assert raw_header(msg, "To") == (
        "To: Zo\u00eb Martin <zo\u00eb@example.com>, "
        '"M\u00fcller, J" <j@example.com>,\r\n'
        ' "a..\u00e9"@x.com\r\n')
    assert raw_header(msg, "Cc") == (
        "Cc: \u738b\u5c0f\u660e <wang@example.com>\r\n")


def test_with_smtputf8_a_line_is_measured_in_bytes():
    # 20 characters in 60 bytes: with "To: " and " <a@x.com>" 74, then 77.
    name = "\u738b" * 20
    for typed, lines in (
            (f"{name} <a@x.com>", [f"To: {name} <a@x.com>"]),
            (f"{name}\u738b <a@x.com>", [f"To: {name}\u738b", " <a@x.com>"])):
        msg = build(to=typed, bcc="\u00e9@x.com")
        assert raw_header(msg, "To") == "\r\n".join(lines) + "\r\n"


QUOTED = [(("Department of International Relations, Development and "
            "Cooperation of the Region"), "ann@example.com"),
          ("a \"b\" \\c " * 9 + "d", "c@example.com"),
          ("", "bob@example.com")]


@pytest.mark.parametrize("utf8", [False, True])
def test_long_quoted_names_are_found_in_the_header_as_it_is_sent(utf8):
    """Folds included, by a program that does not join the lines first."""
    names = [*QUOTED, ("M\u00fcller, " * 9 + "J", "jm@example.com")]
    typed = ", ".join(f'{quoted(name)} <{address}>' for name, address in names)
    msg = build(to=typed, cc=typed, reply_to=typed,
                bcc="\u00e9@x.com" if utf8 else "")
    sent = BytesParser().parsebytes(wire_bytes(msg))
    for header in ("To", "Cc", "Reply-To"):
        found = getaddresses([sent.get_all(header)[0]])
        assert [address for _, address in found] == [
            "ann@example.com", "c@example.com", "bob@example.com",
            "jm@example.com"]
        assert found[:3] == QUOTED


def quoted(name: str) -> str:
    return '"' + re.sub(r'(["\\])', r"\\\1", name) + '"'


@pytest.mark.parametrize("typed, line", [
    ("undisclosed-recipients:;", "Cc: undisclosed-recipients:;"),
    # The name of a group is one word too if it is in quotes.
    (('Nobody in this one:;, "Department of International Relations, Region '
      'North":;'),
     ("Cc: Nobody in this one:;,\r\n"
      ' "Department of International Relations, Region North":;')),
    (("Nobody in this one:;, Department of International Relations and Region "
      "North:;"),
     ("Cc: Nobody in this one:;, Department of International Relations and "
      "Region\r\n North:;")),
    ('"Sales, EU": ; , "Dev  Team":,;', 'Cc: "Sales, EU":;, Dev Team:;'),
    # Python 3.15 wrote the ; of the last one as a word of its own.
    (", ".join(f"nobody-in-group-{n}:;" for n in range(1, 5)),
     ("Cc: nobody-in-group-1:;, nobody-in-group-2:;, nobody-in-group-3:;,\r\n"
     " nobody-in-group-4:;"))])
def test_groups_with_nobody_in_them(typed, line):
    assert raw_header(build(cc=typed), "Cc") == line + "\r\n"


def test_cc_and_reply_to_are_written_the_same_way():
    typed = f'"Lee, Zo\u00eb" <z@x.com>, a..b@x.com, {X}@x.com'
    msg = build(cc=typed, reply_to=typed)
    expected = ("=?utf-8?b?TGVlLCBab8Or?= <z@x.com>, \"a..b\"@x.com,\r\n"
                f" {X}@x.com\r\n")
    assert raw_header(msg, "Cc") == f"Cc: {expected}"
    assert raw_header(msg, "Reply-To") == f"Reply-To: {expected}"
    assert raw_header(build(), "Reply-To") == (
        "Reply-To: me@sender.example\r\n")


def words_in(header: str) -> list[str]:
    return re.findall(r"=\?utf-8\?b\?([^? ]+)\?=", header)


@pytest.mark.parametrize("name", [
    "Zo\u00eb Martin (Vertrieb und Kundenbetreuung, Region Nord)",
    ("\u0418\u0432\u0430\u043d \u041f\u0435\u0442\u0440\u043e\u0432 - European "
    "Bank for Reconstruction and Development, London Headquarters"),
    "\u05e9\u05dc\u05d5\u05dd " * 20 + "\u05db", LAPTOP * 30,
    "a\u0301\u0323" * 40, "\u00e9" * 490, "\u00e9 " * 900 + "x",
    "? = _ \u00e9 = ? " * 8 + "x"])
@pytest.mark.parametrize("before", range(0, 70, 7))
def test_a_name_is_decoded_to_what_was_typed(name, before):
    lead = f"{'p' * before}@x.com, " if before else ""
    header = raw_header(build(to=f'{lead}"{name}" <n@x.com>, b@x.com'), "To")
    # Each word on its own is whole characters, and together they are the
    # name, so it does not matter how a program joins them.
    assert "".join(base64.b64decode(word).decode("utf-8")
                   for word in words_in(header)) == name
    lines = header.removesuffix("\r\n").split("\r\n")
    assert max(map(len, lines)) <= 76
    assert [line for line in lines if not line.strip()] == []
    assert max(map(len, header.split())) <= 75
    assert "?==?" not in header and "  " not in header
    assert re.search(r"\?=\r?\n? <n@x\.com>,", header)


def test_the_other_headers_are_folded_by_python_as_before():
    subject = "Zo\u00eb writes a subject that is " + "rather long " * 12
    # One line of 78 characters, where To would be folded.
    from_name = "Department for International Development at Head Off"
    msg = build_message(DOCUMENT, {
        "to": "a@x.com", "subject": subject.strip(),
        "from_addr": "me@sender.example", "display_name": from_name,
        "in_reply_to": "<parent@x.com>",
        "references": [f"<{n}{'r' * 40}@x.com>" for n in range(4)]})
    for name in ("Subject", "From", "References", "Date", "Message-ID"):
        python = EmailMessage()
        python[name] = msg[name]
        assert raw_header(msg, name).encode() == (
            python.as_bytes().replace(b"\n", b"\r\n")
            .removesuffix(b"\r\n"))
    assert raw_header(msg, "From") == (
        f"From: {from_name} <me@sender.example>\r\n")
    assert len(raw_header(msg, "From").strip()) == 78


def test_a_list_reads_the_same_in_a_message_as_on_its_own():
    # The guard looks at one header, the server gets the whole message.
    typed = f'"Lee, Zo\u00eb" <z@x.com>, a..b@x.com, {X}@x.com, "a b"@x.com'
    assert read_people(build(to=typed), "To") == [
        ("Lee, Zo\u00eb", "z@x.com"), ("", '"a..b"@x.com'),
        ("", f"{X}@x.com"), ("", '"a b"@x.com')]
