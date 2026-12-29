"""The code in a Markdown text, as GitHub shows it, read through
cmarkgfm, GitHub's own cmark-gfm with its extensions (tables, autolinks,
strikethrough, task lists, the tag filter) and footnotes on.

GitHub's renderer is the reference: each <pre><code> it renders is a
block, with the language its fence names, and each other <code> a span,
wherever it stands, in a table cell, a list item, a blockquote or a
footnote that is referred to. The text is
rendered in safe mode, where each piece of raw HTML becomes the same
comment, so raw HTML is counted apart and never read as code: a browser
can show <pre> or <code> as code, though Markdown does not count it as
code.
"""
from html.parser import HTMLParser
from typing import NamedTuple

import cmarkgfm
from cmarkgfm.cmark import Options

RAW_HTML = "raw HTML omitted"


class Block(NamedTuple):
    """A code block: its fence's language, None if it has none, and its
    exact text."""
    language: str | None
    code: str


class _Code(HTMLParser):
    """The blocks, spans and raw HTML in cmark-gfm's rendered HTML."""

    def __init__(self, rendered: str):
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.spans: list[str] = []
        self.raw_html = 0
        self._in_pre = False
        self._language: str | None = None
        self._code: str | None = None
        self.feed(rendered)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            self._in_pre = True
            self._language = dict(attrs).get("lang")
        elif tag == "code":
            self._code = ""

    def handle_endtag(self, tag):
        if tag == "code" and self._code is not None:
            if self._in_pre:
                self.blocks.append(Block(self._language, self._code))
            else:
                self.spans.append(self._code)
            self._code = None
        elif tag == "pre":
            self._in_pre = False

    def handle_data(self, data):
        if self._code is not None:
            self._code += data

    def handle_comment(self, data):
        self.raw_html += data.strip() == RAW_HTML


def _read(text: str) -> _Code:
    return _Code(cmarkgfm.github_flavored_markdown_to_html(
        text, options=Options.CMARK_OPT_FOOTNOTES))


def blocks(text: str) -> list[Block]:
    """Each fenced or indented code block in text, in the order GitHub
    renders it, with its exact text: whitespace, blank lines and the
    newline that ends the last line stay, so an edit to them is seen."""
    return _read(text).blocks


def spans(text: str) -> list[str]:
    """Each inline code span in text, in the order GitHub renders it:
    line breaks as spaces, and one space off each end when both have
    one."""
    return _read(text).spans


def raw_html(text: str) -> int:
    """The number of pieces of raw HTML in text, block or inline."""
    return _read(text).raw_html
