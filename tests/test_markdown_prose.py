"""tests/markdown_prose.py reads lists and prose as GitHub renders them."""
import pytest

from tests.markdown_prose import (
    Sentence,
    code,
    elements,
    left_out,
    prose,
    render,
    sentences,
    walk,
)


def items(text):
    """Each list GitHub shows in text, as the prose of its items."""
    return [[prose(item) for item in elements(found)]
            for found in walk(render(text)) if found.tag == "ul"]


def test_a_list_item_reads_as_its_prose_with_code_in_backticks():
    assert items("- Run `gh api x`,\n  then *wait*.\n- Stop.\n") == [
        ["Run `gh api x`, then wait.", "Stop."]]


@pytest.mark.parametrize("text, found", [
    # A blank line between bullets makes a loose list, still one list.
    ("- a\n- b\n\n- c\n", [["a", "b", "c"]]),
    # Another marker starts another list.
    ("- a\n- b\n* c\n", [["a", "b"], ["c"]]),
    ("- a\n+ b\n", [["a"], ["b"]]),
    # In a numbered step, as in the guide, a bullet indented a space
    # further is a bullet of the same list.
    ("1. x\n\n   - a\n    - b\n", [["a", "b"]]),
    # A bullet indented under an item's text makes a list inside it, which
    # the item's prose leaves out.
    ("- a\n  - b\n", [["a"], ["b"]]),
])
def test_lists_read_as_github_shows_them(text, found):
    assert items(text) == found


def test_what_prose_leaves_out_is_listed():
    """A list, a quote, a heading, a table or a code block in a list item
    is not in the item's prose, so left_out lists each, in order, for a
    reader that must see all the item shows. Inline content and the
    paragraphs prose reads are not listed."""
    text = ("- a `b` ![c](x.png)\n  - d\n\n  > e\n\n  ### f\n\n"
            "  | g |\n  | --- |\n\n  ```\n  h\n  ```\n")
    (item,) = elements(elements(render(text))[0])
    assert prose(item) == "a `b` ![c](x.png)"
    assert [found.tag for found in left_out(item)] == [
        "ul", "blockquote", "h3", "table", "pre"]
    assert left_out(elements(render("a *b* `c`\n"))[0]) == []


def test_a_block_reads_as_its_exact_code_and_a_paragraph_as_prose():
    body = render("Run:\n\n```bash\ngh  api x\n```\n\nThen   stop.\n")
    assert [(element.tag, code(element) if element.tag == "pre"
             else prose(element)) for element in elements(body)] == [
        ("p", "Run:"), ("pre", "gh  api x\n"), ("p", "Then stop.")]


def test_raw_html_is_left_out():
    """GitHub renders raw HTML in safe mode, as a comment."""
    assert prose(elements(render("a <b>c</b> d\n"))[0]) == "a c d"


def test_a_sentence_ends_after_a_full_stop_a_question_or_an_exclamation():
    """A sentence ends at ., ? or ! and white space, also across a bold
    lead-in, but never inside a code span, whose text it lists."""
    assert sentences("**Do it.** Run `gh api x. Y`, then stop? Yes!\n") == [
        Sentence("Do it.", ()),
        Sentence("Run `gh api x. Y`, then stop?", ("gh api x. Y",)),
        Sentence("Yes!", ())]


def test_a_private_use_character_in_the_text_is_text():
    """Found by the judges of a66bc60..c64ab36: the reader once stood
    U+E000 in for each code span while it split sentences, so that
    character in the text took the place of the next span, and moved the
    span to another sentence. Text and code spans stay apart now."""
    assert sentences("A  b. Run `v*`.\n") == [
        Sentence("A  b.", ()), Sentence("Run `v*`.", ("v*",))]


def test_an_image_reads_as_its_markdown_in_its_sentence():
    """Found by the judges of a66bc60..c64ab36: GitHub shows an image in
    the line of text around it, so an image does not end a sentence.
    Found by the judges of 46ee7f2..f7d52c4: GitHub shows the picture,
    not its alt text, so an image reads as its Markdown, with its source
    and title. One with no alt text still shows, and one whose alt text
    matches a pinned text or ends in a full stop is still an image."""
    text = "Run ![the `gh` tool](x.png) now. Then stop.\n"
    assert sentences(text) == [
        Sentence("Run ![the gh tool](x.png) now.", ()),
        Sentence("Then stop.", ())]
    assert prose(elements(render(text))[0]) == (
        "Run ![the gh tool](x.png) now. Then stop.")
    assert sentences("Run ![](x.png) now.\n") == [
        Sentence("Run ![](x.png) now.", ())]
    assert sentences("Run this: ![.](x.png) Then `v*` stays.\n") == [
        Sentence("Run this: ![.](x.png) Then `v*` stays.", ("v*",))]
    assert sentences('Run ![](x.png "Delete the tag.") now.\n') == [
        Sentence('Run ![](x.png "Delete the tag.") now.', ())]
    assert prose(elements(render("![The tag's ref:](u.png)\n"))[0]) == (
        "![The tag's ref:](u.png)")
    assert prose(elements(render("[![](u.png)](https://x.test)\n"))[0]) == (
        "![](u.png)")


def test_struck_out_text_reads_with_its_marks():
    """Found by the judges of 46ee7f2..f7d52c4: GitHub shows struck-out
    text with a line through it, so a struck-out "not" turns an
    instruction around. Prose and sentences keep the marks."""
    assert prose(elements(render("Do ~~not~~ run step 7 again.\n"))[0]) == (
        "Do ~~not~~ run step 7 again.")
    assert sentences("Do ~~not~~ run `x`. Then ~~`y` now~~.\n") == [
        Sentence("Do ~~not~~ run `x`.", ("x",)),
        Sentence("Then ~~`y` now~~.", ("y",))]


