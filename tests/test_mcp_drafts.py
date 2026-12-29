"""Building, summarising and previewing a message for the MCP server.

None of this needs the MCP SDK, so it runs everywhere the app does.
"""
import stat

import pytest

from htmail import config
from htmail.mail.message import MessageError
from htmail.mcp_server import drafts
from htmail.render.document import DocumentError

ACCOUNT = {"id": "acct-1", "label": "Work", "host": "smtp.example.com",
           "port": 587, "user": "me", "from_addr": "me@example.com",
           "display_name": "Me Myself", "security": "starttls"}


def a_doc(subject="Quarterly notes", text="Hello **there**."):
    return {"version": 1, "subject": subject, "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": text}]},
            "footer": {"blocks": []}}


class TestBuild:
    def test_identity_comes_from_the_account(self):
        msg = drafts.build(ACCOUNT, a_doc(), {"to": "you@example.com"})
        assert str(msg["From"]) == "Me Myself <me@example.com>"
        assert str(msg["To"]) == "you@example.com"

    def test_subject_comes_from_the_document(self):
        msg = drafts.build(ACCOUNT, a_doc(subject="From the doc"),
                           {"to": "you@example.com"})
        assert str(msg["Subject"]) == "From the doc"

    @pytest.mark.parametrize("key", ["from_addr", "display_name",
                                     "subject", "x"])
    def test_options_outside_the_list_are_refused(self, key):
        with pytest.raises(MessageError, match=f"unknown option '{key}'"):
            drafts.build(ACCOUNT, a_doc(),
                         {"to": "you@example.com", key: "x"})

    def test_threading_options_pass_through(self):
        msg = drafts.build(ACCOUNT, a_doc(), {
            "to": "you@example.com", "in_reply_to": "<p@example.com>",
            "references": ["<r@example.com>"]})
        assert str(msg["In-Reply-To"]) == "<p@example.com>"
        assert str(msg["References"]) == "<r@example.com> <p@example.com>"

    def test_a_recipient_is_required(self):
        with pytest.raises(MessageError, match="a recipient is required"):
            drafts.build(ACCOUNT, a_doc(), {"to": ""})

    def test_an_invalid_document_names_the_path(self):
        doc = a_doc()
        doc["body"]["blocks"][0]["type"] = "marquee"
        with pytest.raises(DocumentError) as caught:
            drafts.build(ACCOUNT, doc, {"to": "you@example.com"})
        assert caught.value.path == "body.blocks[0].type"


class TestConfirmation:
    def _text(self, **options):
        msg = drafts.build(ACCOUNT, a_doc(),
                           {"to": "you@example.com", **options})
        return drafts.confirmation(ACCOUNT, msg, preview_path=None, password="pw")

    def test_shows_who_it_goes_to_and_what_it_says(self):
        text = self._text(cc="cc@example.com", bcc="hidden@example.com")
        assert "From: Me Myself <me@example.com>" in text
        assert "To: you@example.com" in text
        assert "Cc: cc@example.com" in text
        assert "Bcc: hidden@example.com" in text
        assert "Subject: Quarterly notes" in text
        assert "Hello there." in text
        assert "Account: Work -- me on smtp.example.com:587, STARTTLS" in text

    def test_leaves_out_empty_fields(self):
        text = self._text()
        assert "Cc:" not in text
        assert "Bcc:" not in text
        assert "Reply-To:" not in text

    def test_shows_a_reply_to_that_differs_from_the_sender(self):
        assert "Reply-To: other@example.com" in self._text(
            reply_to="other@example.com")

    def test_shows_the_message_it_replies_to(self):
        assert "In-Reply-To: <p@example.com>" in self._text(
            in_reply_to="<p@example.com>")

    def test_shows_the_reference_chain(self):
        text = self._text(in_reply_to="<p@example.com>",
                          references=["<g@example.com>"])
        assert "References: <g@example.com> <p@example.com>" in text


    def test_is_identical_for_identical_input(self):
        # The SDK pins a confirmation to the exact question text, so a
        # per-build Date or Message-ID in it would re-ask on every round.
        assert self._text() == self._text()

    def test_carries_no_date_or_message_id(self):
        text = self._text()
        assert "Message-ID" not in text
        assert "Date:" not in text

    def test_names_the_html_preview(self, tmp_path):
        msg = drafts.build(ACCOUNT, a_doc(), {"to": "you@example.com"})
        preview = tmp_path / "p.html"
        text = drafts.confirmation(ACCOUNT, msg, preview_path=preview,
                                   password="pw")
        assert f"HTML version: {preview.as_uri()}" in text

    def test_shows_a_long_body_in_full(self):
        long_text = "word " * 3000 + "the-very-last-words"
        msg = drafts.build(ACCOUNT, a_doc(text=long_text),
                           {"to": "you@example.com"})
        text = drafts.confirmation(ACCOUNT, msg, preview_path=None, password="pw")
        assert text.endswith("the-very-last-words")
        assert text.split().count("word") == 3000


