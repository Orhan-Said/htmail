import pytest

from htmail.render.inline import (
    IMAGE_SCHEMES,
    LINK_SCHEMES,
    InvalidURL,
    render_inline,
    strip_inline,
    validate_url,
)


class TestValidateURL:
    @pytest.mark.parametrize("url", [
        "https://example.com",
        "https://example.com/a?b=1&c=2",
        "mailto:someone@example.com",
    ])
    def test_accepts_allowed_schemes(self, url):
        assert validate_url(url, schemes=LINK_SCHEMES) == url

    @pytest.mark.parametrize("url", [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "http://example.com",
        "//example.com",
        "vbscript:msgbox",
        " javascript:alert(1)",
    ])
    def test_rejects_everything_else(self, url):
        with pytest.raises(InvalidURL):
            validate_url(url, schemes=LINK_SCHEMES)

    def test_http_error_explains_why(self):
        with pytest.raises(InvalidURL, match="https"):
            validate_url("http://example.com", schemes=LINK_SCHEMES)

    def test_cid_allowed_for_images_only(self):
        assert validate_url("cid:img1", schemes=IMAGE_SCHEMES) == "cid:img1"
        with pytest.raises(InvalidURL):
            validate_url("cid:img1", schemes=LINK_SCHEMES)


class TestRenderInline:
    def test_escapes_before_anything_else(self):
        out = render_inline('<script>alert("x")</script>')
        assert "<script>" not in out
        assert "&lt;script&gt;" in out

    def test_escapes_quotes(self):
        assert '"' not in render_inline('say "hi"')

    def test_bold_and_italic(self):
        assert render_inline("**b**") == "<strong>b</strong>"
        assert render_inline("*i*") == "<em>i</em>"

    def test_bold_wins_over_italic_on_double_asterisk(self):
        assert render_inline("**b**") == "<strong>b</strong>"

    def test_link_renders_anchor(self):
        out = render_inline("[label](https://example.com)")
        assert 'href="https://example.com"' in out
        assert ">label</a>" in out

    def test_link_style_is_applied_inline(self):
        out = render_inline("[l](https://e.com)", link_style="color:#1a56db")
        assert 'style="color:#1a56db"' in out

    def test_emphasis_inside_link_label(self):
        out = render_inline("[**bold** label](https://e.com)")
        assert "<strong>bold</strong> label</a>" in out

    def test_markup_in_label_cannot_break_out(self):
        out = render_inline('[<img src=x onerror=alert(1)>](https://e.com)')
        assert "onerror=alert(1)>" not in out
        assert "&lt;img" in out

    def test_ampersand_in_href_is_escaped_but_still_valid(self):
        out = render_inline("[l](https://e.com/?a=1&b=2)")
        assert 'href="https://e.com/?a=1&amp;b=2"' in out

    def test_bad_link_scheme_raises(self):
        with pytest.raises(InvalidURL):
            render_inline("[click](javascript:alert(1))")

    def test_unmatched_asterisks_are_literal(self):
        assert render_inline("2 * 3 * 4") == "2 * 3 * 4"

    def test_plain_text_passes_through(self):
        assert render_inline("just words") == "just words"


class TestStripInline:
    def test_link_becomes_label_and_url(self):
        assert strip_inline("[docs](https://e.com)") == "docs (https://e.com)"

    def test_emphasis_markers_removed(self):
        assert strip_inline("**b** and *i*") == "b and i"

    def test_output_is_not_html_escaped(self):
        assert strip_inline("a < b") == "a < b"


class TestEmphasisGuards:
    """Markers must hug their content, or arithmetic becomes emphasis."""

    def test_spaced_single_asterisks_are_literal(self):
        assert render_inline("2 * 3 * 4") == "2 * 3 * 4"

    def test_spaced_double_asterisks_are_literal(self):
        assert render_inline("2 ** 3 ** 4") == "2 ** 3 ** 4"

    def test_emphasis_still_works_mid_sentence(self):
        assert render_inline("a *b* c") == "a <em>b</em> c"

    def test_bold_still_works_mid_sentence(self):
        assert render_inline("a **b** c") == "a <strong>b</strong> c"

    def test_multiword_emphasis(self):
        assert render_inline("*two words*") == "<em>two words</em>"


class TestSchemeSmuggling:
    """Inputs crafted to slip a scheme past validation."""

    @pytest.mark.parametrize("url", [
        "java\tscript:alert(1)",      # urlsplit drops tab/newline, as browsers do
        "java\nscript:alert(1)",
        "jav\rascript:alert(1)",
        "\x00javascript:alert(1)",
        " \t\n javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "\\\\evil.com",
        "https:evil",                 # right scheme, no host
        "https:",
        "mailto:",
    ])
    def test_rejected(self, url):
        with pytest.raises(InvalidURL):
            validate_url(url, schemes=LINK_SCHEMES)

    def test_returns_the_value_it_validated_not_the_raw_input(self):
        assert validate_url("  https://e.com  ",
                            schemes=LINK_SCHEMES) == "https://e.com"

    def test_cid_needs_a_target(self):
        with pytest.raises(InvalidURL):
            validate_url("cid:", schemes=IMAGE_SCHEMES)


class TestNoBreakout:
    """No input may produce a tag or attribute other than the three we emit."""

    ATTEMPTS = (
        '<script>alert(1)</script>',
        '[x](https://e.com" onmouseover="alert(1))',
        '[x](https://e.com&quot; onmouseover=&quot;alert(1))',
        '**<img src=x onerror=alert(1)>**',
        '[<svg onload=alert(1)>](https://e.com)',
        '*</td><td onmouseover=alert(1)>*',
        '[a](https://e.com)</a><script>alert(1)</script>',
        '</a></td></table><script>alert(1)</script>',
        '[x](https://e.com\\") autofocus onfocus=alert(1) x=\\")',
    )

    @pytest.mark.parametrize("attempt", ATTEMPTS)
    def test_only_our_tags_survive(self, attempt):
        import re
        out = render_inline(attempt, link_style="color:#000")
        tags = set(re.findall(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)", out))
        assert tags <= {"strong", "em", "a"}, out

    @pytest.mark.parametrize("attempt", ATTEMPTS)
    def test_no_event_handler_lands_inside_a_tag(self, attempt):
        import re
        out = render_inline(attempt, link_style="color:#000")
        for tag in re.findall(r"<[^>]*>", out):
            assert not re.search(r"\son[a-z]+\s*=", tag), tag
