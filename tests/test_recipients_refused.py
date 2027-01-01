"""The typed lists that are refused, and what each refusal says."""
import re

import pytest

from htmail.mail import recipients
from htmail.mail.message import (
    MAX_ADDRESS_FIELD,
    MessageError,
    envelope,
    wire_bytes,
)
from tests.recipient_lists import COMMAS, build, refusal

# Many of these lists once lost someone, added someone, changed an address or
# put the user's text into the SMTP command, on some version of Python. The
# others are not clear enough to be sure whom they name.
REFUSED = [
    # Several addresses, or an address and more, in one pair of quotes.
    '"ann@x.com bob.org"', '"john smith"', '"a@x.com (b@y.com)"',
    '"<a@x.com> NOTIFY=NEVER"', '"a@x.com, b@x.com"', '"a@x.com; b@x.com"',
    'Ann <"a@x.com, b@x.com">', 'Ann <"a@x.com; b@x.com">',
    'Ann <"<a@x.com> NOTIFY=NEVER">', '"Ann <a@x.com>"',
    # A backslash between those quotes, whatever it stands for.
    '"DOMAIN\\bob@x.com"', '"a\\b@x.com"', '"a\\@x.com"', '"a@x\\.com"',
    '"\\"a b\\"@x.com"', '"\\a@x.com"', 'b@x.com, "a@x.com\\\\"',
    # Before the @ a backslash that is not needed there.
    r'"DOMAIN\bob"@x.com', r'Ann <"DOMAIN\bob"@x.com>', r'"a\ b"@x.com',
    r'"a\@b"@x.com', r'"a\\\b"@x.com', r'Team: "a\.b"@x.com;',
    r'"a\b"@x.com (Ann)', r'"a\b"@x.com <"a\b"@x.com>', r'"\a"@x.com',
    # Nothing before the @, or dots alone.
    '""@x.com', 'Ann <""@x.com>', ".@x.com", "...@x.com", '"."@x.com',
    '".."@x.com', 'Ann <"..."@x.com>', '".@x.com"', "a@x.com (.@y.com)",
    # Python's getaddresses finds no one in these.
    '"[a]"@x.com', '"a[b"@x.com', 'b@x.com, Ann <"["@x.com>',
    # Quotes around what no address may hold, dropped or not.
    '"a\u200bb"@x.com', '"a\u00a0b"@x.com', '"a\tb"@x.com',
    # A line break, another control character, half of a surrogate pair.
    "a@x.com,\nb@x.com", "a@x.com\n,", ",\r\na@x.com", "Ann\n<a@x.com>",
    '"Ann\nBob" <a@x.com>', "a@x.com\x00", "Ann\x1b <a@x.com>",
    "a@x.com,\x85b@x.com", "a\ud800@x.com", "Ann \udc00 <a@x.com>",
    "a@x.com,\u2028b@x.com", "a@x.com\u2029,b@x.com", "Ann\u2028<a@x.com>",
    '"Ann\u2029Bob" <a@x.com>', "a@x.com;\u2028,",
    # Names in their encoded form, also spelled so that unescaping makes one.
    "=?utf-8?Q?Doe=2C_John?= <j@x.com>",
    "=?utf-8?Q?boss=40x.com?= <j@x.com>",
    '"=?utf-8?Q?boss=40x.com?=" <j@x.com>',
    '"=\\?utf-8\\?Q\\?boss=40x.com\\?=" <j@x.com>',
    "a@x.com (=?utf-8?Q?boss?=)", "=?utf-8?Q?Team?=: a@x.com;",
    # An entry without an address.
    "Doe, John <j@x.com>", "'Doe, John' <j@x.com>", "bob", "a@x.com, bob",
    "Ann <>", "<>", "Ann <bob>", "a@x.com, (bye)", "(a@x.com)", '""',
    "()", "(<a@x.com>)", "a@x.com, (b@x.com), c@x.com", "Ann (a@x.com)",
    "a@x.com <Ann>",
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
    "ann@example.com (old \\), bob@example.com (backup \\()), jane@example.com",
    ("Team: ann@example.com (old \\), bob@example.com (backup \\()), "
    "jane@example.com;"),
    "a@x.com (b\\@y.com)", "a@x.com (a\\@x.com, b@x.com)",
    # The name is the address, but for a letter's case or a space.
    "Ann@x.com <ann@x.com>", "Sales@x.com <sales@x.com>",
    "ann@x.com (Ann@x.com)", 'ann@x.com ("Ann@x.com")',
    '"Ann  Lee"@x.com <"Ann Lee"@x.com>', '"Ann Lee"@x.com <"Ann  Lee"@x.com>',
    '"Ann\u00a0Lee"@x.com <"Ann Lee"@x.com>', "\u00e9@x.com <\u00c9@x.com>",
    "''ann@x.com'' <ann@x.com>",
    # Two domains, though casefold() takes them for one.
    "ann@stra\u00dfe.de <ann@strasse.de>", "\u212aim@x.com <kim@x.com>",
    "a@\u212aim.com <a@kim.com>", "a@M\u00dcLLER.de <a@m\u00fcller.de>",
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
    # The \) belongs to the comment, which nothing else closes.
    "a@x.com (Ann \\), b@x.com", "a@x.com (Ann \\)", "a@x.com (Ann \\\\\\)",
    "a@x.com (b \\", "Team: a@x.com (b \\);, c@x.com;",
    "a@x.com (a (b \\)), c@x.com",
    "a@x.com>", "<<a@x.com>>", "Ann :) <a@x.com>", 'Ann <"a>@x.com>',
    # Colons.
    "mailto:a@x.com", '"a@x.com": b@x.com', "Team: a@x.com, b@x.com",
    "Team: Sub: a@x.com;;", "mailto:a@x.com, mailto:b@x.com;",
    ": a@x.com;", '"": a@x.com;', "a@x.com: b@x.com;",
    '"a@x.com": b@x.com;', '"Sales @ Acme": b@x.com;', ":),?=a@[\t",
    # Links, also with a ; at the end, which makes a group of any other.
    "mailto:a@x.com;", "MAILTO:a%2Bb@x.com;", "mailto : a@x.com ;",
    "mailto:?subject=ann@example.com;", "mailto:?subject=a@x.com,b@x.com;",
    "a@x.com, MailTo:b@x.com;", "mailto:;", "mailto:a@x.com;, b@x.com",
    "https://example.org/alice@example.com;", "http://a@x.com;",
    "http:a@x.com;", "HTTPS:a@x.com;", "ftp://a@x.com;", "sip:a@x.com;",
    "sips:a@x.com;", "xmpp:a@x.com;", "im:a@x.com;", "IM: a@x.com;",
    "acct:a@x.com;", "ssh://a@x.com;", "Our site: //x.org/a@x.com;",
    "pres:a@x.com;", "cid:logo@x.com;", "mid:part1.2@x.com;",
    "SMTP:a@x.com;", "skype:a@x.com;", "callto:a@x.com;",
    "facetime:a@x.com;", "tel:+15550100@x.com;", "sms: +15550100@x.com;",
    "Team: b@x.com, mailto:a@x.com;", '"Web"://a@x.com;, mailto:a@x.com;',
    'Links "x:y"://x.org/alice@example.com;', "Web (a:b): //x.org/a@x.com;",
    "file:/home/ann@x.org;", "Team:/a@x.com;", "Team: /a@x.com;",
    "Team:?subject=a@x.com;", "Team: ?subject=a@x.com;",
    "Email mailto:?subject=ann@example.com,bob@example.com;",
    "Contact mailto:ann%2Bnews@x.com;", "Contact  MailTo : ann@x.com;",
    "url=mailto:ann@x.com;", "Contactmailto:ann%2Bnews@x.com;",
    "_mailto:a@x.com;", "Automailto: a@x.com;",
    # Not an address.
    "a @x.com", "a@ x.com", "a @ x.com", "a@", "@x.com", "@", "a@@x.com",
    "a@b@x.com", "a@x..com", "a@.x.com", "a@x.com.", "a@[1.2.3.4]",
    "Ann <a@[IPv6:::1]>", "a@x.com\u200b", "\ufeffa@x.com", "a\\b@x.com",
    "a[b]@x.com", "a@x!.com", "a@x\u3002com", "\U0001f600@x.com",
    # A part of a domain with a hyphen at either end, or that starts with a
    # mark which belongs on the letter before it.
    "a@-x.com", "a@x-.com", "a@x.com-", "a@x.-", "a@y.-x.com",
    "a@\u0301x.com", "a@x.\u0301com", "a@\u0902\u0939.com",
    # A group's name that would have to be encoded, with nobody in it.
    "Zo\u00eb:;", "Zo\u00eb:;, \u00c9quipe:;", 'Team:;, "Sales \u2013 EU":,;',
    "\U0001f600:;;",
]


