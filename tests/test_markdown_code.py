"""tests/markdown_code.py reads code as GitHub shows it."""
from tests.markdown_code import Block, blocks, raw_html, spans


def codes(text):
    return [block.code for block in blocks(text)]


def test_fences_of_either_kind_and_any_length_are_read():
    text = ("~~~\none\n~~~\n\n````md\n```\ntwo\n```\n````\n\n"
            "```bash\nthree\n```\n")
    assert codes(text) == ["one\n", "```\ntwo\n```\n", "three\n"]


def test_code_inside_a_blockquote_or_a_nested_list_is_read():
    text = ("> ```\n> quoted code\n> ```\n\n"
            "- item\n  - nested\n\n        nested code\n")
    assert codes(text) == ["quoted code\n", "nested code\n"]


def test_raw_html_is_counted_and_never_read_as_code():
    """A browser shows <pre> or <code> as code, though Markdown does not
    count it as code: each piece of raw HTML counts, in a footnote too."""
    text = "<pre>\nraw\n</pre>\n\nan <code>inline</code> one\n"
    assert raw_html(text) == 3
    assert blocks(text) == []
    assert spans(text) == []
    assert raw_html("See[^1].\n\n[^1]: <pre>gh x</pre>\n") == 1
    assert raw_html("`<pre>` in a span is code, not HTML\n") == 0


def test_a_fence_that_never_closes_runs_to_the_end():
    assert codes("```\nopen\n\nstill code\n") == ["open\n\nstill code\n"]


def test_a_backtick_fence_with_a_backtick_in_its_info_is_not_a_fence():
    assert blocks("``` a`b\nplain\n") == []


def test_an_indented_block_starts_after_a_blank_line():
    text = "# Head\n\n    code here\n    more\n\nplain\n"
    assert codes(text) == ["code here\nmore\n"]


def test_an_indented_line_continuing_a_paragraph_is_not_code():
    assert blocks("plain\n    still the paragraph\n") == []


def test_a_list_item_s_own_paragraph_is_not_code():
    """It needs four spaces past the item's text to be code."""
    text = ("1. Step\n\n   its paragraph\n\n       its code\n\n"
            "  - sub\n\n    sub paragraph\n")
    assert codes(text) == ["its code\n"]


def test_backticks_in_a_block_are_the_block_s_text_not_a_span():
    text = "a `x`\n\n```\n`y`\n```\n"
    assert codes(text) == ["`y`\n"]
    assert spans(text) == ["x"]


def test_spans_close_on_the_same_number_of_backticks():
    assert spans("`a``b` and ``c`d`` and `e\nf` and ```g``") == [
        "a``b", "c`d", "e f"]


def test_an_escaped_backtick_opens_no_span():
    # The second backtick opens, and one space is trimmed from each end.
    assert spans(r"\`not code` but `code`") == ["but"]


def test_a_block_is_its_exact_text():
    """Nothing comes off, so an edit to trailing whitespace, a no-break
    space too, or to blank lines changes the block, and an empty fence is
    not one with a blank line."""
    assert codes("```\nx \u00a0\n\n```\n\n    y \n\n    z\n") == [
        "x \u00a0\n\n", "y \n\nz\n"]
    assert codes("```\n```\n") == [""]
    assert codes("```\n\n```\n") == ["\n"]


def test_a_block_keeps_its_language():
    """GitHub shows a fence by its language: a math fence is drawn as
    math, not as code to copy."""
    assert blocks("```bash\nx\n```\n\n~~~math {x}\nx\n~~~\n\n    y\n") == [
        Block("bash", "x\n"), Block("math", "x\n"), Block(None, "y\n")]


def test_an_indented_line_right_after_a_table_is_code():
    """GitHub ends a table at a line that starts another block."""
    assert codes("| a |\n| - |\n| b |\n    code\n") == ["code\n"]


def test_code_nested_deeply_is_read():
    text = "".join(f"{'> ' * 30}{line}\n" for line in ["```", "deep", "```"])
    assert codes(text) == ["deep\n"]


def test_a_table_cell_splits_on_unescaped_pipes_before_spans_are_read():
    assert spans("| a |\n| - |\n| `x \\| y` |\n") == ["x | y"]
    assert spans("| a | b |\n| - | - |\n| `x | y` |\n") == []


def test_code_in_a_footnote_github_shows_is_read():
    text = ("See[^1].\n\n[^1]: Run `gh x`.\n\n        gh in footnote\n\n"
            "[^2]: `never shown`, as nothing refers to it.\n")
    assert spans(text) == ["gh x"]
    assert codes(text) == ["gh in footnote\n"]
