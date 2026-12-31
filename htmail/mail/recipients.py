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
    address = local "@" domain

The header is written from what was read here, never from the typed text,
and the SMTP recipients are the header's own addresses. Passing the typed
text on let each of Python's three parsers read it in its own way, and they
lost, joined and invented recipients without a word. The members of a group
are written as a plain list, see _as_written.

A space is whatever str.isspace says, a no-break space included. Spaces may
stand between any two of these parts, but not around the @. In a name each
run of them becomes one ordinary space. A line break is one of the spaces
around the whole list, and refused anywhere in it.
"""
import re
import smtplib
import string
import unicodedata
from email.headerregistry import Address, Group
from email.message import EmailMessage
from email.parser import Parser
from email.policy import SMTP, default
from email.utils import getaddresses

# C0, DEL and C1: Unicode category Cc.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# The ASCII characters of an address: RFC 5322 atext, and what host names use.
ATEXT = frozenset(string.ascii_letters + string.digits + "!#$%&'*+-/=?^_`{|}~")
DOMAIN_TEXT = frozenset(string.ascii_letters + string.digits + "-_")
PRINTABLE = frozenset(map(chr, range(0x20, 0x7f)))
# A quoted string, where a backslash escapes, and <...>, which may hold one.
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
ANGLE = re.compile(r'<(?:[^">]|"(?:[^"\\]|\\.)*")*>')
# What nobody can see and Unicode still counts as a letter or a mark: its
# property Default_Ignorable_Code_Point, which Python has no table for.
UNSEEN = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u3164"
    "\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")
SHOWN = 60
# In quotes, or its semicolon would read as part of the sentence.
GROUP_EXAMPLE = '"Team: ann@example.com;"'
READ_BACK_FAILED = (
    "mail software would not read this list as it is typed; use simpler "
    "names, or the addresses alone, without quotes")


class MessageError(ValueError):
    pass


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

    Python writes the closing ; of a group as an encoded word where a line
    folds. Other mail programs do not find the end of the group then, and
    a reply to all loses or invents someone. Groups with no one in them,
    such as undisclosed-recipients:; are written if nothing else is typed.
    """
    return _people(entries) or entries


def _shown(text: str) -> str:
    # repr, so that an invisible character next to an address can be seen.
    return repr(text if len(text) <= SHOWN else text[:SHOWN - 3] + "...")


