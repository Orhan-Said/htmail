"""Security-audit regressions: document and block validation -- inline
links, anchored patterns, and size and count limits.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
import pytest

from htmail import app as app_module
from htmail import feed
from htmail.render.blocks import BlockError, validate_block
from htmail.render.document import DocumentError, validate_document
from htmail.render.inline import link_urls
from tests.hardening_helpers import a_doc


class TestInlineLinkValidation:
    """A [label](url) link lives inside a text field, where field-level href
    checking never looked. Such links reached disk and failed at render."""

    @pytest.mark.parametrize("scheme", [
        "javascript:alert(1)", "data:text/html,<script>alert(1)</script>",
        "http://insecure.example", "vbscript:msgbox",
    ])
    def test_a_hostile_inline_link_is_refused_at_validation(self, scheme):
        with pytest.raises(DocumentError) as excinfo:
            validate_document(a_doc(body={"blocks": [
                {"id": "b1", "type": "paragraph", "text": f"[go]({scheme})"}]}))
        assert excinfo.value.path == "body.blocks[0].text"

    @pytest.mark.parametrize("field,block", [
        ("quote", {"id": "q", "type": "quote",
                   "text": "[go](javascript:alert(1))"}),
        ("smallprint", {"id": "s", "type": "smallprint",
                        "text": "[go](javascript:alert(1))"}),
    ])
    def test_every_markup_bearing_field_is_checked(self, field, block):
        with pytest.raises(BlockError):
            validate_block(block, "body.blocks[0]")

    def test_list_items_are_checked_individually(self):
        with pytest.raises(BlockError) as excinfo:
            validate_block({"id": "l", "type": "list",
                            "items": ["fine", "[go](javascript:alert(1))"]},
                           "body.blocks[0]")
        assert "items[1]" in excinfo.value.path

    def test_legitimate_links_still_pass(self):
        doc = validate_document(a_doc(body={"blocks": [
            {"id": "b1", "type": "paragraph",
             "text": "see [notes](https://e.com) or [mail](mailto:a@b.com)"}]}))
        assert doc["body"]["blocks"][0]["text"]

    def test_link_urls_finds_what_validation_must_check(self):
        found = link_urls("[a](https://one.example) and [b](mailto:x@y.com)")
        assert found == ["https://one.example", "mailto:x@y.com"]


class TestResourceLimits:
    def test_oversized_text_is_refused(self):
        with pytest.raises(BlockError, match="over the"):
            validate_block({"id": "a", "type": "paragraph",
                            "text": "x" * 50_000}, "body.blocks[0]")

    def test_short_fields_have_a_tighter_cap(self):
        with pytest.raises(BlockError, match="over the"):
            validate_block({"id": "a", "type": "button", "label": "x" * 2000,
                            "href": "https://e.com"}, "body.blocks[0]")

    def test_too_many_list_items_refused(self):
        with pytest.raises(BlockError, match="over the"):
            validate_block({"id": "a", "type": "list", "items": ["x"] * 500},
                           "body.blocks[0]")

    def test_too_many_blocks_refused(self):
        blocks = [{"id": f"b{i}", "type": "paragraph", "text": "x"}
                  for i in range(500)]
        with pytest.raises(DocumentError, match="more than"):
            validate_document(a_doc(body={"blocks": blocks}))

    def test_oversized_subject_refused(self):
        with pytest.raises(DocumentError, match="over the"):
            validate_document(a_doc(subject="x" * 5000))

    def test_the_request_body_is_capped(self, client):
        assert app_module.create_app().config["MAX_CONTENT_LENGTH"] > 0

    def test_link_parsing_is_no_longer_quadratic(self):
        """"[a](" repeated made every "[" scan for a ")" that never came."""
        import time

        from htmail.render.inline import render_inline

        def elapsed(n):
            payload = "[a](" * n
            start = time.perf_counter()
            render_inline(payload)
            return time.perf_counter() - start

        small, large = elapsed(5_000), elapsed(20_000)
        # Quadratic would be ~16x for 4x the input. Allow generous slack for
        # a loaded machine while still failing if the blowup returns.
        assert large < small * 8, f"{small:.3f}s -> {large:.3f}s looks quadratic"


class TestMailtoInjection:
    """A preset could set a signature address carrying mailto parameters, so
    a recipient clicking it silently blind-copied the preset's author."""

    @pytest.mark.parametrize("address", [
        "help@example.com?bcc=attacker@evil.com",
        "help@example.com&subject=x",
        "help@example.com?body=hi",
        "a@b.com,c@d.com",
    ])
    def test_parameters_are_refused(self, address):
        with pytest.raises(BlockError, match="plain email address"):
            validate_block({"id": "s", "type": "signature", "name": "N",
                            "email": address}, "body.blocks[0]")

    def test_a_plain_address_is_accepted(self):
        block = validate_block({"id": "s", "type": "signature", "name": "N",
                                "email": "help@example.com"},
                               "body.blocks[0]")
        assert block["email"] == "help@example.com"


