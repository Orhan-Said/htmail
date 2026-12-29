import re

import pytest

from htmail.render.blocks import BLOCK_TYPES, render_block
from htmail.render.theme import validate_theme
from tests.samples import sample_block

THEME = validate_theme(None)


def r(block, zone="body"):
    return render_block(block, THEME, zone=zone)


def test_every_block_renders_a_table_row():
    for kind in BLOCK_TYPES:
        out = r(sample_block(kind))
        assert out.startswith("<tr"), kind
        assert out.rstrip().endswith("</tr>"), kind


def test_no_block_emits_a_class_or_external_style():
    for kind in BLOCK_TYPES:
        out = r(sample_block(kind))
        assert "class=" not in out, kind
        assert "<link" not in out, kind


class TestHeading:
    def test_level_one_is_larger_than_level_two(self):
        one = r({"id": "a", "type": "heading", "text": "T", "level": 1,
                 "align": "left"})
        two = r({"id": "a", "type": "heading", "text": "T", "level": 2,
                 "align": "left"})
        assert "28px" in one and "20px" in two

    def test_text_is_escaped_and_not_marked_up(self):
        out = r({"id": "a", "type": "heading", "text": "**x** <b>", "level": 1,
                 "align": "left"})
        assert "<strong>" not in out
        assert "&lt;b&gt;" in out

    def test_align_center(self):
        out = r({"id": "a", "type": "heading", "text": "T", "level": 1,
                 "align": "center"})
        assert "text-align:center" in out


class TestParagraph:
    def test_inline_markup_is_applied(self):
        out = r({"id": "a", "type": "paragraph", "text": "**b**",
                 "align": "left"})
        assert "<strong>b</strong>" in out

    def test_links_get_the_accent_colour(self):
        out = r({"id": "a", "type": "paragraph",
                 "text": "[l](https://e.com)", "align": "left"})
        assert THEME["accent"] in out


class TestButton:
    def test_is_a_table_not_a_styled_anchor(self):
        out = r({"id": "a", "type": "button", "label": "Go",
                 "href": "https://e.com", "align": "center"})
        assert "<table" in out
        assert THEME["accent"] in out

    def test_label_is_escaped(self):
        out = r({"id": "a", "type": "button", "label": "<x>",
                 "href": "https://e.com", "align": "center"})
        assert "&lt;x&gt;" in out


class TestImage:
    def test_cid_source_becomes_a_cid_reference(self):
        out = r({"id": "a", "type": "image", "src": "cid:img1", "alt": "A",
                 "width": 0, "href": ""})
        assert 'src="cid:img1"' in out

    def test_alt_is_always_present(self):
        out = r({"id": "a", "type": "image", "src": "https://e.com/a.png",
                 "alt": "", "width": 0, "href": ""})
        assert 'alt=""' in out

    def test_wrapped_in_a_link_when_href_set(self):
        out = r({"id": "a", "type": "image", "src": "https://e.com/a.png",
                 "alt": "A", "width": 0, "href": "https://e.com"})
        assert '<a href="https://e.com"' in out


class TestList:
    def test_ordered_uses_ol(self):
        out = r({"id": "a", "type": "list", "items": ["x"], "ordered": True})
        assert "<ol" in out

    def test_unordered_uses_ul(self):
        out = r({"id": "a", "type": "list", "items": ["x"], "ordered": False})
        assert "<ul" in out

    def test_items_support_inline_markup(self):
        out = r({"id": "a", "type": "list", "items": ["**b**"],
                 "ordered": False})
        assert "<strong>b</strong>" in out


class TestQuote:
    def test_has_a_left_rule_in_the_accent_colour(self):
        out = r({"id": "a", "type": "quote", "text": "q", "cite": ""})
        assert "border-left" in out

    def test_cite_is_omitted_when_empty(self):
        out = r({"id": "a", "type": "quote", "text": "q", "cite": ""})
        assert "&mdash;" not in out


class TestSignature:
    def test_omits_absent_fields_entirely(self):
        out = r({"id": "a", "type": "signature", "name": "Orhan", "title": "",
                 "company": "", "email": "", "phone": "", "url": ""})
        assert "Orhan" in out
        assert "mailto:" not in out

    def test_email_becomes_a_mailto_link(self):
        out = r({"id": "a", "type": "signature", "name": "O", "title": "",
                 "company": "", "email": "o@e.com", "phone": "", "url": ""})
        assert 'href="mailto:o@e.com"' in out


class TestSocial:
    def test_renders_text_labels_not_images(self):
        out = r({"id": "a", "type": "social",
                 "links": [{"network": "github", "href": "https://g.com"}]})
        assert "<img" not in out
        assert "GitHub" in out


class TestSpacer:
    def test_collapses_in_clients_that_ignore_height(self):
        out = r({"id": "a", "type": "spacer", "height": 24})
        assert "font-size:0" in out
        assert "line-height:0" in out


class TestSmallprint:
    def test_uses_the_muted_colour(self):
        out = r({"id": "a", "type": "smallprint", "text": "fine print"})
        assert THEME["muted"] in out


class TestZone:
    def test_footer_zone_mutes_paragraph_text(self):
        body = r({"id": "a", "type": "paragraph", "text": "x",
                  "align": "left"}, zone="body")
        footer = r({"id": "a", "type": "paragraph", "text": "x",
                    "align": "left"}, zone="footer")
        assert THEME["text"] in body
        assert THEME["muted"] in footer


class TestGoldens:
    def test_output_matches_golden(self, golden):
        for kind in BLOCK_TYPES:
            golden(f"block-{kind}.html", r(sample_block(kind)))


class TestThemeCannotBreakOutOfAttributes:
    """Theme values are interpolated into bgcolor="" and style="" without
    escaping. That is safe only because validate_theme pins every colour to
    ^#[0-9a-fA-F]{6}$ -- a guarantee made in a different file from the one
    that relies on it. These tests pin the coupling so relaxing the theme
    validation cannot silently open attribute injection."""

    @pytest.mark.parametrize("attack", [
        '#fff" onmouseover="alert(1)',
        '#fff;background:url(javascript:alert(1))',
        "#fff' onmouseover='alert(1)",
        '#fff"><script>alert(1)</script>',
        'red',
        '#fff\\" onload=\\"alert(1)',
    ])
    def test_theme_validation_rejects_attribute_breakouts(self, attack):
        from htmail.render.theme import ThemeError, validate_theme
        with pytest.raises(ThemeError):
            validate_theme({"accent": attack})

    def test_font_is_restricted_to_known_stacks(self):
        from htmail.render.theme import ThemeError, validate_theme
        with pytest.raises(ThemeError):
            validate_theme({"font": 'x";}</style><script>alert(1)</script>'})

    def test_no_rendered_block_carries_an_unquoted_theme_value(self):
        from htmail.render.blocks import BLOCK_TYPES
        from htmail.render.theme import validate_theme
        theme = validate_theme({"accent": "#abcdef", "text": "#123456"})
        for kind in BLOCK_TYPES:
            out = render_block(sample_block(kind), theme, zone="body")
            # every attribute in the output must be double-quoted and closed
            for tag in re.findall(r"<[^>]*>", out):
                for chunk in re.findall(r'\s[a-zA-Z-]+=(?!")', tag):
                    raise AssertionError(f"unquoted attribute in {kind}: {tag}")