def _around(text: str, at: int) -> str:
    return _shown(text[max(0, at - SHOWN // 2):])


def _refuse_unreadable(text: str) -> None:
    control = CONTROL.search(text.replace("\t", " "))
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
    # Mail programs decode this form, so they would show another name than
    # the one typed. Looked for without backslashes, because in quotes =\?
    # stands for =? too.
    if "=?" in text.replace("\\", ""):
        raise MessageError(
            f"there is a =? in {_around(text, max(text.find('=?'), 0))}, "
            "which starts a name in its encoded form; type the name as "
            "plain text")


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
        depth = 0
        for at in range(start, len(text)):
            depth += {"(": 1, ")": -1}.get(text[at], 0)
            if depth == 0:
                return at + 1
    else:
        whole = (QUOTED if text[start] == '"' else ANGLE).match(text, start)
        if whole:
            return whole.end()
    raise MessageError(f"the {text[start]} at the start of "
                       f"{_shown(text[start:])} is never closed; close it or "
                       "remove it")


def _entries(text: str) -> list[Address | Group]:
    marks = [(char, at) for char, at, _ in _top_level(text) if char in ",:;"]
    entries, group, start = [], None, 0
    after_group = after_list = False
    for index, (char, at) in enumerate([*marks, ("", len(text))]):
        piece = text[start:at].strip()
        # Only a comma may follow the ; of a group. Any other ; ends the
        # list: taken for a comma it would hide a typing mistake, and
        # Python's parser drops whoever comes after it.
        if (after_group or after_list) and piece:
            raise MessageError(
                f"there is a semicolon before {_shown(text[start:].strip())}; "
                "separate addresses with commas, and put a name with a "
                "semicolon in it in quotes")
        if char == ":":
            group = (_group_name(piece, text[start:], marks[index + 1:]), [])
        elif piece:
            (entries if group is None else group[1]).append(_mailbox(piece))
        if char == ";" and group is not None:
            entries.append(Group(*group))
            group, after_group = None, True
        elif char == ";":
            after_list = True
        elif char == ",":
            after_group = False
        start = at + 1
    return entries


def _group_name(typed: str, rest: str,
                following: list[tuple[str, int]]) -> str:
    quoted = _unquoted(typed)
    name = _spaced(typed if quoted is None else quoted)
    if not name:
        raise MessageError(f"the colon in {_shown(rest.strip())} needs the "
                           "name of a group before it, as in "
                           f"{GROUP_EXAMPLE}")
    # In quotes too: "a@x.com": b@x.com; would go to b alone.
    if "@" in name:
        raise MessageError(
            f"the colon after {_shown(typed)} makes it a group's name, which "
            "cannot have an @ in it; if it is an address, separate addresses "
            "with commas")
    if next((char for char, _ in following if char != ","), "") != ";":
        raise MessageError(
            f"the colon after {_shown(typed)} starts a group, and no "
            f"semicolon ends it, as in {GROUP_EXAMPLE}; if it is not a "
            f"group, remove {_shown(typed + ':')} or put a name with a colon "
            "in it in quotes")
    return name


# --- one person ---

def _mailbox(entry: str) -> Address:
    spans = _top_level(entry)
    for char, start, end in spans:
        if char == "<":
            return _in_brackets(entry, start, end)
    quoted = _unquoted(entry)
    if quoted is not None:
        return _in_quotes(entry, quoted.strip())
    if spans and spans[-1][0] == "(" and spans[-1][2] == len(entry):
        start = spans[-1][1]
        address = entry[:start].strip()
        return _address(address, _name(entry, entry[start + 1:-1], address))
    return _address(entry)


def _in_brackets(entry: str, start: int, end: int) -> Address:
    typed, after = entry[:start].strip(), entry[end:].strip()
    address = entry[start + 1:end - 1].strip()
    if "@" in after:
        raise _several(entry)
    if after:
        raise MessageError(f"the <address> comes last; move {_shown(after)} "
                           "in front of it")
    if not address:
        raise MessageError(f"{_shown(entry)} has nothing between < and >; "
                           "put an address there")
    quoted = _unquoted(typed)
    # Quotes around all of a name say that it is one, whatever is in it.
    return _address(address, _name(entry, typed, address) if quoted is None
                    else _spaced(quoted))


def _in_quotes(entry: str, content: str) -> Address:
    if _parts(content) or "@" not in content:
        return _address(content)
    if content.count("@") > 1:
        raise MessageError(
            f"{_shown(entry)} has more than one address in one pair of "
            "quotes; take the quotes away and separate addresses with commas")
    raise MessageError(
        f"{_shown(entry)} has more than an address in quotes; only the name "
        'goes in quotes, as in "Ann" <ann@example.com>')


def _name(entry: str, typed: str, address: str) -> str:
    """A name that is not in quotes. An @ in it may be a second recipient,
    unless the name is the address again."""
    name = _spaced(typed)
    if "@" in name and not _same_address(name, address):
        raise _several(entry)
    return name


def _same_address(name: str, address: str) -> bool:
    if len(name) > 1 and name[0] == name[-1] and name[0] in "'\"":
        name = name[1:-1]
    # bytes.lower changes ASCII letters only. casefold and lower make one
    # address of some that are two, such as strasse.de and its spelling
    # with a sharp s.
    return name.encode().lower() == address.encode().lower()


def _spaced(name: str) -> str:
    return " ".join(name.split())


def _unquoted(text: str) -> str | None:
    """What the quotes hold, if all of text is one quoted string."""
    whole = QUOTED.fullmatch(text)
    return re.sub(r"\\(.)", r"\1", whole[1]) if whole else None


# --- one address ---

def _address(text: str, name: str = "") -> Address:
    parts = _parts(text)
    if parts is None:
        raise _not_an_address(text)
    address = Address(name, *parts)
    # Address writes quotes around a local part only for the characters in
    # it. An empty one and one with stray dots need them too.
    if (text[0] == '"' and "" in parts[0].split(".")
            and address.addr_spec[0] != '"'):
        raise MessageError(f"{_shown(text)} would lose its quotes on the "
                           "way; try the address without the quotes")
    # Python's getaddresses finds no address in a header with one of these.
    if "[" in parts[0]:
        raise MessageError(f"there is a [ in {_shown(text)}, which mail "
                           "software misreads; use an address without it")
    unseen = UNSEEN.search(text)
    if unseen:
        raise MessageError(
            f"there is an invisible character, U+{ord(unseen[0]):04X} in "
            f"Unicode, in {_shown(text)}; remove it")
    return address


def _parts(text: str) -> tuple[str, str] | None:
    """The local part, out of its quotes, and the domain, if text is
    exactly one address. Stray dots in the local part are kept: some old
    addresses have them, and the mail server decides."""
    quoted = QUOTED.match(text)
    end = quoted.end() if quoted else text.find("@")
    if end < 1 or text[end:end + 1] != "@":
        return None
    local, domain = text[:end], text[end + 1:]
    if quoted:
        local = _unquoted(local)
    if not _made_of(local, PRINTABLE if quoted else ATEXT | {"."}):
        return None
    if not all(label and _made_of(label, DOMAIN_TEXT)
               for label in domain.split(".")):
        return None
    return local, domain


def _made_of(text: str, ascii_allowed: frozenset) -> bool:
    """Whether text has only these ASCII characters, and beyond ASCII only
    letters, marks and numbers. That leaves out spaces, signs and every
    invisible character but those in UNSEEN."""
    return all(char in ascii_allowed if char.isascii()
               else unicodedata.category(char)[0] in "LMN" for char in text)


def _several(entry: str) -> MessageError:
    return MessageError(
        f"{_shown(entry)} has more than one @ in it; for several people, "
        'separate addresses with commas; for one, write "name" <address>')


def _not_an_address(text: str) -> MessageError:
    shown = _shown(text)
    if "@[" in text:
        return MessageError(f"{shown} uses a domain literal; use a domain "
                            "name")
    if text.count("@") > 1:
        return _several(text)
    if "@" not in text:
        return MessageError(
            f"{shown} has no email address; a name with a comma or a "
            'semicolon in it needs quotes, as in "Doe, John" '
            "<john@example.com>")
    if _parts(text.split()[-1]):
        return MessageError(
            f"{shown} has text before the address; put the address in angle "
            "brackets, as in Bob Smith <bob@example.com>")
    return MessageError(
        f"{shown} is not one email address; write it as ann@example.com or "
        "Ann <ann@example.com>")


# --- the last guard ---

def _check_read_back(entries: list[Address | Group], header: str) -> None:
    """Refuse a list that Python would write or read as other addresses.

    It is here for the faults of Python's own writing and parsing, which
    differ between versions. One is known: an empty group whose name is not
    ASCII becomes one encoded word, its colon and semicolon included, where
    a long header is folded, and that reads as an address.
    """
    if not entries:
        return
    expected = [address.addr_spec for address in _people(entries)]
    # A non-ASCII address is only ever sent with utf8 on, see
    # needs_smtputf8. Any other list is sent either way, because another
    # field can turn utf8 on for the whole message.
    modes = (False, True) if "".join(expected).isascii() else (True,)
    try:
        same = (all(found == expected for utf8 in modes
                    for found in _as_read(entries, header, utf8))
                and all(smtplib.quoteaddr(address) == f"<{address}>"
                        for address in expected))
    except Exception:  # noqa: BLE001 - a bug in the parser raises anything
        same = False
    if not same:
        raise MessageError(READ_BACK_FAILED)


def _as_read(entries: list[Address | Group], header: str,
             utf8: bool) -> list[list[str]]:
    """The addresses that each reader finds in the header, once it is
    written the way wire_bytes writes it.

    The modern parser repairs a header while it reads it, so what it gives
    back is no proof of what others find. getaddresses therefore reads the
    raw value too, on one line and with nothing decoded.
    """
    probe = EmailMessage()
    probe[header] = entries
    raw = probe.as_bytes(policy=SMTP.clone(utf8=utf8)).decode("utf-8")
    read = Parser(policy=default).parsestr(raw)[header]
    unfolded = re.sub(r"[\r\n]", "", Parser().parsestr(raw)[header])
    # getaddresses gives an empty address for a group with no one in it.
    return [[address.addr_spec for address in read.addresses],
            *([address for _, address in getaddresses([value]) if address]
              for value in (str(read), unfolded))]