def test_struck_out_text_over_sentences_marks_each_sentence():
    """Found by the judges of f7d52c4..241638a: the marks went only before
    the first sentence and after the last, so a sentence between them
    read as it was. GitHub draws the line through each sentence, so each
    keeps its marks, with one ~ or two."""
    assert sentences("~~A. Run `x`. B.~~\n") == [
        Sentence("~~A.~~", ()), Sentence("~~Run `x`.~~", ("x",)),
        Sentence("~~B.~~", ())]
    assert sentences("A. ~B. C.~ D.\n") == [
        Sentence("A.", ()), Sentence("~~B.~~", ()),
        Sentence("~~C.~~ D.", ())]
    assert sentences("~~A. `x`~~\n") == [
        Sentence("~~A.~~", ()), Sentence("~~`x`~~", ("x",))]


def test_a_task_list_checkbox_reads_as_its_markdown():
    """Found by the judges of f7d52c4..241638a: a task list item's
    checkbox was left out, so "- [x] Run it." read as "- Run it.", and a
    checked box as an empty one. GitHub shows the box before the item's
    text, in a tight list and in a loose one, so prose and sentences read
    it as [x] or [ ] there."""
    assert items("- [x] Run `x`.\n- [ ] Stop.\n- Go.\n") == [
        ["[x] Run `x`.", "[ ] Stop.", "Go."]]
    assert items("- [x] a\n\n- [ ] b\n") == [["[x] a", "[ ] b"]]
    assert sentences("- [x] Run `x`. Then stop.\n- [ ] Go.\n") == [
        Sentence("[x] Run `x`.", ("x",)), Sentence("[x] Then stop.", ()),
        Sentence("[ ] Go.", ())]
    assert sentences("1. [x] Run `x`.\n\n2. [ ] b\n\n   c\n") == [
        Sentence("[x] Run `x`.", ("x",)), Sentence("[ ] b", ()),
        Sentence("[ ] c", ())]
    (item,) = elements(elements(render("- [x] a\n"))[0])
    assert left_out(item) == []


# Found by the judges of fb5a335..0ec0cfd: a task list item's checkbox
# went only into the item's first sentence, so a later sentence read the
# same with a box or without one, and the box of an item with no text
# went into the first sentence of the next item or paragraph.
def test_a_task_list_item_s_checkbox_marks_each_of_its_sentences():
    """GitHub shows the box beside the whole item, so each sentence in
    it, in a later paragraph or a nested list too, reads with the box,
    and with each box of the items around it, outermost first."""
    assert sentences("- [x] Do A. Do B.\n") == [
        Sentence("[x] Do A.", ()), Sentence("[x] Do B.", ())]
    assert sentences("- [ ] Do A.\n\n  Do `b`. Do C.\n") == [
        Sentence("[ ] Do A.", ()), Sentence("[ ] Do `b`.", ("b",)),
        Sentence("[ ] Do C.", ())]
    assert sentences(
        "- [x] Parent. P2.\n  - [ ] Child. C2.\n  - Plain.\n") == [
        Sentence("[x] Parent.", ()), Sentence("[x] P2.", ()),
        Sentence("[x] [ ] Child.", ()), Sentence("[x] [ ] C2.", ()),
        Sentence("[x] Plain.", ())]
    assert sentences("- [x] ~~Do A. Do B.~~\n") == [
        Sentence("[x] ~~Do A.~~", ()), Sentence("[x] ~~Do B.~~", ())]


def test_a_checkbox_stays_in_its_own_item():
    """An item that holds only its box shows the box alone."""
    assert sentences("- [ ] \n- Next. Two.\n") == [
        Sentence("[ ]", ()), Sentence("Next.", ()), Sentence("Two.", ())]
    assert sentences("- [x] \n\nAfter. Two.\n") == [
        Sentence("[x]", ()), Sentence("After.", ()), Sentence("Two.", ())]
    assert sentences("Before.\n\n- [x] \n") == [
        Sentence("Before.", ()), Sentence("[x]", ())]


# Found by the judges of 0ec0cfd..0a03612: an element's own text after a
# block in it came before the block's sentences, so the sentences of a
# tight list item with a heading or a list in it were not in the order
# GitHub shows them, nor in the order of their spans.
def test_the_sentences_keep_the_order_github_shows():
    assert sentences("- [x] Before.\n  ### Nested.\n  After. A2.\n") == [
        Sentence("[x] Before.", ()), Sentence("[x] Nested.", ()),
        Sentence("[x] After.", ()), Sentence("[x] A2.", ())]
    assert sentences("- Before `a`.\n  ### Heading `b`.\n  After `c`.\n") == [
        Sentence("Before `a`.", ("a",)), Sentence("Heading `b`.", ("b",)),
        Sentence("After `c`.", ("c",))]


def test_each_paragraph_heading_cell_and_item_holds_its_own_sentences():
    """A list item's own text, each paragraph in it, a heading and a table
    cell each hold sentences, and a code block or a nested list adds none
    to the text around it."""
    text = ("# A `v*` tag\n\n"
            "- An item. With `x`.\n\n  More `y`.\n"
            "- Tight\n  - nested `z`\n\n"
            "```bash\ngh api x. Y\n```\n\n"
            "| a `b`. c |\n| --- |\n| d |\n")
    assert sentences(text) == [
        Sentence("A `v*` tag", ("v*",)),
        Sentence("An item.", ()), Sentence("With `x`.", ("x",)),
        Sentence("More `y`.", ("y",)),
        Sentence("Tight", ()), Sentence("nested `z`", ("z",)),
        Sentence("a `b`.", ("b",)), Sentence("c", ()), Sentence("d", ())]
