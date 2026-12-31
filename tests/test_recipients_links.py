"""Links that were pasted as recipients, and the lists that only look alike."""
import re

import pytest

from htmail.mail import recipients
from htmail.mail.message import envelope
from tests.recipient_lists import build, people, refusal

IN_A_LINK = "type the address alone, as in ann@example.com"
QUOTE_THE_NAME = "put quotes around the name of a group"
QUOTE_THE_START = "put the part before the @ in quotes"


def a_sign(sign, name):
    return [f"there is a {sign} after '{name}:', as in a link", IN_A_LINK,
            QUOTE_THE_NAME]


def a_scheme(name):
    return [f"'{name}:' starts a link", IN_A_LINK, QUOTE_THE_NAME]


def a_code(code, address):
    return [f"there is a {code} in '{address}', as a link writes a character",
            "type the address itself", "put the group's name in quotes"]


def a_path(address):
    return [f"'{address}' looks like a link", IN_A_LINK, QUOTE_THE_START]


# What comes right after the colon.
SIGNS = [
    ("data:,ann%2Bnews@example.com;", a_sign(",", "data")),
    ("data:,ann@example.com;", a_sign(",", "data")),
    ("data:,ann@example.com", a_sign(",", "data")),
    ("Team:,/ann@example.com;", a_sign(",", "Team")),
    ("Team:,?subject=ann@example.com;", a_sign(",", "Team")),
    ("Team:\u00a0, ann@example.com;", a_sign(",", "Team")),
    ("Team:,;", a_sign(",", "Team")),
    ("bob@example.com, Team (Berlin): /ann@example.com;",
     a_sign("/", "Team (Berlin)")),
    # A port, as in site.example:8080/path.
    ("site.example:8080/path/ann@example.com;",
     a_sign("port and a /", "site.example")),
    ("//localhost:80/@ann.example;", a_sign("port and a /", "//localhost")),
]
# A link without its scheme that has a colon in it, before what is an address.
STARTS = [(f"{name}:pw@example.com;",
           [f"'{name}:' looks like the start of a link", IN_A_LINK,
            QUOTE_THE_NAME])
          for name in ("//ann", "//site.example/talk", "site.example/talk",
                       "www.site.example?to")]
# A character in the way a link writes it, in a group whose name is not in
# quotes.
CODES = [
    ("Contact sip:ann%2B1@example.com;", a_code("%2B", "ann%2B1@example.com")),
    ("Team: ann%2b1@example.com;", a_code("%2b", "ann%2b1@example.com")),
    ("Team: Ann <ann%2B1@example.com>;", a_code("%2B", "ann%2B1@example.com")),
    ("Team: ann%2B1@example.com (Ann);", a_code("%2B", "ann%2B1@example.com")),
    ('Team: "ann%2B1@example.com";', a_code("%2B", "ann%2B1@example.com")),
    ("Team: bob@example.com, <ann%40example.com@example.org>;",
     a_code("%40", "ann%40example.com@example.org")),
    ('Contact "me": 100%ann%C3%A9@example.com;',
     a_code("%C3", "100%ann%C3%A9@example.com")),
    ("Team: a..%2B@example.com;", a_code("%2B", "a..%2B@example.com")),
]
# The name of a link, as the whole name or at the end of it.
NAMES = [
    *[(f"{name}:ann@example.com;", a_scheme(name)) for name in (
        "smtps", "imap", "imaps", "jabber", "nntp", "urn", "mms",
        "facetime-audio", "message", "Smtps", "FaceTime-Audio")],
    ("smtps:ann%2B1@example.com;", a_scheme("smtps")),
    ("nntp:12345@news.example.com;", a_scheme("nntp")),
    ("url=https:ann@example.com;", a_scheme("https")),
    ("href='https:ann@example.com;", a_scheme("https")),
    ('see ""https:ann@example.com;', a_scheme("https")),
    ("my_SIP:ann@example.com;", a_scheme("SIP")),
    ("Team [tel:15550100@example.com;", a_scheme("tel")),
    ("\u200bhttps:ann@example.com;", a_scheme("https")),
    # Comments are left out of the name first.
    ("mailto (x): ann@example.com;", a_scheme("mailto")),
    ("Contact mailto (a (b) \\) c) : ann@example.com;", a_scheme("mailto")),
    ("(x) mailto(y): ann@example.com;", a_scheme("mailto")),
    ("sip (work): ann@example.com;", a_scheme("sip")),
    ("(see) https:ann@example.com;", a_scheme("https")),
    ("url=(x)https:ann@example.com;", a_scheme("https")),
]
# A link without its scheme, wherever an address may stand.
PATHS = [
    *[(typed, a_path("//site.example/path/ann@example.com")) for typed in (
        "//site.example/path/ann@example.com",
        "Ann <//site.example/path/ann@example.com>",
        "//site.example/path/ann@example.com (Ann)",
        '"//site.example/path/ann@example.com"',
        "bob@example.com, < //site.example/path/ann@example.com >",
        "Team: bob@example.com, //site.example/path/ann@example.com;",
        '"Team"://site.example/path/ann@example.com;')],
    ("site.example/path/ann@example.com",
     a_path("site.example/path/ann@example.com")),
    ("www.site.example/@ann.example",
     a_path("www.site.example/@ann.example")),
    ("Team: site.example/@ann.example;", a_path("site.example/@ann.example")),
    ("//ann@example.com", a_path("//ann@example.com")),
    ("WWW.My-Site_1.example/ann@example.com",
     a_path("WWW.My-Site_1.example/ann@example.com")),
    ("192.168.0.1/ann@example.com", a_path("192.168.0.1/ann@example.com")),
    ("stra\u00dfe.example/ann@example.com",
     a_path("stra\u00dfe.example/ann@example.com")),
    ("www.site.example?to=ann@example.com",
     a_path("www.site.example?to=ann@example.com")),
]


