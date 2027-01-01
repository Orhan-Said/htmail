"""The people a typed list such as `Ann <ann@x.com>, bob@x.com` names.

A small set of clear forms is read here, and everything else is refused with
a sentence that says what to change:

    list    = entry *("," entry)     blank entries are skipped, and so is
                                     a ";" after the last entry
    entry   = mailbox / group
    group   = name ":" [mailbox *("," mailbox)] ";"
    mailbox = address
            / "<" address ">"
            / name "<" address ">"
            / address "(" name ")"
            / DQUOTE address DQUOTE
    address = see htmail.mail.addresses

The header is written from what was read here, never from the typed text,
and the SMTP recipients are the header's own addresses. Passing the typed
text on let each of Python's three parsers read it in its own way, and they
lost, joined and invented recipients without a word. The members of a group
are written as a plain list, see _as_written.

A space is whatever str.isspace says, a no-break space included. Spaces may
stand between any two of these parts, but not around the @. In a name each
run of them becomes one ordinary space. A line break is one of the spaces
around the whole list, and refused anywhere in it.

In quotes and in (...) a backslash and the character after it belong
together. Leaving it out, as the escape it would be, is right for a name but
can make another address. So in quotes around a whole address a backslash is
refused, and in quotes before the @ it may only stand in front of a quote or
another backslash, where it is needed.
"""
import re
import smtplib
from email.errors import NonASCIILocalPartDefect
from email.headerregistry import Address, Group
from email.message import EmailMessage
from email.parser import Parser
from email.policy import default
from email.utils import getaddresses

from htmail.mail.address_header import AddressPolicy
from htmail.mail.addresses import (
    MAX_ADDRESS,
    QUOTED,
    SHOWN,
    MessageError,
    mailbox,
    several,
    shown,
    split,
    unescaped,
    unquoted,
)
from htmail.mail.links import refuse_code, refuse_link

# C0, DEL and C1: Unicode category Cc.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# In a list Unicode's line and paragraph separators are line breaks too.
UNREADABLE = re.compile(CONTROL.pattern + "|[\u2028\u2029]")
# These can turn the text after them around, so that the message details show
# an address backwards. U+200E, U+200F and U+061C cannot, and people who write
# from right to left use them.
TURNING = re.compile("[\u202a-\u202e\u2066-\u2069]")
# The start of a name in its encoded form. In quotes =\? stands for it too.
ENCODED_NAME = re.compile(r"=\\?\?")
# <...>, which may hold a quoted string.
ANGLE = re.compile(r'<(?:[^">]|"(?:[^"\\]|\\.)*")*>')
# RFC 5322 2.1.1, in bytes and without the line break.
MAX_LINE = 998
# In quotes, or its semicolon would read as part of the sentence.
GROUP_EXAMPLE = '"Team: ann@example.com;"'
READ_BACK_FAILED = (
    "mail software would not read this list as it is typed; use simpler "
    "names, or the addresses alone, without quotes")


def parse_recipients(text: str, field: str,
                     header: str) -> list[Address | Group]:
    """The people that text names, as that header is to list them.

    An empty list if it names nobody, a MessageError that starts with field
    if it is not clear whom it names.
    """
    # Scripts pass a line of text together with its line break.
    text = text.strip()
    try:
        _refuse_unreadable(text)
        written = _as_written(_entries(text))
        _check_read_back(written, header)
    except MessageError as exc:
        raise MessageError(f"{field}: {exc}") from None
    return written


def _people(entries: list[Address | Group]) -> list[Address]:
    return [address for entry in entries
            for address in getattr(entry, "addresses", (entry,))]


def _as_written(entries: list[Address | Group]) -> list[Address | Group]:
    """The members of the groups as a plain list, without the groups' names.

    Many mail programs show or answer a group wrongly, and a reply to all
    then loses or invents someone. Groups with nobody in them, such as
    undisclosed-recipients:; are written if nothing else is typed. Their
    names have to be ASCII: a header has no form for any other that all
    programs read, and Python's own makes one name of several groups.
    """
    people = _people(entries)
    if people:
        return people
    for group in entries:
        if not (group.display_name.isascii()
                and group.display_name.isprintable()):
            raise MessageError(
                f"the group {shown(group.display_name)} has nobody in it, so "
                "its name is all that is sent; use only ASCII characters in "
                'it, as in "undisclosed-recipients:;"')
    return entries