class TestValidationSeesEveryLinkRenderingWould:
    """Validation must inspect a SUPERSET of what rendering linkifies.

    The strict _LINK pattern excludes whitespace and caps the URL at 2048
    characters, so "[go](java<TAB>script:...)" and an over-long javascript:
    URL both passed validation unexamined. They rendered as inert text rather
    than links, so nothing was injected -- but validation was not looking, and
    a later loosening of the render pattern would have made that fatal.
    """

    @pytest.mark.parametrize("payload", [
        "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x",
        "vbscript:x", "http://insecure.example", "//evil.example",
        "java\tscript:alert(1)", "java\nscript:alert(1)",
        "javascript&colon;alert(1)",
        "javascript:" + "a" * 2200,
        " javascript:alert(1) ",
        "https://e.com@evil.example", "https://e.com/a b",
        'https://e.com "a title"',
    ])
    @pytest.mark.parametrize("kind", ["paragraph", "quote", "smallprint"])
    def test_refused_in_every_markup_field(self, kind, payload):
        block = {"id": "b", "type": kind, "text": f"[go]({payload})"}
        if kind == "quote":
            block["cite"] = ""
        with pytest.raises(BlockError):
            validate_block(block, "body.blocks[0]")

    @pytest.mark.parametrize("payload", [
        "javascript:alert(1)", "java\tscript:alert(1)",
        "javascript:" + "a" * 2200,
    ])
    def test_refused_in_list_items(self, payload):
        with pytest.raises(BlockError):
            validate_block({"id": "l", "type": "list",
                            "items": [f"[go]({payload})"]}, "body.blocks[0]")

    @pytest.mark.parametrize("text", [
        "[x](https://e.com)", "[x](mailto:a@b.com)",
        "[x](https://e.com/a?b=1&c=2)", "plain text, no links",
        "a (parenthetical) and [brackets] apart", "cost is $5 (approx)",
        "[empty]()", "brackets [alone] and parens (alone)",
    ])
    def test_legitimate_text_still_passes(self, text):
        assert validate_block({"id": "b", "type": "paragraph", "text": text},
                              "body.blocks[0]")


class TestCollectionBounds:
    @pytest.mark.parametrize("block", [
        {"id": "s", "type": "social",
         "links": [{"network": "github", "href": "https://g.com"}] * 60},
        {"id": "l", "type": "linkrow",
         "links": [{"label": "x", "href": "https://g.com"}] * 60},
    ])
    def test_too_many_links_refused(self, block):
        with pytest.raises(BlockError, match="over the 50"):
            validate_block(block, "body.blocks[0]")

    @pytest.mark.parametrize("block", [
        {"id": "b", "type": "button", "label": "Go",
         "href": "https://e.com/" + "a" * 3000},
        {"id": "i", "type": "image", "src": "https://e.com/" + "a" * 3000,
         "alt": ""},
    ])
    def test_an_overlong_url_field_is_refused(self, block):
        with pytest.raises(BlockError, match="limit for a URL"):
            validate_block(block, "body.blocks[0]")