@pytest.mark.parametrize("field, label", [
    ("to", "the recipient list"), ("cc", "cc"), ("bcc", "bcc"),
    ("reply_to", "reply-to")])
@pytest.mark.parametrize("typed, said", [*SIGNS, *STARTS, *CODES, *NAMES, *PATHS])
def test_a_link_is_refused_and_named(field, label, typed, said):
    message = refusal(**{field: typed})
    assert message.startswith(f"{label}: ")
    assert [part for part in said if part not in message] == []


@pytest.mark.parametrize("typed", [
    # Refused for another reason that is true as well.
    'href="https:ann@example.com;', "https://a@site.example/ann@example.com;",
    "<https://site.example/@ann.example>", "Ann <mailto:ann@example.com>",
    "[Ann](mailto:ann@example.com)", "http:\\\\site\\ann@example.com;",
    "view-source:https://site.example/ann@example.com;",
    "mailto\uff1aann@example.com", "sip:ann%40example.com;",
    '<a href="mailto:ann@example.com">Ann</a>;'])
def test_other_links_are_refused_too(typed):
    assert recipients.READ_BACK_FAILED not in refusal(to=typed)


@pytest.mark.parametrize("typed, expected", [
    # Ordinary names of groups. "news" and "data" are links as well.
    ("Data: ann@example.com, bob@example.com;",
     [("", "ann@example.com"), ("", "bob@example.com")]),
    ("News: ann@example.com;", [("", "ann@example.com")]),
    ("Team (Berlin): ann@example.com;", [("", "ann@example.com")]),
    ("(Berlin): ann@example.com;", [("", "ann@example.com")]),
    # After a space, or inside a word, the name of a link is a word.
    ("Team IM: ann@example.com;", [("", "ann@example.com")]),
    ("Contact sip: ann@example.com;", [("", "ann@example.com")]),
    ("Contact\u00a0tel : ann@example.com;", [("", "ann@example.com")]),
    ("Team (x) IM: ann@example.com;", [("", "ann@example.com")]),
    ("Team-IM: ann@example.com;", [("", "ann@example.com")]),
    ("\u00c9quipe\u0301im: ann@example.com;", [("", "ann@example.com")]),
    ("Hotel: ann@example.com;, 2sms: bob@example.com;",
     [("", "ann@example.com"), ("", "bob@example.com")]),
    ("Messages: ann@example.com;, SMS list: bob@example.com;",
     [("", "ann@example.com"), ("", "bob@example.com")]),
    ("Team (see https:): ann@example.com;", [("", "ann@example.com")]),
    ('Contact "mailto": ann@example.com;', [("", "ann@example.com")]),
    ("Sales/EU: ann@example.com;, Dr. Lee/Team: bob@example.com;",
     [("", "ann@example.com"), ("", "bob@example.com")]),
    # Quotes around a group's name turn the rules about groups off.
    ('"data":,ann@example.com;', [("", "ann@example.com")]),
    ('"Team":,/ann@example.com;', [("", "/ann@example.com")]),
    ('"url=https": ann@example.com;', [("", "ann@example.com")]),
    ('"mailto (x)": ann%2B1@example.com;', [("", "ann%2B1@example.com")]),
    ('"site.example":8080/path/ann@example.com;',
     [("", "8080/path/ann@example.com")]),
    # Outside a group a % is an old but valid way to name a relay.
    ("user%fedora.example@relay.example, Ann <ann%2B1@example.com>",
     [("", "user%fedora.example@relay.example"),
      ("Ann", "ann%2B1@example.com")]),
    ("Team: bob@example.com;, ann%2B1@example.com",
     [("", "bob@example.com"), ("", "ann%2B1@example.com")]),
    # In a group a % alone, and one in quotes before the @, stay.
    ("Team: 100%@example.com, a%2g@example.com;",
     [("", "100%@example.com"), ("", "a%2g@example.com")]),
    ('Team: "ann%2B1"@example.com, "%2B" <bob@example.com>;',
     [("", "ann%2B1@example.com"), ("%2B", "bob@example.com")]),
    # A / that is in no link: X.400 gateways use it, and names of offices.
    ("a/b@example.com, /C=US/O=x/@gateway.example",
     [("", "a/b@example.com"), ("", "/C=US/O=x/@gateway.example")]),
    ("Team: bob@example.com, /ann@example.com;",
     [("", "bob@example.com"), ("", "/ann@example.com")]),
    ("ann.lee+a/b@example.com, a/site.example/b@example.com",
     [("", "ann.lee+a/b@example.com"), ("", "a/site.example/b@example.com")]),
    ("./a@example.com, a..b/c@example.com",
     [("", '"./a"@example.com'), ("", '"a..b/c"@example.com')]),
    # How Microsoft writes a guest.
    ("ann_example.com#EXT#@tenant.example",
     [("", "ann_example.com#EXT#@tenant.example")]),
    # In quotes before the @ it is no link, and in a quoted name neither.
    ('"//site.example/path/ann"@example.com, "www.site.example/"@x.example',
     [("", "//site.example/path/ann@example.com"),
      ("", "www.site.example/@x.example")]),
    ('"//site.example/@ann.example" <ann@example.com>',
     [("//site.example/@ann.example", "ann@example.com")]),
])
def test_what_is_no_link_is_accepted(typed, expected):
    for field, header in (("to", "To"), ("cc", "Cc"), ("reply_to", "Reply-To")):
        assert people(build(**{field: typed})[header]) == expected
    assert envelope(build(bcc=typed))[1] == [
        "first@y.example", *(address for _, address in expected)]