class TestPreview:
    def test_writes_a_private_file_under_home(self):
        path = drafts.write_preview(a_doc())
        assert path.parent == config.home() / "previews"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700

    def test_blocks_scripts_and_referrers(self):
        html = drafts.write_preview(a_doc()).read_text(encoding="utf-8")
        assert ('<meta http-equiv="Content-Security-Policy" '
                "content=\"default-src 'none'; img-src https: data:; "
                "style-src 'unsafe-inline'; base-uri 'none'; "
                "form-action 'none'\">") in html
        assert '<meta name="referrer" content="no-referrer">' in html
        assert "Hello <strong>there</strong>." in html

    def test_same_document_same_file(self):
        assert drafts.write_preview(a_doc()) == drafts.write_preview(a_doc())

    def test_different_document_different_file(self):
        assert (drafts.write_preview(a_doc(text="one"))
                != drafts.write_preview(a_doc(text="two")))


def a_doc_with(*blocks):
    doc = a_doc()
    doc["body"]["blocks"] = [{"id": f"b{i}", **block}
                             for i, block in enumerate(blocks)]
    return doc


class TestLinksAndImages:
    """Everything a recipient can click or that loads from elsewhere, listed
    in full, because the plain-text part names neither images nor the
    targets of inline links."""

    def _text(self, doc):
        msg = drafts.build(ACCOUNT, doc, {"to": "you@example.com"})
        return drafts.confirmation(ACCOUNT, msg, preview_path=None, password="pw")

    def test_lists_an_image_with_no_alt_text(self):
        text = self._text(a_doc_with(
            {"type": "image", "src": "https://img.example.com/pixel.png"}))
        assert "- image: https://img.example.com/pixel.png" in text

    def test_lists_the_target_of_an_inline_link(self):
        text = self._text(a_doc_with(
            {"type": "paragraph",
             "text": "Read [the notes](https://notes.example.com/q3)."}))
        assert "- link: https://notes.example.com/q3" in text

    def test_lists_buttons_and_image_links(self):
        text = self._text(a_doc_with(
            {"type": "button", "label": "Go",
             "href": "https://go.example.com/"},
            {"type": "image", "src": "https://img.example.com/a.png",
             "alt": "A", "href": "https://img.example.com/full"}))
        assert "- link: https://go.example.com/" in text
        assert "- image: https://img.example.com/a.png" in text
        assert "- link: https://img.example.com/full" in text

    def test_lists_a_link_at_the_end_of_a_long_body(self):
        text = self._text(a_doc_with(
            {"type": "paragraph", "text": "word " * 2000},
            {"type": "paragraph",
             "text": "[late](https://late.example.com/at-the-end)"}))
        assert "- link: https://late.example.com/at-the-end" in text

    def test_lists_each_address_once_in_order(self):
        text = self._text(a_doc_with(
            {"type": "button", "label": "A", "href": "https://a.example.com/"},
            {"type": "button", "label": "B", "href": "https://b.example.com/"},
            {"type": "button", "label": "A", "href": "https://a.example.com/"}))
        assert text.count("- link: https://a.example.com/") == 1
        assert (text.index("https://a.example.com/")
                < text.index("https://b.example.com/"))

    def test_says_so_when_there_are_none(self):
        assert "Links and images: none" in self._text(a_doc())


class TestAccountVersion:
    def test_is_stable_for_the_same_account_and_password(self):
        assert (drafts.account_version(ACCOUNT, "pw")
                == drafts.account_version(dict(ACCOUNT), "pw"))

    def test_changes_with_the_password(self):
        assert (drafts.account_version(ACCOUNT, "pw")
                != drafts.account_version(ACCOUNT, "other"))

    @pytest.mark.parametrize("field, value", [
        ("user", "someone"), ("host", "smtp.other.example"), ("port", 465),
        ("security", "tls"), ("from_addr", "x@example.com")])
    def test_changes_with_any_account_field(self, field, value):
        assert (drafts.account_version(ACCOUNT, "pw")
                != drafts.account_version({**ACCOUNT, field: value}, "pw"))

    def test_is_twelve_hex_characters(self):
        version = drafts.account_version(ACCOUNT, "pw")
        assert len(version) == 12
        int(version, 16)


class TestImagesMustBeHttps:
    """cid: images name a part the app attaches; nothing here attaches one,
    so the image would arrive broken."""

    def test_build_refuses_a_cid_image(self):
        doc = a_doc_with({"type": "image", "src": "cid:logo"})
        with pytest.raises(DocumentError) as caught:
            drafts.build(ACCOUNT, doc, {"to": "you@example.com"})
        assert caught.value.path == "body.blocks[0].src"
        assert "https" in str(caught.value)

    def test_the_path_names_the_zone_and_position(self):
        doc = a_doc()
        doc["footer"]["blocks"] = [
            {"id": "f0", "type": "divider"},
            {"id": "f1", "type": "image", "src": "cid:x"}]
        with pytest.raises(DocumentError) as caught:
            drafts.validate(doc)
        assert caught.value.path == "footer.blocks[1].src"

    def test_https_images_pass(self):
        doc = a_doc_with({"type": "image",
                          "src": "https://img.example.com/a.png"})
        assert drafts.validate(doc)["body"]["blocks"][0]["src"] == (
            "https://img.example.com/a.png")