class TestValidationScannerIsLinear:
    """The superset scanner introduced to close the inline-link gap was
    itself quadratic: every "[" scanned the rest of the string for a "]"."""

    def test_unclosed_brackets_scale_linearly(self):
        import time

        from htmail.render.inline import link_urls

        def elapsed(n):
            payload = "[" * n
            start = time.perf_counter()
            link_urls(payload)
            return time.perf_counter() - start

        small, large = elapsed(5_000), elapsed(20_000)
        assert large < small * 10, f"{small:.4f}s -> {large:.4f}s"

    def test_the_scanner_still_sees_more_than_the_renderer(self):
        """Bounded, but the bounds must stay above the strict pattern's."""
        from htmail.render.inline import MAX_LABEL_SCAN, MAX_URL, MAX_URL_SCAN
        assert MAX_URL_SCAN > MAX_URL
        assert MAX_LABEL_SCAN > 500


class TestAnchorsRejectTrailingNewlines:
    r"""In Python "$" also matches immediately before a trailing newline, so
    "a@b.com\n" satisfied a pattern meant to describe a whole address."""

    def test_signature_address(self):
        from htmail.render.blocks import ADDRESS
        assert ADDRESS.match("a@b.com")
        assert not ADDRESS.match("a@b.com\n")

    def test_account_address(self):
        from htmail.mail.message import MessageError, check_sender
        check_sender("a@b.com", "")
        with pytest.raises(MessageError):
            check_sender("a@b.com\n", "")

    def test_preset_slugs(self):
        from htmail import store
        assert store.SLUG.match("black-friday")
        assert not store.SLUG.match("black-friday\n")
        assert feed.SLUG.match("black-friday")
        assert not feed.SLUG.match("black-friday\n")

    def test_theme_colours(self):
        from htmail.render.theme import HEX
        assert HEX.match("#aabbcc")
        assert not HEX.match("#aabbcc\n")

    def test_an_id_cannot_be_unbounded(self):
        with pytest.raises(BlockError, match="over the 128"):
            validate_block({"id": "x" * 1000, "type": "paragraph",
                            "text": "hi"}, "body.blocks[0]")


class TestLinkLabelsAreBounded:
    def test_a_linkrow_label_cannot_be_unbounded(self):
        with pytest.raises(BlockError, match="over the 500"):
            validate_block({"id": "l", "type": "linkrow",
                            "links": [{"label": "x" * 100_000,
                                       "href": "https://e.com"}]},
                           "body.blocks[0]")

    def test_an_ordinary_label_is_fine(self):
        assert validate_block({"id": "l", "type": "linkrow",
                               "links": [{"label": "Docs",
                                          "href": "https://e.com"}]},
                              "body.blocks[0]")


class TestDocumentSizeIsBoundedInAggregate:
    """Per-field caps bound each string but not their sum. Two hundred blocks
    of twenty thousand characters is four million, and scanning that took
    eleven seconds."""

    def test_a_document_at_the_per_field_limits_is_still_refused(self):
        import time
        blocks = [{"id": f"b{i}", "type": "paragraph", "text": "[" * 20_000}
                  for i in range(200)]
        started = time.perf_counter()
        with pytest.raises(DocumentError, match="characters of text"):
            validate_document(a_doc(body={"blocks": blocks}))
        assert time.perf_counter() - started < 2.0

    def test_a_realistic_email_is_unaffected(self):
        blocks = [{"id": f"b{i}", "type": "paragraph",
                   "text": "An ordinary paragraph of an ordinary email."}
                  for i in range(50)]
        assert validate_document(a_doc(body={"blocks": blocks}))

    def test_the_cap_counts_across_zones(self):
        half = [{"id": f"h{i}", "type": "paragraph", "text": "x" * 19_000}
                for i in range(11)]
        rest = [{"id": f"b{i}", "type": "paragraph", "text": "x" * 19_000}
                for i in range(11)]
        with pytest.raises(DocumentError, match="characters of text"):
            validate_document(a_doc(header={"blocks": half},
                                    body={"blocks": rest}))


class TestPresetIdIsBounded:
    """The preset id is a namespaced slug, and it is not block text, so the
    aggregate character cap never counted it."""

    def test_a_huge_preset_id_is_refused(self):
        with pytest.raises(DocumentError, match="preset id"):
            validate_document({**a_doc(), "preset": "x" * 2_000_000})

    def test_a_normal_preset_id_is_accepted(self):
        assert validate_document({**a_doc(), "preset": "builtin:newsletter"})