@pytest.mark.parametrize("typed, said, retyped, reached", [
    # The name in quotes, for each rule about the name and the colon.
    ("Team:, /ann@example.com;", QUOTE_THE_NAME, '"Team":, /ann@example.com;',
     "/ann@example.com"),
    ("my_sip:ann@example.com;", QUOTE_THE_NAME, '"my_sip":ann@example.com;',
     "ann@example.com"),
    ("sip (work): ann@example.com;", QUOTE_THE_NAME,
     '"sip (work)": ann@example.com;', "ann@example.com"),
    ("site.example:80/ann@example.com;", QUOTE_THE_NAME,
     '"site.example":80/ann@example.com;', "80/ann@example.com"),
    ("//ann:pw@example.com;", QUOTE_THE_NAME, '"//ann":pw@example.com;',
     "pw@example.com"),
    ("Contact sip:ann%2B1@example.com;", "the group's name in quotes",
     '"Contact sip":ann%2B1@example.com;', "ann%2B1@example.com"),
    # The address that the link stands for.
    ("Contact sip:ann%2B1@example.com;", "the address itself",
     "ann+1@example.com", "ann+1@example.com"),
    # The part before the @ in quotes: the same address, not another.
    *[(f"{local}@example.com", QUOTE_THE_START, f'"{local}"@example.com',
       f"{local}@example.com") for local in (
           "//site.example/path/ann", "site.example/path/ann",
           "www.site.example/", "//site.example/%2B", "site.example?to=ann",
           "stra\u00dfe.example/ann")],
    ("//a..b@example.com", QUOTE_THE_START, '"//a..b"@example.com',
     '"//a..b"@example.com'),
])
def test_the_advice_about_a_link_can_be_followed(typed, said, retyped, reached):
    assert said in refusal(to=typed)
    assert envelope(build(to=retyped))[1] == [reached]


def test_the_names_of_links_are_listed_in_one_place():
    """news and data are left out on purpose, and each other name is one."""
    from htmail.mail.links import LINKS
    assert sorted(LINKS) == [
        "acct", "callto", "cid", "facetime", "facetime-audio", "ftp", "http",
        "https", "im", "imap", "imaps", "jabber", "message", "mid", "mms",
        "nntp", "pres", "sip", "sips", "skype", "sms", "smtp", "smtps", "tel",
        "urn", "xmpp"]
    for name in LINKS:
        assert re.search(f"'{name}:' starts a link",
                         refusal(to=f"{name}: ann@example.com;"))
