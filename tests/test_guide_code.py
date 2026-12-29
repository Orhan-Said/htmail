"""Every piece of code in docs/releasing.md is one tests/releasing_code.py
pins.

The threat is the guide's own text, written and reviewed by its sole
maintainer: a command that deletes or moves a release tag, writes a
ruleset, or sends gh to another host or repository must not come into it
unseen. So the guide's code, each fenced or indented block and each inline
code span, must be exactly the pinned copy, and any change to it fails
here, printing the new code, until the pinned copy changes too and the
maintainer has reviewed it. A block is pinned with its exact text and its
fence's language, which decides how GitHub shows it. However a command is
spelled, a block or span that is not pinned fails. Prose, the text outside
code, is not read for commands: the reader runs the code. But each sentence
that holds a read-only span, which the reader reads and never runs, such
as the tag pattern v*, is pinned too, so that no sentence can tell the
reader to run one unseen. tests/markdown_code.py reads the guide as
GitHub shows it, through cmarkgfm, GitHub's own cmark-gfm, and raw HTML,
which a browser can show as code, is refused.

tests/guide_rules.py then holds the pinned copy to a few approved shapes,
as a backstop for the review: each block must be one of its block shapes,
in that shape's fence language, and each span one of its span shapes. Only
a version, a rehearsal version, a commit SHA or a pull request's number is
free to vary. No shell is parsed, so code of any other shape fails,
however a shell would read it. A shape the guide no longer uses goes.
"""
import tomllib

import pytest

from tests import guide_rules as shapes
from tests import releasing_code as pinned
from tests.markdown_code import Block, blocks, raw_html, spans
from tests.markdown_prose import sentences
from tests.paths import REPO_ROOT

