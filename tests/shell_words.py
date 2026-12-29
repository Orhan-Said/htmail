"""Reads a shape of the guide's code the way bash splits it into commands,
for the checks in tests/test_guide_rules.py.

It runs nothing and is not a full shell parser. It reads simple commands,
joined by &&, ||, ;, | or a new line, with assignments before them and
command substitutions in them, and refuses anything else it meets. So a
shape it passes names each command it runs, and each variable it sets, in
plain text: no quote, expansion or substitution is part of a command's
name, and no reserved word, redirection, subshell, function, comment or
history expansion changes what runs. It also gives each command's words
with their quotes taken out, so a check can read a flag that is quoted.
"""
import re
from typing import NamedTuple

from tests.guide_rules import PLACEHOLDER

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# A word that starts with a variable's name, then = or +=, is an
# assignment where a command's name stands.
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\+?)=")
# What ends a word outside quotes.
ENDS_WORD = frozenset(" \t\n;&|()<>")
# What makes file names, several words or a directory's path of a word
# outside quotes: a glob, a brace or a tilde.
EXPANDS = frozenset("*?[]{}~")
# What makes text the shape does not show, outside single quotes: a
# backslash, a backtick, a !, which an interactive bash replaces with text
# from its history, and a ^, which at the start of a line runs the last
# command again with one text replaced by another.
HIDES = frozenset("\\`!^")
# bash's reserved words, but for [[, ]], { and }, whose brackets and braces
# the reader refuses wherever they stand. Where a command's name stands,
# each starts or ends a compound command, a function or a timed or negated
# pipeline, after which the next word may be a command's name.
RESERVED = frozenset({
    "!", "case", "coproc", "do", "done", "elif", "else", "esac", "fi", "for",
    "function", "if", "in", "select", "then", "time", "until", "while"})


class Reading(NamedTuple):
    """What read_shell finds in a shape, each in the shape's order: the
    name of each command, the name of each variable an assignment sets,
    and what it refuses."""
    names: list[str]
    assigned: list[str]
    refused: list[str]


def read_shell(shape: str) -> Reading:
    """shape read as code the reader runs. names holds the first word of
    each command bash would run, after any assignments. refused lists what
    in shape the reader does not follow: a backslash, a backtick, a !, a ^, a $
    that starts neither $( outside double quotes nor a variable's name, a
    quote or substitution left open, a command whose name is not plain
    text or is a reserved word, an assignment with +=, a comment, a
    redirection or heredoc, a subshell or function, a background job, and
    a glob, a brace or a tilde outside quotes. A placeholder reads as A,
    since a value may start with a letter, as SHA does, and before = a
    letter starts a variable's name. After a $ it reads as 0, since a
    value may start with a digit, and there a digit names a positional
    parameter."""
    reader = _read(shape)
    return Reading(reader.names, reader.assigned, reader.refused)


def command_words(shape: str) -> list[tuple[str, ...]]:
    """The words of each command whose name read_shell finds in shape, in
    the same order: its name, then each word after it up to the &&, ||,
    ;, |, new line or ) that ends it. Each word is as bash passes it on
    but for what bash expands: the quotes that quote are taken out, and an
    expansion, a substitution or a backslash stays as written. A
    placeholder reads as read_shell reads it."""
    return [tuple(words) for words in _read(shape).words]


def _read(shape: str) -> "_Reader":
    """A reader that has read shape, its placeholders stood in for."""
    reader = _Reader(PLACEHOLDER.sub(_stand_in, shape))
    reader.commands(closing=None)
    return reader


def _stand_in(found: re.Match) -> str:
    """What the reader reads in place of the placeholder found."""
    return "0" if found.string[found.start() - 1:found.start()] == "$" else "A"


class _Reader:
    def __init__(self, text):
        self.text, self.at = text, 0
        self.names, self.assigned, self.refused = [], [], []
        # The words of each command whose name is in names, in order.
        self.words = []

    def ahead(self, count):
        return self.text[self.at:self.at + count]

    def commands(self, closing):
        """Reads commands until closing, the ) of a substitution, or the
        end of the text. current holds the words of the command being
        read, once its name is read, and None before."""
        first, current = True, None
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == closing:
                self.at += 1
                return
            if char in " \t":
                self.at += 1
            elif self.ahead(2) in ("&&", "||"):
                self.at += 2
                first, current = True, None
            elif char in "\n;|":
                self.at += 1
                first, current = True, None
            elif char in "&()<>":
                self.refused.append(char)
                self.at += 1
                if char in "&(":
                    first, current = True, None
            elif char == "#":
                self.refused.append("#")
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end < 0 else end
            else:
                word, plain, unquoted = self.word()
                if first:
                    named = len(self.names)
                    first = self.command(word, plain)
                    if len(self.names) > named:
                        current = [unquoted]
                        self.words.append(current)
                elif current is not None:
                    current.append(unquoted)
        if closing:
            self.refused.append("$(")

    def command(self, word, plain):
        """Reads word where a command's name stands. Returns whether a
        command's name may still follow: after an assignment, or after a
        reserved word."""
        assignment = ASSIGNMENT.match(word)
        if assignment:
            self.assigned.append(assignment.group(1))
            if assignment.group(2):
                self.refused.append("+=")
            return True
        if plain and word not in RESERVED:
            self.names.append(word)
            return False
        self.refused.append(word)
        return word in RESERVED

    def word(self):
        """(word, plain, unquoted): the word from here, whether it is
        plain text, with no quote, expansion or substitution in it, and
        its text with the quotes that quote taken out."""
        start, plain, kept = self.at, True, []
        while self.at < len(self.text) and self.text[self.at] not in ENDS_WORD:
            char = self.text[self.at]
            if char == "'":
                end = self.text.find("'", self.at + 1)
                if end < 0:
                    self.refused.append("'")
                    end = len(self.text)
                kept.append(self.text[self.at + 1:end])
                self.at = min(end + 1, len(self.text))
                plain = False
            elif char == '"':
                kept.append(self.double())
                plain = False
            elif char == "$":
                expansion = self.at
                self.dollar()
                kept.append(self.text[expansion:self.at])
                plain = False
            elif char in HIDES:
                self.refused.append(char)
                kept.append(char)
                self.at += 1
                plain = False
            else:
                if char in EXPANDS:
                    self.refused.append(char)
                kept.append(char)
                self.at += 1
        return self.text[start:self.at], plain, "".join(kept)

    def double(self):
        """Reads a double-quoted string from its opening quote, and
        returns the text in it. A $( in it is refused: its own quotes
        would end this string early for a reader that pairs quotes."""
        self.at += 1
        start = self.at
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == '"':
                self.at += 1
                return self.text[start:self.at - 1]
            if self.ahead(2) == "$(" or char in HIDES:
                self.refused.append(self.ahead(2) if char == "$" else char)
                self.at += 1
            elif char == "$":
                self.dollar()
            else:
                self.at += 1
        self.refused.append('"')
        return self.text[start:]

    def dollar(self):
        """Reads an expansion from its $: a substitution's commands, or a
        variable's name. Anything else, such as ${, $' or $1, is refused."""
        if self.ahead(2) == "$(" and self.ahead(3) != "$((":
            self.at += 2
            self.commands(closing=")")
            return
        name = NAME.match(self.text, self.at + 1)
        if name:
            self.at = name.end()
        else:
            self.refused.append(self.ahead(2))
            self.at += 1
