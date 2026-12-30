"""Caps that existed but did not bind, and shapes that were never checked.

The recurring shape here: a limit is added, a regression test is written
against the field that motivated it, and the same content carried in a
neighbouring field walks straight past. Each test below is written against the
field that got missed, not the one that got fixed.
"""
import time
from typing import ClassVar

import pytest

from htmail import feed
from htmail.mail.message import MAX_ADDRESS_FIELD, MessageError, build_message
from htmail.render.blocks import MAX_ITEMS, MAX_TEXT, BlockError, validate_block
from htmail.render.document import (
    MAX_DOCUMENT_CHARS,
    DocumentError,
    validate_document,
)
from htmail.render.inline import LINK_SCHEMES, InvalidURL, validate_url


def a_doc(blocks=(), **over):
    base = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": list(blocks)},
            "footer": {"blocks": []}}
    return {**base, **over}


class TestTheDocumentCapCountsNestedText:
    """The aggregate cap summed only a block's own string values. A list
    block's text lives in `items` and a link row's in `links`, both lists, so
    neither was counted: one list block at its documented per-field caps is
    4,000,000 characters, ten times the whole-document limit. The same
    4,000,000 characters spelled as paragraphs were rejected instantly and took
    27.8 seconds to validate as list items.
    """

    def _list_block(self, item, count=MAX_ITEMS):
        return [{"id": "L", "type": "list", "items": [item] * count}]

    def test_list_items_count_toward_the_document_cap(self):
        item = "a" * MAX_TEXT
        assert len(item) * MAX_ITEMS > MAX_DOCUMENT_CHARS
        with pytest.raises(DocumentError) as caught:
            validate_document(a_doc(self._list_block(item)))
        assert str(MAX_DOCUMENT_CHARS) in str(caught.value).replace(",", "")

    def test_link_labels_and_hrefs_count_too(self):
        links = [{"label": "L" * 500, "href": "https://example.com/"
                  + "p" * 1500} for _ in range(50)]
        blocks = [{"id": f"r{i}", "type": "linkrow", "links": links}
                  for i in range(10)]
        with pytest.raises(DocumentError):
            validate_document(a_doc(blocks))

    def test_the_same_text_is_still_rejected_as_paragraphs(self):
        blocks = [{"id": f"p{i}", "type": "paragraph", "text": "a" * MAX_TEXT}
                  for i in range(30)]
        with pytest.raises(DocumentError):
            validate_document(a_doc(blocks))

    def test_an_ordinary_list_still_validates(self):
        doc = validate_document(
            a_doc(self._list_block("a normal bullet point", count=20)))
        assert len(doc["body"]["blocks"][0]["items"]) == 20

    def test_validation_of_a_document_at_the_cap_stays_quick(self):
        """The cap exists because scanning is not free. `[a](` is the
        worst-case input for the inline-link scanner: 20,000 characters of it
        cost 140ms, so an uncapped four million cost close to half a minute.
        """
        item = "[a](" * (MAX_TEXT // 4)
        blocks = self._list_block(item, count=MAX_ITEMS)
        started = time.perf_counter()
        with pytest.raises(DocumentError):
            validate_document(a_doc(blocks))
        assert time.perf_counter() - started < 2.0

    def test_deep_nesting_is_counted_without_recursion(self):
        """The walk is iterative. A recursive one would have raised
        RecursionError -- an unhandled 500 -- on a deeply nested body. So is
        the error message: repr() of the offending item recursed, and failed
        at 2,000 levels on Python 3.11 and at 20,000 on 3.12."""
        nested = "x"
        for _ in range(100_000):
            nested = [nested]
        blocks = [{"id": "b", "type": "list", "items": nested}]
        with pytest.raises(DocumentError):       # a block error, not a crash
            validate_document(a_doc(blocks))

    def test_an_error_quotes_a_huge_value_briefly(self):
        """The message names the bad value; it does not echo all of it."""
        blocks = [{"id": "b", "type": "list", "items": [["y" * 1000] * 20]}]
        with pytest.raises(DocumentError) as caught:
            validate_document(a_doc(blocks))
        assert len(str(caught.value)) < 300


class TestMailtoParametersAreRefusedEverywhere:
    """blocks.ADDRESS refuses "?" and "&" on the signature email field and
    says why: "a@b.com?bcc=attacker@evil.com" is a link that silently
    blind-copies whoever wrote it. Every other href reaches mailto: through
    validate_url, which only checked that something followed the colon -- so
    the identical string was refused on one field and rendered on all the
    others.
    """

    HOSTILE = "mailto:support@example.com?bcc=attacker@evil.com"

    def test_validate_url_refuses_a_mailto_query(self):
        with pytest.raises(InvalidURL):
            validate_url(self.HOSTILE, schemes=LINK_SCHEMES)

    @pytest.mark.parametrize("block", [
        {"id": "b", "type": "button", "label": "Contact", "href": HOSTILE},
        {"id": "b", "type": "linkrow",
         "links": [{"label": "Contact", "href": HOSTILE}]},
        {"id": "b", "type": "image", "src": "https://e.com/a.png",
         "href": HOSTILE},
        {"id": "b", "type": "signature", "name": "N", "url": HOSTILE},
    ])
    def test_every_href_field_refuses_it(self, block):
        with pytest.raises(BlockError):
            validate_block(block, "b")

    @pytest.mark.parametrize("kind", ["paragraph", "quote", "smallprint"])
    def test_an_inline_link_refuses_it(self, kind):
        with pytest.raises(BlockError):
            validate_block(
                {"id": "b", "type": kind, "text": f"[Contact]({self.HOSTILE})"},
                "b")

    def test_a_list_item_refuses_it(self):
        with pytest.raises(BlockError):
            validate_block(
                {"id": "b", "type": "list",
                 "items": [f"[Contact]({self.HOSTILE})"]}, "b")

    def test_the_signature_field_still_refuses_it(self):
        with pytest.raises(BlockError):
            validate_block(
                {"id": "b", "type": "signature", "name": "N",
                 "email": "support@example.com?bcc=attacker@evil.com"}, "b")

    @pytest.mark.parametrize("url", [
        "mailto:support@example.com",
        "https://example.com/page?utm_source=email&x=1",
    ])
    def test_a_plain_mailto_and_an_https_query_still_pass(self, url):
        assert validate_url(url, schemes=LINK_SCHEMES) == url


class TestEveryCallerSuppliedHeaderIsBounded:
    """to, cc, bcc, subject, in-reply-to and each reference were bounded.
    Reply-To, the remaining caller-controlled address header, was not."""

    def _doc(self):
        return validate_document(a_doc())

    def test_reply_to_is_bounded(self):
        with pytest.raises(MessageError) as caught:
            build_message(self._doc(),
                          {"to": "a@b.co", "from_addr": "c@d.co",
                           "reply_to": "r" * (MAX_ADDRESS_FIELD + 1)})
        assert "reply-to" in str(caught.value)

    def test_reply_to_still_defaults_to_the_sender(self):
        msg = build_message(self._doc(),
                            {"to": "a@b.co", "from_addr": "c@d.co"})
        assert msg["Reply-To"] == "c@d.co"

    @pytest.mark.parametrize("field", ["to", "from_addr", "reply_to"])
    def test_a_non_string_address_is_a_message_error_not_a_crash(self, field):
        options = {"to": "a@b.co", "from_addr": "c@d.co", field: 123}
        with pytest.raises(MessageError):
            build_message(self._doc(), options)


class TestAttachmentShapesAreChecked:
    """Nothing type-checked an attachment entry, so five different malformed
    shapes each came back as an unhandled 500 with a stack trace, where every
    other bad input in the app returns a sentence and a 400."""

    def _account(self, client, token):
        return client.post("/api/accounts", headers=token,
                           json={"label": "l", "host": "h", "port": 587,
                                 "user": "u", "from_addr": "me@e.com"}
                           ).get_json()["account"]["id"]

    @pytest.mark.parametrize("extra", [
        {"attachments": ["oops"]},
        {"attachments": [None]},
        {"attachments": "abc"},
        {"attachments": [{"data": 5}]},
        {"attachments": [{"data": "", "filename": 7}]},
        {"attachments": [{"data": "", "content_type": []}]},
        {"inline_images": [{"data": ""}]},
        {"inline_images": [{"data": "", "cid": 1}]},
        {"inline_images": {"data": ""}},
    ])
    def test_a_malformed_entry_is_a_400_with_a_reason(self, client, token,
                                                      extra):
        account_id = self._account(client, token)
        response = client.post(
            "/api/message/details", headers=token,
            json={"document": a_doc(), "account_id": account_id,
                  "options": {"to": "x@y.co"}, **extra})
        assert response.status_code == 400
        assert response.is_json and response.get_json()["error"]

    def test_a_deeply_nested_body_is_a_400_not_a_500(self, client, token):
        """json.loads recurses, and raised RecursionError past Flask's
        silent=True, which only swallows ValueError. Python 3.14 parses
        100,000 levels without an error, so the depth is well past that."""
        depth = 500_000
        body = '{"document": ' + "[" * depth + "]" * depth + "}"
        response = client.post("/api/render", data=body,
                               headers={**token,
                                        "Content-Type": "application/json"})
        assert response.status_code == 400
        assert "nested" in response.get_json()["error"]

    def test_a_well_formed_attachment_still_works(self, client, token):
        account_id = self._account(client, token)
        response = client.post(
            "/api/message/details", headers=token,
            json={"document": a_doc(), "account_id": account_id,
                  "options": {"to": "x@y.co"},
                  "attachments": [{"data": "aGVsbG8=", "filename": "a.txt"}]})
        assert response.status_code == 200
        assert "text/plain" in response.get_json()["parts"]


class TestAFeedPresetMustBeAnObject:
    """A digest proves the file is the one the manifest named, not that it is
    shaped like a preset. A JSON array passed the digest and reached .items()
    in the caller, so a compromised feed could turn Install into a bare 500."""

    def _entry(self, body):
        import hashlib
        return {"id": "x", "name": "X", "revision": 1, "file": "x.json",
                "sha256": hashlib.sha256(body).hexdigest()}

    @pytest.mark.parametrize("body", [b"[]", b'"text"', b"42", b"null",
                                      b"true"])
    def test_a_non_object_body_is_a_feed_error(self, body):
        class Response:
            headers: ClassVar[dict] = {}
            url = "https://feed.test/x.json"

            def read(self, limit=-1):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with pytest.raises(feed.FeedError) as caught:
            feed.fetch_preset(self._entry(body), "https://feed.test/i.json",
                              opener=lambda request, timeout=None: Response())
        assert "not a JSON object" in str(caught.value)

    def test_the_install_route_reports_it_cleanly(self, client, token,
                                                  monkeypatch):
        from htmail import app as app_module

        body = b"[]"
        entry = self._entry(body)
        manifest = feed.validate_manifest(
            {"schema": 1, "presets": [entry]})
        feed.write_cache(manifest=manifest)

        class Response:
            headers: ClassVar[dict] = {}
            url = "https://feed.test/x.json"

            def read(self, limit=-1):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(app_module, "FEED_OPENER",
                            lambda request, timeout=None: Response())
        response = client.post("/api/feed/install", headers=token,
                               json={"ids": ["x"]})
        assert response.status_code == 502
        assert response.is_json


class TestAFailedCheckStillClosesTheDailyGate:
    """The README promises at most one automatic feed request a day. The
    timestamp was written only after a successful fetch, so an unreachable
    feed was contacted again on every start."""

    def test_a_failed_check_records_the_attempt(self, client, token,
                                                monkeypatch):
        from htmail import app as app_module

        feed.write_cache(last_checked=0, ever_installed=True, auto_check=True)
        assert client.get("/api/feed",
                          headers=token).get_json()["should_check"] is True

        monkeypatch.setattr(
            app_module.feed, "fetch_manifest",
            lambda **kwargs: (_ for _ in ()).throw(feed.FeedError("offline")))
        assert client.post("/api/feed/check",
                           headers=token).status_code == 502

        after = client.get("/api/feed", headers=token).get_json()
        assert after["should_check"] is False
        assert after["last_checked"] > 0

    def test_a_failed_check_does_not_discard_the_cached_manifest(
            self, client, installable, monkeypatch):
        from htmail import app as app_module

        before = feed.read_cache()["manifest"]
        assert before is not None
        monkeypatch.setattr(
            app_module.feed, "fetch_manifest",
            lambda **kwargs: (_ for _ in ()).throw(feed.FeedError("offline")))
        client.post("/api/feed/check", headers=installable)
        assert feed.read_cache()["manifest"] == before