@pytest.mark.parametrize("field", ["to", "cc", "bcc", "reply_to"])
@pytest.mark.parametrize("typed", REFUSED)
def test_a_list_that_is_not_clear_is_refused(field, typed):
    # The guard on Python's parser is not what refuses any of these.
    assert recipients.READ_BACK_FAILED not in refusal(**{field: typed})


ENCODED = ("which mail software can take for the start of an encoded name; type "
           "a name as plain text without it, or use an address without it")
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
    ('"Ann <a@x.com>"', ["has more than an address in quotes",
                         '"Ann" <ann@example.com>']),
    ('"a@x.com (Ann)"', ["has more than an address in quotes"]),
    ('"Ann a@x.com"', ["has more than an address in quotes"]),
    ('"<a@x.com>"', ["has more than an address in quotes"]),
    # Quotes around a mistyped address: what is wrong with the address.
    ('"@x.com"', ["there is nothing before the @ in '@x.com'"]),
    ('"a@"', ["'a@' is not one email address"]),
    ('"a@x..com"', ["'a@x..com' is not one email address"]),
    ('"a@[1.2.3.4]"', ["'a@[1.2.3.4]' uses a domain literal"]),
    ('"a@x.com."', ["'a@x.com.' is not one email address"]),
    ('"a@x.com,"', ["'a@x.com,' is not one email address"]),
    ('"a@x.com\u200b"', [r"'a@x.com\u200b' is not one email address"]),
    ('"a@@x.com"', ["'a@@x.com' has more than one @ in it"]),
    ('"a@x.com;b@x.com"', ["more than one address in one pair of quotes"]),
    ('a@x.com, "b@x.com', ["the \"", "never closed"]),
    ("a@x.com (b", ["the (", "'(b'", "never closed"]),
    ("Ann <a@x.com", ["the <", "'<a@x.com'", "never closed"]),
    ("a@x.com)", ["the )", "'a@x.com)'", "closes nothing"]),
    # Words that are true for a name and for an address, and the place.
    ("=?utf-8?Q?Doe?= <j@x.com>", ["there is a =? in", ENCODED,
                                  "'=?utf-8?Q?Doe?= <j@x.com>'"]),
    ("a=?b@example.com", ["there is a =? in 'a=?b@example.com'", ENCODED]),
    ("bob@example.com, " * 40 + '"Ann =\\?x" <ann@example.com>, b=?@x.com',
     [r"there is a =\? in ", ENCODED,
      r"""'le.com, bob@example.com, "Ann =\\?x" <ann@example.com>, b=...'"""]),
    ("mailto:a@x.com", ["'mailto:' starts a link", "the address alone"]),
    ("a@x.com, MAILTO : b@x.com;", ["'MAILTO:' starts a link",
                                   "the address alone"]),
    ("https://x.org/a@x.com;", ["'https:' starts a link",
                                "the address alone"]),
    ("Our site: //x.org/a@x.com;", ["there is a / after 'Our site:'",
                                    "as in a link", "the address alone",
                                    "quotes around the name of a group"]),
    ("Team:?subject=a@x.com;", ["there is a ? after 'Team:'",
                                "as in a link", "the address alone",
                                "quotes around the name of a group"]),
    ("Contact MailTo:a@x.com;", ["'MailTo:' starts a link",
                                 "quotes around the name of a group"]),
    ("Sales: a@x.com", ["the colon after 'Sales'", "remove 'Sales:'",
                        'as in "Team: ann@example.com;"; if']),
    ("A: b: a@x.com;", ["the colon after 'A'", "remove 'A:'"]),
    (": a@x.com;", ["the colon in ': a@x.com;'", "needs the name of a group",
                      'as in "Team: ann@example.com;"']),
    ('"a@x.com": b@x.com', ["a group's name", COMMAS]),
    ("a@[1.2.3.4]", ["'a@[1.2.3.4]'", "domain literal", "a domain name"]),
    ("a@x.com,\nb@x.com", ["line break", r"'a@x.com,\nb@x.com'", "remove"]),
    ("a\ufe0f@x.com", ["U+FE0F", r"'a\ufe0f@x.com'", "remove"]),
    # The invisible character first: the backslash is not what is in the way.
    ('"a\\b\u3164"@x.com', ["an invisible character, U+3164 in Unicode",
                            r"""'"a\\b\u3164"@x.com'"""]),
    ("Ann\U000e0100 a@x.com", [r"'Ann\U000e0100 a@x.com' has text before"]),
    ("Ann\ufe0f <a@x\U000e0100.com>", ["U+E0100", "remove"]),
    ('"a@x.com\u3164"', ["U+3164", "remove"]),
    ('"a[b"@x.com', ["a [ in", "'\"a[b\"@x.com'", "without it"]),
    ("a\ud800@x.com", ["cannot be sent", r"\ud800", "remove"]),
    ("a@x.com\u200b", [r"'a@x.com\u200b'", "is not one email address"]),
    ('"DOMAIN\\bob@x.com"', ["a backslash", r"DOMAIN\\bob@x.com",
                              "take these outer quotes away"]),
    (r'"\"a b\"@x.com"', ["a backslash", "take these outer quotes away",
                          "backslash in front of a quote"]),
    ("<Ann> a@x.com", ["'<Ann> a@x.com'", "between < and >", "in front",
                       "Ann <ann@example.com>"]),
    ("<> a@x.com", ["'<> a@x.com'", "between < and >"]),
    ("Ann <Smith> @annsmith", ["'<Smith>' in 'Ann <Smith> @annsmith'",
                               "holds no email address",
                               "Ann <ann@example.com>"]),
    ("Ann <ann> (see @home)", ["'<ann>' in 'Ann <ann> (see @home)'",
                               "holds no email address"]),
    ("<Ann> (a@x.com)", ["'<Ann>' in", "holds no email address"]),
    ("<Ann> <a@x.com> Lee", ["'<Ann>' in", "holds no email address"]),
    ("Ann <a@x.com> @home", ["'Ann <a@x.com> @home'", COMMAS]),
    (r'"DOMAIN\bob"@x.com', ["a backslash in front of 'b'",
                             r'in "DOMAIN\bob"@x.com;', "type it twice",
                             "or remove it"]),
    (r'Ann <"a\"b\ \c"@x.com>', ["a backslash in front of ' '",
                                 r'in "a\"b\ \c"@x.com;']),
    (r'"' + "a" * 99 + r'\b"@x.com', ["in front of 'b'", "aaa...;"]),
    ("<Ann> <a@x.com>", ["the address in '<Ann> <a@x.com>' goes between",
                         "the name in front"]),
    # What stands there is no good address: what is wrong with it.
    ("<Ann> ...@x.com", ["only dots before the @ in '...@x.com'"]),
    ("<Ann> <a@-x.com>", ["the domain in 'a@-x.com'", "hyphen"]),
    ("<Ann> //site.example/a@x.com", ["'//site.example/a@x.com' looks like"]),
    ("Bob Smith ...@x.com", ["only dots before the @ in '...@x.com'"]),
    ("Bob site.example/a@x.com", ["'site.example/a@x.com' looks like a link"]),
    ("<a@x.com> b@x.com", ["'<a@x.com> b@x.com'", COMMAS]),
    ("<Ann> a@x.com b@x.com", ["'<Ann> a@x.com b@x.com'", COMMAS]),
    ('""@x.com', ["nothing before the @", "'\"\"@x.com'"]),
    ("@x.com", ["nothing before the @", "'@x.com'"]),
    ("Ann <..@x.com>", ["only dots before the @", "'..@x.com'"]),
    ('"."@x.com', ["only dots before the @", "'\".\"@x.com'"]),
    ("John.Smith@x.com <john.smith@x.com>",
     ["the name 'John.Smith@x.com'", "the address 'john.smith@x.com'",
      "differ", '"John.Smith@x.com" <john.smith@x.com>']),
    ("ann@x.com (Ann@x.com)", ['"Ann@x.com" <ann@x.com>']),
    ('"Ann  Lee"@x.com <"Ann Lee"@x.com>',
     ["differ", r'"\"Ann  Lee\"@x.com" <"Ann Lee"@x.com>']),
    ("Team:;, Zo\u00eb:;", ["the group 'Zo\u00eb'", "nobody", "ASCII",
                            '"undisclosed-recipients:;"']),
    ("(a@x.com)", ["'(a@x.com)'", "round brackets", "<ann@example.com>"]),
    ("(<a@x.com>)", ["'(<a@x.com>)'", "round brackets"]),
    ("Ann (a@x.com)", ["'Ann (a@x.com)'", "round brackets"]),
    ("a@x.com, (bye)", ["'(bye)'", "only text in brackets"]),
    ("()", ["'()'", "only text in brackets"]),
    ("a@x.com <Ann>", ["'Ann' has no email address"]),
    ("a@x.com,\u2028b@x.com", ["line break", r"\u2028", "remove"]),
    ("a@x-.com", ["'a@x-.com'", "hyphen"]),
    ("a@x.\u0301com", ["U+0301", "remove"]),
    ("Ann <a@x.com> (work)", ["'(work)'", "in front of it"]),
    ("Ann <>", ["'Ann <>'", "between < and >"])])
