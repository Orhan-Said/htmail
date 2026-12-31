"""Random and hostile lists: each reaches everyone typed or is refused, and
is answered quickly."""
import random
import time

import pytest

from htmail.mail import recipients
from htmail.mail.message import MAX_ADDRESS_FIELD, MessageError
from tests.recipient_lists import as_read, build, people

# --- random lists ---

# A list is put together from pieces, each a text and the addresses in it.
# What the list must reach is worked out from the pieces alone, so nothing
# here repeats how htmail reads the text.
# Lists, not sets: a set of strings has another order in every run of Python,
# and the seed would no longer give the same lists.
SEPARATORS = [",", ";", ":"]
SPACES = [" ", "\t", "\u00a0"]
WORDS = ["Bob", "Zo\u00eb", "J.", "x.com", "\\w", "'", "/", "|", "=", "-", "."]
ODD = ["(", ")", "<", ">", "[", "]", '"', "\u200b", "\uff0c", *SPACES,
       *SEPARATORS, *WORDS]
# Next to one of these a piece ends. Any other two pieces get a space
# between them, or u1@x.com and Bob would be typed as the address u1@x.comBob.
ENDS_A_PIECE = {*'()<>[],;:"', "\u200b", "\uff0c", *SPACES}


class Pieces:
    def __init__(self, rng):
        self.rng, self.made = rng, 0

    def address(self):
        self.made += 1
        text = self.rng.choice([
            "u{}@x.com", "u{}@x.com", "\u00e9{}@b\u00fccher.de", '"u {}"@x.com',
            "u..{}@localhost"]).format(self.made)
        return text, [text]

    def copied(self):
        text, addresses = self.address()
        return f"{text} <{text}>", addresses

    def word(self):
        return self.rng.choice(WORDS), []

    def wrapped(self, opening, closing):
        inner = [self.rng.choice([self.address, self.word])()
                 for _ in range(self.rng.choice([1, 1, 1, 2, 3]))]
        return (opening + " ".join(text for text, _ in inner) + closing,
                [a for _, addresses in inner for a in addresses])

    def quoted(self):
        text = self.rng.choice(["Doe, J", "j@work; me", 'a \\"b\\" \\\\',
                                "<Ann>, (", "u{}@x.com", "Bob u{}@x.com"])
        if "{}" not in text:
            return f'"{text}"', []
        self.made += 1
        text = text.format(self.made)
        return f'"{text}"', [text.split()[-1]]

    def mailbox(self):
        angle = [(f"<{text}>", a) for text, a in [self.address()]]
        return self.rng.choice([
            lambda: [self.address()], lambda: angle,
            lambda: [self.word(), self.word(), *angle],
            lambda: [self.quoted(), *angle], lambda: [self.copied()],
            lambda: [self.address(), ("(Bob, x)", [])],
            lambda: [self.quoted()], lambda: [self.wrapped("<", ">")],
            lambda: [self.address(), self.wrapped("(", ")")]])()

    def entry(self):
        if self.rng.random() < 0.8:
            return self.mailbox()
        members = [p for _ in range(self.rng.randint(0, 2))
                   for p in [*self.mailbox(), (",", [])]]
        return [self.word(), (":", []), *members, (";", [])]

    def list(self):
        pieces = [p for _ in range(self.rng.randint(1, 4))
                  for p in [*self.entry(), (",", [])]]
        for _ in range(self.rng.choice([0, 0, 1, 1, 2, 3])):
            at = self.rng.randrange(len(pieces))
            if self.rng.random() < 0.3:
                pieces.append(pieces.pop(at))
            else:
                pieces.insert(at, (self.rng.choice(ODD), []))
        return pieces


def typed_as(pieces) -> str:
    text = ""
    for piece, _ in pieces:
        apart = text and not {text[-1], piece[0]} & ENDS_A_PIECE
        text += " " + piece if apart else piece
    return text


def must_reach(pieces) -> list[str]:
    """The addresses outside a name."""
    solid = [p for p in pieces if p[0] not in SPACES]
    reached = []
    for before, (text, addresses), after in zip(
            [(",", []), *solid], solid, [*solid[1:], (",", [])], strict=False):
        # A quoted string is a name only between a separator and a <.
        if not (text.endswith('"') and before[0] in SEPARATORS
                and after[0].startswith("<")):
            reached += addresses
    return reached


def test_random_lists_reach_everyone_typed_or_are_refused():
    pieces = Pieces(random.Random(20261231))
    accepted = 0
    for _ in range(6000):
        made = pieces.list()
        # Two loose quotes make a name of whatever is between them.
        if sum(text == '"' for text, _ in made) > 1:
            continue
        typed = typed_as(made)
        try:
            entries = recipients.parse_recipients(typed, "to", "To")
        except MessageError as exc:
            # The rules refuse, not the guard: what is left for it are
            # groups without an address, where a long header folds.
            assert recipients.READ_BACK_FAILED not in str(exc), typed
            continue
        reached = [address.addr_spec for entry in entries
                   for address in getattr(entry, "addresses", (entry,))]
        assert reached == must_reach(made), typed
        accepted += len(reached) > 1
    assert accepted > 600


def test_a_group_that_python_folds_wrongly_is_never_sent():
    """Python writes an empty group whose name is not ASCII as one encoded
    word, with its colon and semicolon, if it lands on a fold. A reader
    then finds one more address."""
    for length in range(1, 80):
        local = "a" * length
        msg = build(to=f"J. Bob <{local}@x.com>, Zo\u00eb:;")
        assert people(as_read(msg, "To")) == [("J. Bob", f"{local}@x.com")]
    sent = 0
    for length in range(1, 80):
        # Without an address in the field the groups are written.
        try:
            msg = build(cc=f"{'a' * length}:;, Zo\u00eb:;")
        except MessageError as exc:
            assert recipients.READ_BACK_FAILED in str(exc)
        else:
            assert people(as_read(msg, "Cc")) == []
            sent += 1
    assert sent > 40


# --- size ---

@pytest.mark.parametrize("repeated", [
    "(", '"', "<", ",", ":", ";", ")", "\\", "@", " ", "()", '""', "<>",
    '<"', "a:;,", "=", "(\"", "a@x.com,", "a@x.com;", '"a"<a@x.com>,',
    "a@x.com ", "a.", "\u00e9@x.com,", "\u00e9"])
def test_a_long_hostile_list_is_answered_quickly(repeated):
    typed = (repeated * MAX_ADDRESS_FIELD)[:MAX_ADDRESS_FIELD]
    start = time.perf_counter()
    try:
        build(cc=typed, bcc=typed, reply_to=typed)
    except MessageError:
        pass
    assert time.perf_counter() - start < 1
