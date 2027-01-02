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


class TestHiddenDestination:
    """An address that reads as one site and opens another, or has something
    in it that nobody can see. Browsers drop line breaks and tabs from an
    address, and so does urlparse."""

    @pytest.mark.parametrize("url, code, written", [
        ("https://www.example.com\n.evil.example/login", "U+000A", "%0A"),
        ("https://www.example.com\r\n.evil.example/login", "U+000D", "%0D"),
        ("https://www.example.com\t\t.evil.example/login", "U+0009", "%09"),
        ("https://example.com/\x1b[2Ka", "U+001B", "%1B"),
        ("https://example.com/a\u00a0b", "U+00A0", "%C2%A0"),
        ("https://example.com/a\u200bb", "U+200B", "%E2%80%8B"),
        ("https://example.com/\u202egnp.exe", "U+202E", "%E2%80%AE"),
        # A letter and symbols drawn as nothing, then a code point with no
        # character, and one for private use.
        ("https://example.com/a\u3164b", "U+3164", "%E3%85%A4"),
        ("https://example.com/a\u2800b", "U+2800", "%E2%A0%80"),
        ("https://example.com/a\ufffcb", "U+FFFC", "%EF%BF%BC"),
        ("https://example.com/a\U0001d159b", "U+1D159", "%F0%9D%85%99"),
        ("https://example.com/a\u0e00b", "U+0E00", "%E0%B8%80"),
        ("https://example.com/a\uf860b", "U+F860", "%EF%A1%A0"),
        ("https://example.com/a\U000e0061b", "U+E0061", "%F3%A0%81%A1"),
        # A heart needs this one, so removing it would break the link.
        ("https://example.com/\u2764\ufe0f", "U+FE0F", "%EF%B8%8F"),
        ("mailto:ann\u200b@example.com", "U+200B", "%E2%80%8B"),
    ])
    def test_an_invisible_character_is_refused_with_its_code(
            self, url, code, written):
        with pytest.raises(InvalidURL) as caught:
            validate_url(url, schemes=LINK_SCHEMES)
        assert f"an invisible character, {code} in Unicode" in str(caught.value)
        assert str(caught.value).endswith(f"remove it, or write it as {written}")

    @pytest.mark.parametrize("schemes", [LINK_SCHEMES, IMAGE_SCHEMES])
    def test_a_space_is_refused_with_the_way_to_write_it(self, schemes):
        with pytest.raises(InvalidURL, match="there is a space .* as %20$"):
            validate_url("https://example.com/my file.png", schemes=schemes)

    @pytest.mark.parametrize("url", [
        "https://www.example.com@evil.example/",
        "https://www.example.com:443@evil.example/login",
        "https://user:password@example.com/",
        "https://evil.example\\@www.example.com/",
    ])
    def test_a_name_in_front_of_the_site_is_refused(self, url):
        with pytest.raises(InvalidURL, match="@ in front of the site"):
            validate_url(url, schemes=LINK_SCHEMES)

    @pytest.mark.parametrize("url", [
        "https://example.com/@ann",
        "https://example.com/?to=ann@example.com",
        "https://example.com/#ann@example.com",
        "https://example.com/my%20file.pdf",
        "https://müller.example/şəkərbura",
        "https://example.com/\U0001fae9",    # an emoji Python 3.11 does not know
    ])
    def test_an_address_that_hides_nothing_is_accepted(self, url):
        assert validate_url(url, schemes=LINK_SCHEMES) == url

    def test_text_that_is_no_link_is_still_told_so(self):
        # Not that it has a space: writing that as %20 would not help.
        with pytest.raises(InvalidURL, match="missing scheme"):
            validate_url("a note", schemes=LINK_SCHEMES)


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