def test_a_refusal_names_the_entry_and_says_what_to_change(typed, said):
    for field, label in (("to", "the recipient list"), ("cc", "cc"),
                         ("bcc", "bcc"), ("reply_to", "reply-to")):
        message = refusal(**{field: typed})
        assert message.startswith(f"{label}: ")
        assert [part for part in said if part not in message] == []


@pytest.mark.parametrize("typed, then", [
    (r'"\"a b\"@x.com"', '"a b"@x.com'),
    (r'"Ann \"Lee\" <a@x.com>"', "a@x.com"),
    (r'"DOMAIN\bob@x.com"', r"'DOMAIN\\bob@x.com' is not one email address"),
    (r'"\"DOMAIN\bob\"@x.com"', "a backslash in front of 'b'")])
def test_the_advice_about_outer_quotes_can_be_followed(typed, then):
    """It reaches the address, or ends in another true refusal."""
    assert "take these outer quotes away" in refusal(to=typed)
    retyped = typed[1:-1].replace(r'\"', '"')
    if then.endswith("@x.com"):
        assert envelope(build(to=retyped))[1] == [then]
    else:
        assert then in refusal(to=retyped)


@pytest.mark.parametrize("typed, twice, without", [
    (r'"DOMAIN\bob"@x.com', r'"DOMAIN\\bob"@x.com', "DOMAINbob@x.com"),
    (r'"a\ b"@x.com', r'"a\\ b"@x.com', '"a b"@x.com'),
    (r'"a\@b"@x.com', r'"a\\@b"@x.com', '"a@b"@x.com')])
