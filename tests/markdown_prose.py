"""The elements of a Markdown text as GitHub shows them, for tests that
read the guide's prose and lists.

The text is rendered as tests/markdown_code.py renders it, through
cmarkgfm, GitHub's own cmark-gfm, and each element of the rendered HTML
becomes an Element. So a test reads the lists, items and paragraphs
GitHub shows, not lines of the source: a bullet after a blank line, one
marked with * or +, or one indented a space further is a bullet of the
list, as it is on GitHub. sentences splits that prose into sentences, for
a test that pins the sentences in which a span stands.
"""
import re
from html.parser import HTMLParser
from itertools import groupby
from typing import NamedTuple

import cmarkgfm
from cmarkgfm.cmark import Options

# Elements that hold no others, so have no end tag.
VOID = frozenset({"br", "hr", "img", "input"})
# Elements that hold text: what prose reads of an element. GitHub shows
# an image in the line around it, as a picture, so prose reads it as
# its Markdown, not as text, and shows struck-out text with a line
# through it, so prose keeps its marks, ~~ before and after. A task list
# item's checkbox, an input, shows before the item's text, so prose reads
# it as its Markdown too, [x] or [ ].
INLINE = frozenset({"a", "code", "del", "em", "strong", "sup", "br", "img",
                    "input"})
# The elements prose shows as their Markdown, not as text.
SHOWN = ("code", "img", "input")
# Where a sentence ends: a full stop, a question mark or an exclamation
# mark, then white space.
SENTENCE_END = re.compile(r"(?<=[.?!])\s+")


class Element(NamedTuple):
    """An element: its tag, its children, each an Element or text, and
    for an image or a checkbox, its attributes, as (name, value)
    pairs."""
    tag: str
    children: tuple
    attrs: tuple = ()


class Sentence(NamedTuple):
    """A sentence GitHub shows: its prose, as prose gives it, and the
    text of each code span in it."""
    prose: str
    codes: tuple[str, ...]


class _Strike(NamedTuple):
    """Where struck-out text starts, when opens, or ends."""
    opens: bool


class _Tree(HTMLParser):
    """cmark-gfm's rendered HTML as a tree of Elements under a body."""

    def __init__(self, rendered: str):
        super().__init__(convert_charrefs=True)
        self._open: list[tuple[str, list]] = [("body", [])]
        self.feed(rendered)
        self.close()
        while len(self._open) > 1:
            self._end()
        tag, children = self._open[0]
        self.root = Element(tag, tuple(children))

    def _end(self):
        tag, children = self._open.pop()
        self._open[-1][1].append(Element(tag, tuple(children)))

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            self.handle_startendtag(tag, attrs)
        else:
            self._open.append((tag, []))

    def handle_startendtag(self, tag, attrs):
        """An element with no end tag, which holds nothing. An image
        and a checkbox keep their attributes, since what each shows is no
        text."""
        self._open[-1][1].append(Element(
            tag, (), tuple(attrs) if tag in ("img", "input") else ()))

    def handle_endtag(self, tag):
        if tag in [open_tag for open_tag, _ in self._open[1:]]:
            while self._open[-1][0] != tag:
                self._end()
            self._end()

    def handle_data(self, data):
        self._open[-1][1].append(data)


def render(text: str) -> Element:
    """text as GitHub renders it: a body Element holding its blocks."""
    return _Tree(cmarkgfm.github_flavored_markdown_to_html(
        text, options=Options.CMARK_OPT_FOOTNOTES)).root


def elements(element: Element) -> list[Element]:
    """element's children that are elements, without the text between."""
    return [child for child in element.children
            if isinstance(child, Element)]


def walk(element: Element):
    """element and every element in it, in document order."""
    yield element
    for child in elements(element):
        yield from walk(child)


def code(element: Element) -> str:
    """All the text in element, exactly as it renders."""
    return "".join(child if isinstance(child, str) else code(child)
                   for child in element.children)


def image(element: Element) -> str:
    """An image as Markdown writes it, ![alt](src "title"). GitHub
    shows the picture, not its alt text, so this is what prose shows of
    an image: one with no alt text still shows, and one whose alt text
    is a sentence, or ends one, is still an image."""
    found = dict(element.attrs)
    title = f' "{found["title"]}"' if found.get("title") else ""
    return f"![{found.get('alt') or ''}]({found.get('src') or ''}{title})"


def checkbox(element: Element) -> str:
    """A task list item's checkbox as Markdown writes it: [x] when it is
    checked, [ ] when it is not."""
    return "[x]" if "checked" in dict(element.attrs) else "[ ]"


def _shown(element: Element) -> str:
    """What prose shows of a code span, an image or a checkbox."""
    if element.tag == "code":
        return "`" + code(element) + "`"
    return image(element) if element.tag == "img" else checkbox(element)