GUIDE = (REPO_ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")


def shown(piece: Block | str) -> str:
    if isinstance(piece, Block):
        return f"a {piece.language} block:\n{piece.code!r}"
    return repr(piece)


def differences(found: list, expected: list) -> str:
    """Each piece only one side has, printed for review."""
    said = [*(f"not pinned: {shown(piece)}" for piece in found
              if piece not in expected),
            *(f"pinned but not in the guide: {shown(piece)}"
              for piece in expected if piece not in found)]
    return "\n\n".join(said) or "the same pieces, in another order or count"


def pinned_blocks() -> list[Block]:
    """Each line of a pinned block ends in a newline, so an empty block
    has no lines and a block of one blank line has one empty line."""
    return [Block(language, "".join(line + "\n" for line in lines))
            for language, lines in pinned.BLOCKS]


def test_each_code_block_in_the_guide_is_pinned():
    found = blocks(GUIDE)
    assert found == pinned_blocks(), differences(found, pinned_blocks())


def test_each_inline_code_span_in_the_guide_is_pinned():
    found = spans(GUIDE)
    assert found == pinned.SPANS, differences(found, pinned.SPANS)


def read_only(span: str) -> bool:
    """Whether span is one of the read-only spans."""
    return any(shapes.matches(shape, span) for shape in shapes.READ_ONLY_SPANS)


def held(text: str) -> list[str]:
    """The prose of each sentence of text that holds a read-only span."""
    return [sentence.prose for sentence in sentences(text)
            if any(read_only(code) for code in sentence.codes)]


def test_each_read_only_span_stands_in_a_pinned_sentence():
    """Each sentence of the guide that holds a read-only span is pinned:
    one that told the reader to run the span fails here, printing the
    new sentence, until the pinned copy changes too and the maintainer
    has reviewed it. The sentences hold each span of the guide, in
    order, so no span stands outside them."""
    found = sentences(GUIDE)
    assert [code for sentence in found for code in sentence.codes] == spans(
        GUIDE)
    assert held(GUIDE) == pinned.READ_ONLY_SENTENCES, differences(
        held(GUIDE), pinned.READ_ONLY_SENTENCES)


# The start of the first pinned sentence.
PINNED_START = "The tag rulesets go in first"


@pytest.mark.parametrize("changed", [
    # Found by the judges of 46ee7f2..f7d52c4: an image with no alt text
    # in a pinned sentence, one whose alt text ends a sentence before it,
    # and struck-out text.
    "The tag rulesets go in ![](x.png) first",
    "Run this in bash: ![.](x.png) The tag rulesets go in first",
    "The tag rulesets go in ~~first~~",
])
def test_a_pinned_sentence_with_an_image_or_a_strike_is_another(changed):
    """GitHub shows an image, or a line through struck-out text, in a
    sentence, so the sentence with either is no longer the pinned
    one."""
    assert GUIDE.count(PINNED_START) == 1
    assert held(GUIDE.replace(PINNED_START, changed)) != held(GUIDE)


@pytest.mark.parametrize("mark", ["~~", "~"])
def test_a_pinned_sentence_inside_struck_out_sentences_is_another(mark):
    """Found by the judges of f7d52c4..241638a: struck-out text from the
    sentence before the first pinned sentence to the one after it left
    the pinned sentence as it was. GitHub draws the line through it as
    well, so it is no longer the pinned one."""
    before, after = "Do these in order. ", "this account has\nPro."
    assert GUIDE.count(before) == 1 and GUIDE.count(after) == 1
    changed = GUIDE.replace(before, mark + before).replace(after, after + mark)
    assert held(changed) != held(GUIDE)


# The pinned bullet on the tag freeze.
FROZEN_BULLET = "   - `.github/rulesets/release-tags-freeze.json`"


@pytest.mark.parametrize("gap", ["", "\n"])
def test_a_pinned_sentence_with_a_checkbox_is_another(gap):
    """Found by the judges of f7d52c4..241638a: a task list item's
    checkbox was left out of its sentence, so a pinned bullet with a
    checked box read as pinned. GitHub shows the box before the
    sentence, in a tight list and in a loose one (after a blank line), so
    the sentence with a checked box, one with an empty box and the
    pinned one each differ."""
    assert GUIDE.count(FROZEN_BULLET) == 1
    found = [held(GUIDE.replace(FROZEN_BULLET, gap + FROZEN_BULLET.replace(
        "- ", "- " + box, 1))) for box in ("", "[x] ", "[ ] ")]
    assert found[0] == held(GUIDE)
    assert found[1] != found[0] and found[2] != found[0]
    assert found[1] != found[2]


# The bullet whose second sentence holds a read-only span.
SKIP_BULLET = ("- **No run started for the tag.** GitHub starts no run for "
               "a tag made")


@pytest.mark.parametrize("gap", ["", "\n"])
def test_a_checkbox_changes_each_pinned_sentence_of_its_item(gap):
    """Found by the judges of fb5a335..0ec0cfd: a checkbox went only into
    its item's first sentence, so a box on this bullet left its second
    sentence, which holds `[skip ci]`, reading as pinned. GitHub shows
    the box beside the whole item, so each of its sentences reads with
    it."""
    assert GUIDE.count(SKIP_BULLET) == 1
    found = [held(GUIDE.replace(SKIP_BULLET, gap + SKIP_BULLET.replace(
        "- ", "- " + box, 1))) for box in ("", "[x] ", "[ ] ")]
    assert found[0] == held(GUIDE)
    assert found[1] != found[0] and found[2] != found[0]
    assert found[1] != found[2]


def test_the_guide_holds_no_raw_html():
    """A browser can show <pre> or <code> as code that no pin covers."""
    assert raw_html(GUIDE) == 0


def test_the_pinned_code_takes_only_approved_shapes():
    assert [shown(block) for block in pinned_blocks()
            if shapes.allowed_block(block) is not True] == []
    assert [span for span in pinned.SPANS
            if shapes.allowed_span(span) is not True] == []


def test_each_approved_shape_is_in_the_guide():
    """A shape the guide no longer uses would let that code back in
    without the allowlist changing, so it goes with the code."""
    assert [shape for language, shape in shapes.BLOCKS
            if not any(block.language == language
                       and shapes.matches(shape, block.code)
                       for block in pinned_blocks())] == []
    assert [shape for shape in shapes.SPANS
            if not any(shapes.matches(shape, span) for span in pinned.SPANS)
            ] == []


def test_the_parser_is_the_release_the_pins_were_read_with():
    """A new cmark-gfm, a post-release too, could read the guide another
    way, so the dev extra takes exactly the cmarkgfm the pins were read
    with, until the pin in pyproject.toml moves. markdown-it-py read the
    guide as CommonMark, not as GitHub shows it, and is gone."""
    with open(REPO_ROOT / "pyproject.toml", "rb") as handle:
        dev = tomllib.load(handle)["project"]["optional-dependencies"]["dev"]
    assert [requirement for requirement in dev
            if requirement.startswith(("cmarkgfm", "markdown-it"))] == [
        "cmarkgfm==2025.10.22"]