def test_the_advice_about_a_backslash_before_the_at_can_be_followed(
        typed, twice, without):
    assert "type it twice" in refusal(to=typed)
    for retyped, reached in ((typed.replace("\\", "\\\\"), twice),
                             (typed.replace("\\", ""), without)):
        assert envelope(build(to=retyped))[1] == [reached]


@pytest.mark.parametrize("typed", [
    "Doe, John <j@x.com>", "Bob Smith bob@x.com", "mailto:a@x.com",
    "a@x.com bob", "a@[1.2.3.4]", "a @x.com", '"john smith"',
    "Ann@x.com <ann@x.com>", "(a@x.com)", "a@x.com <Ann>", "<Ann> a@x.com"])
def test_no_advice_about_commas_where_it_would_add_someone(typed):
    assert COMMAS not in refusal(to=typed)


@pytest.mark.parametrize("address", [
    "a@x.com", '"a b"@x.com', "a..b@x.com", "...@x.com", "a@-x.com",
    "a@x-.com", "a\ufe0f@x.com", '"a\\b"@x.com', '"a["@x.com',
    "//site.example/a@x.com", "a@" + "b" * 64 + ".com", "a@\u0301x.com",
    "a" * 250 + "@x.com", "a@x..com", "a@[1.2.3.4]", '""@x.com'])
