"""Links that were pasted into a list of recipients.

A link that ends in a semicolon, such as mailto:ann%2Bnews@example.com;, has
the form of a group, and what follows its colon is often no address, or not
the one that the link stands for. No list of the names of links is ever
complete, so what follows the colon counts as well. All of this is only
looked at if the group's name is not in quotes: they say that it is one.

A link without its scheme, site.example/path/ann@example.com, needs no group
and is refused with the other rules for an address, see addresses.
"""
import re
import string

from htmail.mail.addresses import (
    Mailbox,
    MessageError,
    made_of,
    shown,
    starts_a_link,
)

# What starts a link and could also be typed as the name of a group. Most of
# these stand before an address or a number. "news" and "data" are left out
# on purpose, because they are likely names for a group.
LINKS = frozenset({"http", "https", "ftp", "sip", "sips", "xmpp", "im",
                   "acct", "pres", "cid", "mid", "smtp", "smtps", "imap",
                   "imaps", "skype", "callto", "facetime", "facetime-audio",
                   "tel", "sms", "mms", "jabber", "nntp", "urn", "message"})
# Also at the end of a longer word or name: "Contact mailto:ann@example.com;".
MAILTO = "mailto"
# The ASCII characters in the name of a link: RFC 3986 3.1.
SCHEME = frozenset(string.ascii_letters + string.digits + "+-.")
# What no group has right after its colon, and a link may: a path, a query,
# the text of a data link, or a port as in site.example:8080/path.
SIGN = re.compile(r"[/?,]|[0-9]+/")
# How a link writes a character that cannot stand in it.
CODE = re.compile("%[0-9A-Fa-f]{2}")


def refuse_link(typed: str, bare: str, after: str) -> None:
    """Refuse a group that is a link. typed is its name, bare the same
    without its comments, and after the text behind its colon."""
    word = _last_word(bare)
    before = bare[:len(bare) - len(word)]
    sign = SIGN.match(after.lstrip())
    if bare.lower().endswith(MAILTO):
        found = f"{shown(bare[-len(MAILTO):] + ':')} starts a link"
    # After a space it is an ordinary word, as in "Team IM".
    elif word.lower() in LINKS and not before[-1:].isspace():
        found = f"{shown(word + ':')} starts a link"
    elif sign:
        what = sign[0] if len(sign[0]) == 1 else "port and a /"
        found = f"there is a {what} after {shown(typed + ':')}, as in a link"
    # //ann:secret@site.example, with a colon that is not the scheme's.
    elif starts_a_link(bare):
        found = f"{shown(typed + ':')} looks like the start of a link"
    else:
        return
    raise MessageError(
        f"{found}; type the address alone, as in ann@example.com, or put "
        "quotes around the name of a group")


def _last_word(name: str) -> str:
    """The letters, digits, + - and . at the end of name."""
    start = len(name)
    while start and made_of(name[start - 1], SCHEME):
        start -= 1
    return name[start:]


def refuse_code(member: Mailbox) -> None:
    """Refuse a member of a group with a character as a link writes it.

    ann%2B1@example.com stands for ann+1@example.com in a link and is another
    address in a list. It is only refused in a group, since
    user%host@relay.example is an old but valid form of address.
    """
    code = CODE.search(member.username)
    if code and not member.typed.startswith('"'):
        raise MessageError(
            f"there is a {code[0]} in {shown(member.typed)}, as a link "
            "writes a character; type the address itself, or put the "
            "group's name in quotes if the address is meant like that")
