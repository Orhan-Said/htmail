from htmail.render.blocks import BLOCK_TYPES
from htmail.render.document import validate_document
from htmail.render.text import WRAP_WIDTH, render_text
from tests.samples import sample_block


def doc_with(*blocks):
    return validate_document({
        "version": 1, "subject": "S", "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": list(blocks)},
        "footer": {"blocks": []},
    })


def text_for(kind):
    return render_text(doc_with(sample_block(kind)))


def test_every_block_type_produces_text():
    for kind in BLOCK_TYPES:
        assert text_for(kind).strip() != "" or kind == "spacer"


def test_no_html_survives():
    for kind in BLOCK_TYPES:
        out = text_for(kind)
        assert "<" not in out, kind
        assert "&amp;" not in out, kind


def test_heading_is_uppercased():
    assert "QUARTERLY UPDATE" in text_for("heading")


def test_paragraph_links_become_label_and_url():
    assert "link (https://e.com)" in text_for("paragraph")


def test_paragraph_emphasis_markers_are_stripped():
    assert "**" not in text_for("paragraph")


def test_button_is_label_then_url():
    assert "Read the notes: https://example.com/notes" in text_for("button")


def test_image_becomes_bracketed_alt_text():
    assert "[A chart of monthly totals]" in text_for("image")


def test_image_with_empty_alt_is_omitted():
    block = {"id": "i", "type": "image", "src": "https://e.com/a.png",
             "alt": ""}
    assert render_text(doc_with(block)).strip() == ""


def test_unordered_list_uses_hyphens():
    assert "- First item" in text_for("list")


def test_ordered_list_is_numbered():
    block = {"id": "l", "type": "list", "items": ["a", "b"], "ordered": True}
    out = render_text(doc_with(block))
    assert "1. a" in out and "2. b" in out


def test_quote_is_prefixed():
    assert "> It shipped on time." in text_for("quote")


def test_divider_is_a_rule():
    assert "-" * 8 in text_for("divider")


def test_signature_puts_each_field_on_its_own_line():
    out = text_for("signature")
    assert "Orhan Said" in out
    assert "contact@example.com" in out


def test_social_is_network_then_url():
    assert "GitHub: https://github.com/x" in text_for("social")


def test_wraps_at_the_documented_width():
    long = " ".join(["word"] * 80)
    out = render_text(doc_with({"id": "p", "type": "paragraph", "text": long}))
    assert max(len(line) for line in out.splitlines()) <= WRAP_WIDTH


def test_urls_are_never_broken_by_wrapping():
    url = "https://example.com/" + "a" * 90
    out = render_text(doc_with(
        {"id": "p", "type": "paragraph", "text": f"see [x]({url})"}))
    assert url in out


def test_zones_render_in_order():
    d = validate_document({
        "version": 1, "subject": "S", "theme": {},
        "header": {"blocks": [{"id": "h", "type": "heading", "text": "Top"}]},
        "body": {"blocks": [{"id": "b", "type": "paragraph", "text": "Mid"}]},
        "footer": {"blocks": [{"id": "f", "type": "smallprint",
                               "text": "End"}]},
    })
    out = render_text(d)
    assert out.index("TOP") < out.index("Mid") < out.index("End")


def _image(alt, href):
    return {"id": "i", "type": "image", "src": "https://e.com/a.png",
            "alt": alt, "href": href}


def test_a_linked_image_keeps_its_link():
    """The link was dropped, so in text/plain a Portfolio work sample lost
    the one thing a reader could act on."""
    out = render_text(doc_with(_image("Case study", "https://e.com/work")))
    assert "[Case study] (https://e.com/work)" in out


def test_a_linked_image_with_no_alt_still_shows_the_link():
    out = render_text(doc_with(_image("", "https://e.com/work")))
    assert out.strip() == "https://e.com/work"


def test_an_unlinked_image_is_unchanged():
    out = render_text(doc_with(_image("Chart", "")))
    assert out.strip() == "[Chart]"
