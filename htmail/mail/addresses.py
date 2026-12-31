r"""One address, such as ann@example.com or "Ann Lee"@example.com.

    address = local "@" domain
    local   = 1*(atext / ".") / quoted string of printable characters
    domain  = label *("." label)

Beyond ASCII a local part and a label may hold letters, marks and numbers.
In a quoted local part a backslash may only stand in front of a quote or
another backslash. RFC 5322 allows it in front of anything and leaves it
out, but whoever types "DOMAIN\bob"@example.com does not mean
DOMAINbob@example.com.

A local part that starts like a link, //site.example/ann@example.com, has to
be in quotes too, or the address is refused.
"""
import re
import string
import unicodedata
from email.headerregistry import Address

# The ASCII characters of an address: RFC 5322 atext, and what host names
# use. The _ is in no public domain, but hosts in a private network have it.
ATEXT = frozenset(string.ascii_letters + string.digits + "!#$%&'*+-/=?^_`{|}~")
DOMAIN_TEXT = frozenset(string.ascii_letters + string.digits + "-_")
PRINTABLE = frozenset(map(chr, range(0x20, 0x7f)))
# A quoted string, where a backslash escapes the character after it.
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
# What nobody can see and Unicode still counts as a letter or a mark: its
# property Default_Ignorable_Code_Point, which Python has no table for.
UNSEEN = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u3164"
    "\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")
# RFC 5321 4.5.3.1 and RFC 1035, in bytes, a label in characters. There is
# no limit of 64 for the local part, on purpose: the reply addresses of
# websites are longer, and the same section asks for no needless limits.
MAX_ADDRESS = 254
MAX_DOMAIN = 253
MAX_LABEL = 63
SHOWN = 60


class MessageError(ValueError):
    pass


class Mailbox(Address):
    """An address that keeps the quotes which stray dots need.

    Python's Address writes quotes for some characters only, so "a..b"@x.com
    came out as a..b@x.com, which is not valid in a header. typed is the
    address as it stands in the list.
    """

    def __init__(self, name: str, local: str, domain: str, typed: str):
        super().__init__(name, local, domain)
        self.typed = typed

    @property
    def addr_spec(self) -> str:
        written = super().addr_spec
        if written[0] != '"' and "" in self.username.split("."):
            return f'"{self.username}"@{self.domain}'
        return written


def shown(text: str) -> str:
    """text in quotes and cut, with a code such as \\u200b in place of each
    character that nobody can see. repr does that for all but the UNSEEN,
    which it takes for letters."""
    return UNSEEN.sub(
        lambda char: char[0].encode("unicode_escape").decode("ascii"),
        repr(_cut(text)))


def _cut(text: str) -> str:
    return text if len(text) <= SHOWN else text[:SHOWN - 3] + "..."