def prose(element: Element) -> str:
    """The text element shows as prose, each code span in backticks,
    each image and checkbox as its Markdown, struck-out text between ~~
    marks and
    each run of whitespace as one space: its own text and inline
    elements, and those of each paragraph directly in it, as in a list
    item of a loose list. Lists and blocks inside it are left out."""
    parts = []
    for child in element.children:
        if isinstance(child, str):
            parts.append(child)
        elif child.tag in SHOWN:
            parts.append(_shown(child))
        elif child.tag == "del":
            parts.append("~~" + prose(child) + "~~")
        elif child.tag in INLINE:
            parts.append(prose(child))
        elif child.tag == "p":
            parts.append(" " + prose(child) + " ")
    return " ".join("".join(parts).split())


def left_out(element: Element) -> list[Element]:
    """The elements in element that prose leaves out, in order: each that
    is neither inline nor a paragraph, looked for through the inline
    elements and paragraphs prose reads. So a list, a quote, a heading, a
    table or a code block in a list item is listed."""
    return [found for child in elements(element)
            for found in (left_out(child)
                          if child.tag in INLINE or child.tag == "p"
                          else [child])]


def sentences(text: str) -> list[Sentence]:
    """Each sentence GitHub shows in text, in order. The prose of each
    paragraph, heading, table cell and list item's own text is split
    after each ., ? or ! that white space follows outside a code span. A
    code block holds no sentence, and a block inside an element, such as
    a paragraph or list in a list item, ends the element's text before
    it and starts its text after it. GitHub shows a task list item's
    checkbox beside the whole item, so each sentence in the item, in a
    later paragraph or a nested list too, starts with the item's box,
    after the boxes of the task list items around it, and an item that
    holds only its box shows the box as a sentence of its own."""
    return _sentences(render(text), ())


def _sentences(element: Element, boxes: tuple) -> list[Sentence]:
    """The sentences in element, in the order GitHub shows them, each
    after boxes, the checkboxes of the task list items element is in,
    outermost first: those of element's own text up to each block in it,
    then that block's, and so on."""
    if element.tag in INLINE or element.tag == "pre":
        return []
    own = tuple(child for child in elements(element)
                if element.tag == "li" and child.tag == "input")
    inside = (*boxes, *own)
    found, run = [], []
    for child in element.children:
        if any(child is box for box in own):
            continue
        if isinstance(child, str) or child.tag in INLINE:
            run.extend(_inline(Element(element.tag, (child,))))
            continue
        found.extend(_boxed(sentence, inside) for sentence in _split(run))
        run = []
        found.extend(_sentences(child, inside))
    found.extend(_boxed(sentence, inside) for sentence in _split(run))
    if own and not found:
        return [Sentence(" ".join(checkbox(box) for box in inside), ())]
    return found


def _boxed(sentence: Sentence, boxes: tuple) -> Sentence:
    """sentence after boxes, each checkbox as its Markdown."""
    return Sentence(" ".join([*(checkbox(box) for box in boxes),
                              sentence.prose]), sentence.codes)


def _inline(element: Element):
    """element's own inline content, in order: each piece of text, each
    code element, image and checkbox, a _Strike where struck-out text
    starts and where it ends, and None for each block in it."""
    for child in element.children:
        if isinstance(child, str) or child.tag in SHOWN:
            yield child
        elif child.tag == "del":
            yield _Strike(True)
            yield from _inline(child)
            yield _Strike(False)
        elif child.tag in INLINE:
            yield from _inline(child)
        else:
            yield None


def _split(run: list) -> list[Sentence]:
    """The sentences in run, a list of text, code, image and checkbox
    elements and _Strikes, in order. Text next to text reads as one, and a sentence
    ends only in text, after a ., ? or ! that white space follows, so a
    code span, an image or a checkbox neither ends one nor moves to
    another. Each
    _Strike reads as ~~, and a sentence that ends in struck-out text
    ends with ~~ and the next starts with ~~, as GitHub draws the line
    through both."""
    done, shown, codes, struck = [], [], [], 0
    for is_text, pieces in groupby(run, key=lambda piece: isinstance(
            piece, str)):
        if not is_text:
            for piece in pieces:
                if isinstance(piece, _Strike):
                    shown.append("~~")
                    struck += 1 if piece.opens else -1
                    continue
                shown.append(_shown(piece))
                if piece.tag == "code":
                    codes.append(code(piece))
            continue
        first, *rest = SENTENCE_END.split("".join(pieces))
        shown.append(first)
        for part in rest:
            done.append(([*shown, "~~"] if struck else shown, codes))
            shown, codes = ["~~", part] if struck else [part], []
    done.append((shown, codes))
    return [Sentence(text, tuple(codes)) for shown, codes in done
            if (text := " ".join("".join(shown).split())).strip("~")]