@pytest.mark.parametrize("typed, says, retyped", [
    ("<Ann> {}", "goes between < and >", "Ann <{}>"),
    ("<Ann> <{}>", "goes between < and >", "Ann <{}>"),
    ("Bob Smith {}", "put the address in angle brackets", "Bob Smith <{}>")])
def test_an_address_is_only_sent_elsewhere_if_it_is_good(
        typed, says, retyped, address):
    if says in refusal(to=typed.format(address)):
        assert len(envelope(build(to=retyped.format(address)))[1]) == 1
    else:
        assert address not in ("a@x.com", "a..b@x.com")


def test_no_address_holds_a_character_that_nobody_can_see():
    # They count as letters or marks. All of Unicode that does and has the
    # property Default_Ignorable_Code_Point.
    unseen = [0x34f, 0x115f, 0x1160, 0x17b4, 0x17b5, 0x180b, 0x180c, 0x180d,
              0x180f, 0x3164, *range(0xfe00, 0xfe10), 0xffa0,
              *range(0xe0100, 0xe01f0)]
    for number in unseen:
        for typed in (f"a{chr(number)}@x.com", f"a@{chr(number)}x.com",
                      f'"a{chr(number)}\\b"@x.com'):
            with pytest.raises(MessageError, match=f"U\\+{number:04X} ") as said:
                recipients.parse_recipients(typed, "to", "To")
            # Shown as its number in the address too.
            assert chr(number) not in str(said.value)
            code = f"u{number:04x}" if number < 0x10000 else f"U{number:08x}"
            assert f"\\{code}" in str(said.value)