def _around(text: str, at: int) -> str:
    return shown(text[max(0, at - SHOWN // 2):])


def _refuse_unreadable(text: str) -> None:
    control = UNREADABLE.search(text.replace("\t", " "))
    if control:
        raise MessageError(
            "there is a line break or another control character in "
            f"{_around(text, control.start())}; remove it")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise MessageError(
            "there is a character that cannot be sent in "
            f"{_around(text, exc.start)}; remove it") from None
    turning = TURNING.search(text)
    if turning:
        raise MessageError(
            f"there is an invisible character, U+{ord(turning[0]):04X} in "
            "Unicode, that changes the direction of text, in "
            f"{_around(text, turning.start())}; remove it")
    # Mail programs decode =?utf-8?...?=, so they would show another name than
    # the one typed.
    encoded = ENCODED_NAME.search(text)
    if encoded:
        raise MessageError(
            f"there is a {encoded[0]} in {_around(text, encoded.start())}, "
            "which mail software can take for the start of an encoded name; "
            "type a name as plain text without it, or use an address without "
            "it")


# --- the list ---

def _top_level(text: str) -> list[tuple[str, int, int]]:
    """What counts at the top level, as (character, start, end): each , : ;
    and each whole quoted string, (...) and <...>. Inside those three
    nothing else counts."""
    found, at = [], 0
    while at < len(text):
        char, end = text[at], at + 1
        if char in '"(<':
            end = _closed_at(text, at)
        elif char in ")>":
            raise MessageError(
                f"the {char} in {_around(text, at)} closes nothing; remove "
                "it, or put the name it belongs to in quotes")
        if char in ',:;"(<':
            found.append((char, at, end))
        at = end
    return found


def _closed_at(text: str, start: int) -> int:
    """Where the quoted string, (...) or <...> that opens at start ends."""
    if text[start] == "(":
        depth, at = 0, start
        while at < len(text):
            depth += {"(": 1, ")": -1}.get(text[at], 0)
            at += 2 if text[at] == "\\" else 1
            if depth == 0:
                return at
    else:
        whole = (QUOTED if text[start] == '"' else ANGLE).match(text, start)
        if whole:
            return whole.end()
    raise MessageError(f"the {text[start]} at the start of "
                       f"{shown(text[start:])} is never closed; close it or "
                       "remove it")


def _entries(text: str) -> list[Address | Group]:
    marks = [(char, at) for char, at, _ in _top_level(text) if char in ",:;"]
    entries, group, start = [], None, 0
    in_quotes = after_group = after_list = False
    for index, (char, at) in enumerate([*marks, ("", len(text))]):
        piece = text[start:at].strip()
        # Only a comma may follow the ; of a group. Any other ; ends the
        # list: taken for a comma it would hide a typing mistake, and
        # Python's parser drops whoever comes after it.
        if (after_group or after_list) and piece:
            raise MessageError(
                f"there is a semicolon before {shown(text[start:].strip())}; "
                "separate addresses with commas, and put a name with a "
                "semicolon in it in quotes")
        if char == ":":
            group = (_group_name(piece, text[at + 1:], marks[index + 1:]), [])
            in_quotes = unquoted(piece) is not None
        elif piece:
            person = _person(piece)
            if group is not None and not in_quotes:
                refuse_code(person)
            (entries if group is None else group[1]).append(person)
        if char == ";" and group is not None:
            entries.append(Group(*group))
            group, after_group = None, True
        elif char == ";":
            after_list = True
        elif char == ",":
            after_group = False
        start = at + 1
    return entries


def _group_name(typed: str, after: str,
                following: list[tuple[str, int]]) -> str:
    """The name of a group, checked. after is the text behind its colon."""
    quoted = unquoted(typed)
    name = _spaced(typed if quoted is None else quoted)
    if not name:
        raise MessageError(f"the colon in {shown(':' + after)} needs the "
                           "name of a group before it, as in "
                           f"{GROUP_EXAMPLE}")
    if quoted is None:
        refuse_link(typed, _without_comments(typed), after)
    # In quotes too: "a@x.com": b@x.com; would go to b alone.
    if "@" in name:
        raise MessageError(
            f"the colon after {shown(typed)} makes it a group's name, which "
            "cannot have an @ in it; if it is an address, separate addresses "
            "with commas")
    if next((char for char, _ in following if char != ","), "") != ";":
        raise MessageError(
            f"the colon after {shown(typed)} starts a group, and no "
            f"semicolon ends it, as in {GROUP_EXAMPLE}; if it is not a "
            f"group, remove {shown(typed + ':')} or put a name with a colon "
            "in it in quotes")
    return name


def _without_comments(text: str) -> str:
    for char, start, end in reversed(_top_level(text)):
        if char == "(":
            text = text[:start] + text[end:]
    return text.strip()


# --- one person ---

def _person(entry: str) -> Address:
    spans = _top_level(entry)
    for char, start, end in spans:
        if char == "<":
            return _in_brackets(entry, start, end)
    if QUOTED.fullmatch(entry):
        return _in_quotes(entry, entry[1:-1].strip())
    if spans and spans[-1][0] == "(" and spans[-1][2] == len(entry):
        return _with_comment(entry, spans[-1][1])
    return mailbox(entry)


def _in_brackets(entry: str, start: int, end: int) -> Address:
    typed, after = entry[:start].strip(), entry[end:].strip()
    address = entry[start + 1:end - 1].strip()
    if "@" in after:
        raise _address_after(entry, entry[start:end], after)
    if after:
        raise MessageError(f"the <address> comes last; move {shown(after)} "
                           "in front of it")
    if not address:
        raise MessageError(f"{shown(entry)} has nothing between < and >; "
                           "put an address there")
    quoted = unquoted(typed)
    # Quotes around all of a name say that it is one, whatever is in it.
    if quoted is not None:
        same = _same_address(_without_quotes(quoted.strip()), address)
        return mailbox(address, "" if same else _spaced(quoted))
    return _named(entry, typed, address)


def _address_after(entry: str, brackets: str, after: str) -> MessageError:
    """What is wrong with an @ that stands after the first <...>."""
    if entry.count("@") > 1:
        return several(entry)
    inner = after[1:-1].strip() if ANGLE.fullmatch(after) else after
    if split(inner):
        mailbox(inner)      # or the advice would move a bad address
        return MessageError(
            f"the address in {shown(entry)} goes between < and >, and the "
            "name in front of them, as in Ann <ann@example.com>")
    return MessageError(
        f"{shown(brackets)} in {shown(entry)} holds no email address; put "
        "the address there and the name in front, as in "
        "Ann <ann@example.com>")


def _with_comment(entry: str, start: int) -> Address:
    """An address and its owner's name in (...) after it."""
    address = entry[:start].strip()
    typed = unescaped(entry[start + 1:-1]).strip()
    if "@" in typed and "@" not in address:
        raise MessageError(f"the address in {shown(entry)} is in round "
                           "brackets; use < and > instead, as in "
                           "Ann <ann@example.com>")
    if not address:
        raise MessageError(f"{shown(entry)} is only text in brackets, with "
                           "no email address; remove it, or put the address "
                           "in front of it")
    return _named(entry, typed, address)


def _in_quotes(entry: str, content: str) -> Address:
    if "@" in content and "\\" in content:
        raise MessageError(
            f"there is a backslash in the quotes around {shown(content)}; "
            "take these outer quotes away, and each backslash in front of a "
            "quote")
    several_typed = content.count("@") > 1
    apart = "<>(),;" if several_typed else "<>()"
    # One word is an address, mistyped or not, and mailbox says how.
    if (split(content) or "@" not in content
            or not any(c.isspace() or c in apart for c in content)):
        return mailbox(content)
    if several_typed:
        raise MessageError(
            f"{shown(entry)} has more than one address in one pair of "
            "quotes; take the quotes away and separate addresses with commas")
    raise MessageError(
        f"{shown(entry)} has more than an address in quotes; only the name "
        'goes in quotes, as in "Ann" <ann@example.com>')


def _named(entry: str, typed: str, address: str) -> Address:
    """An address with a name that is not in quotes. An @ in the name may be
    a second recipient, unless the name is the address again. That says
    nothing, and with its spaces collapsed it could be another address, so
    it is left out here and in quotes."""
    name = _without_quotes(typed)
    same = _same_address(name, address)
    person = mailbox(address, "" if same else _spaced(typed))
    if same or "@" not in typed:
        return person
    if (_spaced(name).lower() == _spaced(address).lower()
            and len(name) <= MAX_ADDRESS):
        quoted = re.sub(r'(["\\])', r"\\\1", name)
        raise MessageError(
            f"the name {shown(name)} and the address {shown(address)} "
            "differ; if this is one person, write "
            f'"{quoted}" <{address}>')
    raise several(entry)


def _without_quotes(name: str) -> str:
    """name without one pair of quotes around it. Some mail programs put an
    address that is a name in single quotes."""
    in_quotes = len(name) > 1 and name[0] == name[-1] and name[0] in "'\""
    return name[1:-1] if in_quotes else name


def _same_address(name: str, address: str) -> bool:
    """Whether the name is the address to the letter. Only the domain may
    differ, in the case of its ASCII letters. Beyond ASCII that would make
    one domain of some that are two, such as strasse.de and its spelling
    with a sharp s, and so bytes.lower and not str.lower."""
    (local, _, domain), (same, _, other) = (
        text.rpartition("@") for text in (name, address))
    return (local == same
            and domain.encode().lower() == other.encode().lower())


def _spaced(name: str) -> str:
    return " ".join(name.split())


# --- the last guard ---

def _check_read_back(entries: list[Address | Group], header: str) -> None:
    """Refuse a list that would reach a mail program as another one.

    The rules above are meant to leave nothing for this. It is here because
    a header is read by software that nobody here has seen, and a list that
    Python's readers disagree about is one that others may misread as well.
    """
    if not entries:
        return
    # A non-ASCII address is only ever sent with utf8 on, see
    # needs_smtputf8. Any other list is sent either way, because another
    # field can turn utf8 on for the whole message.
    ascii_only = all(p.addr_spec.isascii() for p in _people(entries))
    for utf8 in (False, True) if ascii_only else (True,):
        try:
            message = EmailMessage()
            message[header] = entries
            sent = message.as_bytes(
                policy=AddressPolicy(utf8=utf8, linesep="\r\n")).decode()
            same = _reads_the_same(entries, header, sent,
                                   str(message[header]))
        except Exception:  # noqa: BLE001 - a bug in the parser raises anything
            raise MessageError(READ_BACK_FAILED) from None
        for line in sent.split("\r\n"):
            if len(line.encode()) > MAX_LINE:
                raise MessageError(
                    f"there is a name in {shown(line.strip())} that is too "
                    "long for one line of an email; use a shorter one")
        if not same:
            raise MessageError(READ_BACK_FAILED)


def _reads_the_same(entries: list[Address | Group], header: str, sent: str,
                    displayed: str) -> bool:
    """Whether each reader finds these people, and the groups with nobody in
    them, in the header as it is sent.

    The modern parser repairs a header while it reads it, so what it finds
    is no proof of what others find. Its defects are looked at too, and
    getaddresses reads the raw value, with nothing decoded, both with its
    line breaks and on one line. It also reads the text that the user is
    shown.
    """
    people = _people(entries)
    read = Parser(policy=default).parsestr(sent)[header]
    raw = Parser().parsestr(sent)[header]
    unfolded = re.sub(r"[\r\n]", "", raw)
    addresses = [address.addr_spec for address in people]
    # Compared in parts: the parser's own addr_spec drops the quotes that
    # stray dots need.
    return ([(a.username, a.domain) for a in read.addresses]
            == [(a.username, a.domain) for a in people]
            and [group.display_name for group in read.groups
                 if group.display_name is not None]
            == [entry.display_name for entry in entries
                if isinstance(entry, Group)]
            and all(isinstance(defect, NonASCIILocalPartDefect)
                    for defect in read.defects)
            # getaddresses gives an empty address for an empty group.
            and all([found for _, found in getaddresses([text]) if found]
                    == addresses for text in (displayed, raw, unfolded))
            and all(smtplib.quoteaddr(address) == f"<{address}>"
                    for address in addresses))
