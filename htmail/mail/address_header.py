"""To, Cc and Reply-To as they are sent.

Python's own folding damages names and differs between its versions: 3.12
joins two encoded words, or breaks one in the middle, where a long name is
folded, and 3.15 encodes the semicolon of a group. These headers are
therefore written here, in the same bytes on every version:

- A header is a row of words with one space between any two of them. A word
  that does not fit on a line of 76 bytes starts a new one, so a line is
  longer only if one word is.
- A name in ASCII is written the way Python's Address quotes it. Without
  quotes it may be folded at its spaces. In quotes it is one word, the name
  of a group too: Python's own getaddresses, for one, stops at a line break
  between quotes and then finds nobody in the header.
- An address is one word.
- Any other name is written in base64 words of at most 45 bytes each (RFC
  2047), all of it, and never with a character in two of them. In a message
  that needs SMTPUTF8 it is written like a name in ASCII.
"""
import base64
from email.headerregistry import Address, Group
from email.policy import EmailPolicy

HEADERS = frozenset({"to", "cc", "bcc", "reply-to"})
# RFC 2047 allows 76 characters for a line with an encoded word in it, and
# 75 for the word. 45 bytes are 60 characters of base64, and =?utf-8?b?...?=
# adds 12, so a word fits on the line of any header with a short name.
LINE = 76
ENCODED = 45


def address_header(name: str, entries: list[Address | Group],
                   utf8: bool) -> str:
    """The lines of a header that lists these people, with their CRLFs."""
    lines = [f"{name}:"]
    for index, entry in enumerate(entries, start=1):
        words = _words(entry, utf8)
        if index < len(entries):
            words[-1] += ","
        for word in words:
            if len(f"{lines[-1]} {word}".encode()) > LINE:
                lines.append("")
            lines[-1] += f" {word}"
    return "\r\n".join([*lines, ""])


def _words(entry: Address | Group, utf8: bool) -> list[str]:
    if isinstance(entry, Group):
        return _at_spaces(str(entry))
    if not entry.display_name:
        return [entry.addr_spec]
    address = f"<{entry.addr_spec}>"
    if utf8 or entry.display_name.isascii():
        name = _at_spaces(str(entry).removesuffix(f" {address}"))
    else:
        name = _encoded(entry.display_name)
    return [*name, address]


def _at_spaces(name: str) -> list[str]:
    return [name] if name.startswith('"') else name.split(" ")


def _encoded(name: str) -> list[str]:
    pieces = [b""]
    for char in name:
        encoded = char.encode()
        if len(pieces[-1] + encoded) > ENCODED:
            pieces.append(b"")
        pieces[-1] += encoded
    return [f"=?utf-8?b?{base64.b64encode(piece).decode()}?="
            for piece in pieces]


class AddressPolicy(EmailPolicy):
    """Python's policy for a message, with these headers written here."""

    def fold_binary(self, name, value) -> bytes:
        if name.lower() not in HEADERS:
            return super().fold_binary(name, value)
        # Python puts each address that is in no group in one without a name.
        entries = [entry for group in value.groups
                   for entry in (group.addresses if group.display_name is None
                                 else (group,))]
        # An address that is not ASCII needs utf8: fail rather than send it.
        return address_header(name, entries, self.utf8).encode(
            "utf-8" if self.utf8 else "ascii")