@pytest.mark.parametrize("field", ["to", "cc", "bcc", "reply_to"])
@pytest.mark.parametrize("typed", [
    "Ann{} <ann@x.com>", '"Lee, {}Ann" <ann@x.com>', "ann@x.com (Ann{})",
    "Te{}am: ann@x.com;", '"Team{}": ann@x.com;', "Team{}:;", "a{}nn@x.com",
    "ann@x{}.com", "{}ann@x.com", "ann@x.com{}", '"a{}nn"@x.com',
    "bob@x.com, {}, ann@x.com"])
def test_no_character_that_changes_the_direction_of_text(field, typed):
    """With one in a name, the message details showed the address backwards."""
    for char, number in (
            ("\u202a", "202A"), ("\u202b", "202B"), ("\u202c", "202C"),
            ("\u202d", "202D"), ("\u202e", "202E"), ("\u2066", "2066"),
            ("\u2067", "2067"), ("\u2068", "2068"), ("\u2069", "2069")):
        message = refusal(**{field: typed.format(char)})
        assert (f"there is an invisible character, U+{number} in Unicode, "
                "that changes the direction of text, in ") in message
        # Its place is shown, and the character itself is not.
        assert f"\\u{number.lower()}" in message
        assert char not in message
        assert message.endswith("; remove it")


def test_a_character_that_changes_the_direction_is_found_in_a_long_list():
    message = refusal(to="bob@x.com, " * 50 + "Ann Lee\u202e <ann@x.com>")
    assert r"bob@x.com, bob@x.com, Ann Lee\u202e <ann@x.com>'" in message


@pytest.mark.parametrize("typed", [
    "John.Smith@x.com <john.smith@x.com>", "ann@x.com (Ann@x.com)",
    '"Ann  Lee"@x.com <"Ann Lee"@x.com>', '\'Ann@x.com\' <ann@x.com>',
    '"a\\"\\\\B"@x.com <"a\\"\\\\b"@x.com>'])
def test_the_advice_for_a_name_that_differs_can_be_typed(typed):
    """Reaches the address, and nobody else."""
    address = re.search(r"<(.*)>|^(\S+) \(", typed)
    said = refusal(to=typed).partition("write ")[2]
    assert envelope(build(to=said))[1] == [address[1] or address[2]]