def unescaped(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def unquoted(text: str) -> str | None:
    """What the quotes hold, if all of text is one quoted string."""
    whole = QUOTED.fullmatch(text)
    return unescaped(whole[1]) if whole else None


def mailbox(text: str, name: str = "") -> Mailbox:
    """The address in text, or a MessageError that says what is wrong."""
    parts = split(text)
    if parts is None:
        raise _not_an_address(text)
    address = Mailbox(name, *parts, text)
    # First, because the other messages show the address.
    unseen = UNSEEN.search(text)
    if unseen:
        raise MessageError(
            f"there is an invisible character, U+{ord(unseen[0]):04X} in "
            f"Unicode, in {shown(text)}; remove it")
    _check_escapes(text)
    _check_local_part(text, parts[0])
    _check_domain(text, parts[1])
    size = len(address.addr_spec.encode())
    if size > MAX_ADDRESS:
        raise MessageError(f"the address {shown(text)} is {size} bytes long, "
                           f"over the {MAX_ADDRESS} that mail allows")
    return address


def split(text: str) -> tuple[str, str] | None:
    """The local part, out of its quotes, and the domain, if text has the
    form of one address. Stray dots in the local part are kept: some old
    addresses have them, and the mail server decides."""
    quoted = QUOTED.match(text)
    end = quoted.end() if quoted else text.find("@")
    if end < 1 or text[end:end + 1] != "@":
        return None
    local, domain = text[:end], text[end + 1:]
    if quoted:
        local = unescaped(quoted[1])
    if not made_of(local, PRINTABLE if quoted else ATEXT | {"."}):
        return None
    if not all(label and made_of(label, DOMAIN_TEXT)
               for label in domain.split(".")):
        return None
    return local, domain


def made_of(text: str, ascii_allowed: frozenset) -> bool:
    """Whether text has only these ASCII characters, and beyond ASCII only
    letters, marks and numbers. That leaves out spaces, signs and every
    invisible character but those in UNSEEN."""
    return all(char in ascii_allowed if char.isascii()
               else unicodedata.category(char)[0] in "LMN" for char in text)


def _check_escapes(text: str) -> None:
    quoted = QUOTED.match(text)
    for escaped in re.findall(r"\\(.)", quoted[1] if quoted else ""):
        if escaped not in '"\\':
            # Not shown with repr, which would type each backslash twice.
            raise MessageError(
                f"there is a backslash in front of {shown(escaped)} in "
                f"{_cut(text)}; type it twice if it is part of the address, "
                "or remove it")


def _check_local_part(text: str, local: str) -> None:
    if not local:
        raise _nothing_before_the_at(text)
    if not local.strip("."):
        raise MessageError(f"there are only dots before the @ in "
                           f"{shown(text)}; write the whole address")
    # Python's getaddresses finds no address in a header with one of these.
    if "[" in local:
        raise MessageError(f"there is a [ in {shown(text)}, which mail "
                           "software misreads; use an address without it")
    if text[0] != '"' and _starts_a_link(local):
        raise MessageError(
            f"{shown(text)} looks like a link; type the address alone, as in "
            "ann@example.com, or put the part before the @ in quotes if the "
            "address is meant like that")


def _starts_a_link(local: str) -> bool:
    """Whether it starts with // or a host name and what follows one in a
    link. One label alone is no host here, because a/b@example.com and the
    /C=US/O=x/@gateway.example of X.400 are addresses."""
    host = re.split("[/?]", local, maxsplit=1)[0]
    labels = host.split(".")
    return local.startswith("//") or (
        host != local and len(labels) > 1
        and all(label and made_of(label, DOMAIN_TEXT) for label in labels))


def _check_domain(text: str, domain: str) -> None:
    """The rules that hold for every domain, in any script.

    There is no full check of an international name on purpose. Python's own
    follows the rules of 2003 and refuses scripts that are in use today.
    """
    for label in domain.split("."):
        if label[0] == "-" or label[-1] == "-":
            raise MessageError(
                f"a part of the domain in {shown(text)} starts or ends with "
                "a hyphen, which no domain does; check the address")
        if unicodedata.category(label[0])[0] == "M":
            raise MessageError(
                f"a part of the domain in {shown(text)} starts with "
                f"U+{ord(label[0]):04X}, a mark that needs a letter before "
                "it; remove it")
        if len(label) > MAX_LABEL:
            raise MessageError(
                f"a part of the domain in {shown(text)} is {len(label)} "
                f"characters, over the {MAX_LABEL} limit")
    size = len(domain.encode())
    if size > MAX_DOMAIN:
        raise MessageError(f"{shown(text)} has a domain of {size} bytes, "
                           f"over the {MAX_DOMAIN} limit")


def several(entry: str) -> MessageError:
    return MessageError(
        f"{shown(entry)} has more than one @ in it; for several people, "
        'separate addresses with commas; for one, write "name" <address>')


def _nothing_before_the_at(text: str) -> MessageError:
    return MessageError(f"there is nothing before the @ in {shown(text)}; "
                        "write the whole address")


def _not_an_address(text: str) -> MessageError:
    said = shown(text)
    if "@[" in text:
        return MessageError(f"{said} uses a domain literal; use a domain "
                            "name")
    if text.count("@") > 1:
        return several(text)
    if "@" not in text:
        return MessageError(
            f"{said} has no email address; a name with a comma or a "
            'semicolon in it needs quotes, as in "Doe, John" '
            "<john@example.com>")
    if text[0] == "@":
        return _nothing_before_the_at(text)
    last = text.split()[-1]
    if split(last):
        mailbox(last)       # or the advice would move a bad address
        return MessageError(
            f"{said} has text before the address; put the address in angle "
            "brackets, as in Bob Smith <bob@example.com>")
    return MessageError(
        f"{said} is not one email address; write it as ann@example.com or "
        "Ann <ann@example.com>")
