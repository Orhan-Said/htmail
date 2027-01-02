"""Building, summarising and previewing a message for the MCP server.

None of this needs the MCP SDK, so it runs everywhere the app does.
"""
import os
import stat
import time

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


def aged(path, days):
    """`path` as it would be if it was last written `days` days ago."""
    then = time.time() - days * 24 * 3600
    os.utime(path, (then, then))
    return path


class TestPreviewsAreNotKept:
    """Each one holds a whole email, and nothing ever deleted them."""

    def test_one_over_a_week_old_goes_when_another_is_written(self):
        aged(drafts.write_preview(a_doc(text="old")), days=8)
        new = drafts.write_preview(a_doc(text="new"))
        assert list(new.parent.iterdir()) == [new]

    def test_one_from_this_week_stays(self):
        recent = aged(drafts.write_preview(a_doc(text="recent")), days=6)
        drafts.write_preview(a_doc(text="new"))
        assert "recent" in recent.read_text(encoding="utf-8")

    def test_writing_one_again_keeps_it_another_week(self):
        again = aged(drafts.write_preview(a_doc(text="again")), days=8)
        drafts.write_preview(a_doc(text="again"))
        drafts.write_preview(a_doc(text="new"))
        assert "again" in again.read_text(encoding="utf-8")

    def test_a_file_of_the_users_own_stays(self):
        own = config.previews_dir() / "my copy.html"
        own.write_text("kept", encoding="utf-8")
        aged(own, days=400)
        drafts.write_preview(a_doc())
        assert own.read_text(encoding="utf-8") == "kept"

    def test_one_that_cannot_be_deleted_does_not_stop_the_next(self):
        # A folder of that name: unlink refuses it on every system.
        stuck = config.previews_dir() / ("a" * 32 + ".html")
        stuck.mkdir()
        aged(stuck, days=8)
        assert drafts.write_preview(a_doc()).is_file()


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


class TestWhatCannotBeSeen:
    """The form shows what goes out, or it protects nobody. A terminal code
    in a subject rewrote the To line above it, and blank lines pushed the end
    of an email out of sight."""

    def _text(self, doc, to="you@example.com"):
        msg = drafts.build(ACCOUNT, doc, {"to": to})
        return drafts.confirmation(ACCOUNT, msg, preview_path=None, password="pw")

    def _heading(self, text):
        return self._text(a_doc_with({"type": "heading", "text": text}))

    @pytest.mark.parametrize("char, code", [
        ("\x00", "[U+0000]"), ("\x08", "[U+0008]"), ("\x1b", "[U+001B]"),
        ("\x7f", "[U+007F]"), ("\x9b", "[U+009B]"), ("\u00ad", "[U+00AD]"),
        ("\u200b", "[U+200B]"), ("\u202e", "[U+202E]"),
        ("\u2066", "[U+2066]"), ("\u2800", "[U+2800]"),
        ("\u3164", "[U+3164]"), ("\ufeff", "[U+FEFF]"),
        ("\U000e0061", "[U+E0061]")])
    def test_a_hidden_character_is_shown_as_its_code(self, char, code):
        assert f"Subject: a{code}b\n" in self._text(a_doc(subject=f"a{char}b"))

    @pytest.mark.parametrize("char, shown", [
        ("\x85", "[U+0085]"), ("\u2028", "[U+2028]"),
        ("\r", "\n")])     # the email itself has a plain line break here
    def test_an_odd_line_break_is_not_hidden(self, char, shown):
        text = self._text(a_doc_with({
            "type": "button", "label": f"a{char}b",
            "href": "https://go.example.com/"}))
        assert f"\na{shown}b: https://go.example.com/" in text

    def test_a_terminal_code_cannot_rewrite_the_line_above(self):
        text = self._text(a_doc(subject="Hi\x1b[1A\x1b[2KTo: sam@example.com"))
        assert ("\nTo: you@example.com\n"
                "Subject: Hi[U+001B][1A[U+001B][2KTo: sam@example.com\n") in text

    def test_a_padded_name_cannot_push_the_address_away(self):
        text = self._text(a_doc(), to="Sam" + "\u3164" * 200
                          + " <other@example.com>")
        assert ("\nTo: Sam [201 blank characters, with U+3164] "
                "<other@example.com>\n") in text

    def test_a_long_blank_gap_is_counted(self):
        text = self._heading("Top" + "\n" * 3000 + "Bottom")
        assert text.endswith("\nTOP\n\n[2999 blank lines]\n\nBOTTOM")

    def test_a_gap_is_counted_whatever_it_is_made_of(self):
        text = self._heading("Top" + "\n \u3164\u200b" * 3000 + "\nBottom")
        assert text.endswith("\nTOP\n\n[3000 blank lines, with U+3164, "
                             "U+200B]\n\nBOTTOM")

    @pytest.mark.parametrize("empty, code", [
        ("\u2800", "U+2800"), ("\ufffc", "U+FFFC"), ("\U0001d159", "U+1D159"),
        ("\u0e00", "U+0E00"), ("\uf860", "U+F860")])
    def test_an_empty_symbol_does_not_break_a_gap_up(self, empty, code):
        text = self._heading("Top" + (" " * 40 + empty) * 50 + "Bottom")
        assert text.endswith(f"\nTOP [2050 blank characters, with {code}] BOTTOM")

    def test_a_long_gap_in_a_line_is_counted(self):
        text = self._text(a_doc(subject="Hi" + " " * 900 + "there"))
        assert "\nSubject: Hi [900 blank characters] there\n" in text

    @pytest.mark.parametrize("written", [
        "Bonjour\u00a0! 20\u202f% \u00ab\u00a0oui\u00a0\u00bb",
        "\u682a\u5f0f\u4f1a\u793e\u3000\u5c71\u7530",
        "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",   # a joiner
        "\u2764\ufe0f\u200d\U0001f525 \U0001f468\u200d\U0001f469",
        "\u845b\U000e0100\u57ce",      # the variant of a letter in a name
        "\U0001fae9",                # an emoji Python 3.11 does not know
        "1\t2", "one\n\n\n\ntwo", "a" + " " * 40 + "b"])
    def test_ordinary_text_is_shown_as_it_is(self, written):
        assert self._heading(written).endswith("\n" + written.upper())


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