# 63 letters are the most in one part of a domain.
LABEL = "b" * 63


@pytest.mark.parametrize("typed, said", [
    ("a" * 242 + "@example.com", None),
    ("a" * 243 + "@example.com", "255 bytes long, over the 254"),
    # The quotes that it is sent with count, and so does each byte.
    ("a." + "." + "a" * 237 + "@example.com", None),
    ("a." + "." + "a" * 238 + "@example.com", "255 bytes long, over the 254"),
    ("\u00e9" * 121 + "@example.com", None),
    ("\u00e9" * 121 + "a@example.com", "255 bytes long, over the 254"),
    # Longer than 64 before the @, as reply addresses of websites are.
    (f"reply+{'A1' * 40}@reply.example.com", None),
    (f"a@{LABEL}.com", None), (f"a@{LABEL}b.com", "64 characters, over the 63"),
    ("a@" + "\u00e9" * 63 + ".com", None),
    ("a@" + "\u00e9" * 64 + ".com", "64 characters, over the 63"),
    (f"a@{LABEL}.{LABEL}.{LABEL}.{'c' * 60}", None),
    (f"a@{LABEL}.{LABEL}.{LABEL}.{'c' * 61}", "255 bytes long, over the 254"),
    (f"a@{LABEL}.{LABEL}.{LABEL}.{'c' * 62}",
     "a domain of 254 bytes, over the 253"),
    (f"a@{LABEL}.{LABEL}.{LABEL}." + "\u00e9" * 31,
     "a domain of 254 bytes, over the 253"),
])
def test_the_length_of_an_address(typed, said):
    for text in (typed, f"Ann <{typed}>"):
        if said is None:
            assert len(envelope(build(to=text))[1]) == 1
        else:
            message = refusal(to=text)
            assert said in message
            assert len(message) < 200


@pytest.mark.parametrize("typed, fits", [
    # On a line of its own, after one space: 998 bytes and the line break.
    ("x" * 997 + " <a@x.com>", True), ("x" * 998 + " <a@x.com>", False),
    ("a@x.com (" + "x" * 998 + ")", False),
    # With the quotes, and every backslash that is added in them.
    ('"' + "x" * 994 + ',"<a@x.com>', True),
    ('"' + "x" * 995 + ',"<a@x.com>', False),
    ('"' + "\\\\" * 498 + '"<a@x.com>', False),
    # Two bytes for each: this name is one line only if the server takes
    # UTF-8, and another field decides that.
    ("\u00e9" * 498 + " <a@x.com>", True),
    ("\u00e9" * 499 + " <a@x.com>", False),
    # Spaces let it be folded, as many as it takes, but not in quotes.
    ("John " * 790 + "<a@x.com>", True),
    ('"' + "John, " * 165 + 'Johnn" <a@x.com>', True),
    ('"' + "John, " * 165 + 'Johnny" <a@x.com>', False),
    ('"' + "\u00e9, " * 248 + '\u00e9," <a@x.com>', True),
    ('"' + "\u00e9, " * 248 + '\u00e9,x" <a@x.com>', False),
    ('"' + "John, " * 164 + 'John Jr..":;', True),
    ('"' + "John, " * 164 + 'John Jr...":;', False),
    ("x" * 995 + ":;", True), ("x" * 996 + ":;", False),
])
def test_the_length_of_a_line(typed, fits):
    if fits:
        for more in ({}, {"bcc": "\u00e9@x.com"}):
            raw = wire_bytes(build(cc=typed, **more))
            lines = raw.partition(b"\r\n\r\n")[0].split(b"\r\n")
            assert max(map(len, lines)) <= 998
    else:
        message = refusal(cc=typed)
        assert "too long for one line of an email" in message
        assert len(message) < 250


def test_a_refusal_cuts_a_long_entry():
    message = refusal(to="Bob " * 900)
    assert "'" + "Bob " * 14 + "B...'" in message
    assert len(message) < 300


def test_the_length_limit_comes_first():
    message = refusal(cc="(" * (MAX_ADDRESS_FIELD + 1))
    assert message == "cc is 4,001 characters, over the 4,000 limit"
