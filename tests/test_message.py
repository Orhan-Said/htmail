import email
from email import policy

import pytest

from htmail.mail.message import (
    MessageError,
    build_message,
    message_details,
    wire_bytes,
)
from htmail.render.document import validate_document


def a_doc(subject="Hello"):
    return validate_document({
        "version": 1, "subject": subject, "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": [{"id": "b1", "type": "paragraph",
                             "text": "Hi **there**"}]},
        "footer": {"blocks": []},
    })


def opts(**over):
    return {"from_addr": "me@example.com", "display_name": "Me",
            "to": "you@example.com", "cc": "", "bcc": "",
            "subject": "Hello", "reply_to": "", "in_reply_to": "",
            "references": [], **over}


def types(msg):
    return [p.get_content_type() for p in msg.walk()]


class TestStructure:
    def test_plain_message_is_multipart_alternative(self):
        msg = build_message(a_doc(), opts())
        assert types(msg) == ["multipart/alternative", "text/plain",
                              "text/html"]

    def test_text_part_comes_first(self):
        msg = build_message(a_doc(), opts())
        assert msg.get_payload()[0].get_content_type() == "text/plain"

    def test_inline_image_produces_multipart_related(self):
        msg = build_message(a_doc(), opts(), inline_images=[
            {"cid": "img1", "filename": "a.png", "content_type": "image/png",
             "data": b"\x89PNG"}])
        found = types(msg)
        # related wraps the HTML part, so alternative stays outermost
        assert found[0] == "multipart/alternative"
        assert "multipart/related" in found
        assert "image/png" in found

    def test_attachment_produces_multipart_mixed(self):
        msg = build_message(a_doc(), opts(), attachments=[
            {"filename": "a.pdf", "content_type": "application/pdf",
             "data": b"%PDF"}])
        assert types(msg)[0] == "multipart/mixed"
        assert "application/pdf" in types(msg)

    def test_both_nests_mixed_around_related(self):
        msg = build_message(a_doc(), opts(),
                            inline_images=[{"cid": "i", "filename": "a.png",
                                            "content_type": "image/png",
                                            "data": b"\x89PNG"}],
                            attachments=[{"filename": "a.pdf",
                                          "content_type": "application/pdf",
                                          "data": b"%PDF"}])
        found = types(msg)
        assert found[0] == "multipart/mixed"
        assert "multipart/related" in found
        assert "multipart/alternative" in found

    def test_inline_image_carries_a_matching_content_id(self):
        msg = build_message(a_doc(), opts(), inline_images=[
            {"cid": "img1", "filename": "a.png", "content_type": "image/png",
             "data": b"\x89PNG"}])
        cids = [p["Content-ID"] for p in msg.walk() if p["Content-ID"]]
        assert cids == ["<img1>"]


class TestHeaders:
    def test_from_uses_the_display_name(self):
        msg = build_message(a_doc(), opts())
        assert msg["From"] == "Me <me@example.com>"

    def test_from_omits_an_empty_display_name(self):
        msg = build_message(a_doc(), opts(display_name=""))
        assert msg["From"] == "me@example.com"

    def test_cc_and_bcc_are_set_when_present(self):
        msg = build_message(a_doc(), opts(cc="c@e.com", bcc="b@e.com"))
        assert msg["Cc"] == "c@e.com"
        assert msg["Bcc"] == "b@e.com"

    def test_empty_cc_header_is_absent_not_blank(self):
        msg = build_message(a_doc(), opts())
        assert msg["Cc"] is None

    def test_reply_to_defaults_to_the_from_address(self):
        msg = build_message(a_doc(), opts())
        assert msg["Reply-To"] == "me@example.com"

    def test_recipient_is_required(self):
        with pytest.raises(MessageError, match="recipient"):
            build_message(a_doc(), opts(to=""))

    def test_subject_may_be_empty_but_header_exists(self):
        msg = build_message(a_doc(), opts(subject=""))
        assert msg["Subject"] == ""


class TestThreading:
    def test_angle_brackets_are_added_when_missing(self):
        msg = build_message(a_doc(), opts(in_reply_to="abc@mail.example"))
        assert msg["In-Reply-To"] == "<abc@mail.example>"

    def test_existing_brackets_are_preserved(self):
        msg = build_message(a_doc(), opts(in_reply_to="<abc@mail.example>"))
        assert msg["In-Reply-To"] == "<abc@mail.example>"

    def test_parent_is_appended_to_the_chain(self):
        msg = build_message(a_doc(), opts(
            in_reply_to="<c@e>", references=["<a@e>", "<b@e>"]))
        assert msg["References"] == "<a@e> <b@e> <c@e>"

    def test_parent_already_in_the_chain_is_not_duplicated(self):
        msg = build_message(a_doc(), opts(
            in_reply_to="<b@e>", references=["<a@e>", "<b@e>"]))
        assert msg["References"] == "<a@e> <b@e>"

    def test_no_threading_headers_when_not_replying(self):
        msg = build_message(a_doc(), opts())
        assert msg["In-Reply-To"] is None
        assert msg["References"] is None


class TestDetails:
    def test_reports_headers_parts_and_size(self):
        details = message_details(build_message(a_doc(), opts()))
        assert details["headers"]["To"] == "you@example.com"
        assert "text/html" in details["parts"]
        assert details["size"] > 0

    def test_bcc_is_not_reported_in_details(self):
        details = message_details(build_message(a_doc(), opts(bcc="b@e.com")))
        assert "Bcc" not in details["headers"]


class TestIdentity:
    """Date is required by RFC 5322 and Message-ID is what a reply threads
    on. Neither was set, so htmail never knew the id of its own sent mail."""

    def test_date_is_set_and_parses(self):
        from email.utils import parsedate_to_datetime
        msg = build_message(a_doc(), opts())
        assert parsedate_to_datetime(msg["Date"]) is not None

    def test_message_id_is_set_on_the_sender_domain(self):
        msg = build_message(a_doc(), opts())
        mid = msg["Message-ID"]
        assert mid.startswith("<") and mid.endswith("@example.com>")

    def test_message_id_does_not_leak_the_local_hostname(self):
        import socket
        msg = build_message(a_doc(), opts())
        assert socket.getfqdn() not in msg["Message-ID"] \
            or socket.getfqdn() == "example.com"

    def test_each_message_gets_a_fresh_id(self):
        first = build_message(a_doc(), opts())["Message-ID"]
        second = build_message(a_doc(), opts())["Message-ID"]
        assert first != second

    def test_a_supplied_id_is_kept(self):
        msg = build_message(a_doc(), opts(message_id="<draft1@example.com>"))
        assert msg["Message-ID"] == "<draft1@example.com>"

    def test_a_supplied_id_gets_brackets(self):
        msg = build_message(a_doc(), opts(message_id="draft1@example.com"))
        assert msg["Message-ID"] == "<draft1@example.com>"

    @pytest.mark.parametrize("bad", ["no-at-sign", "<a b@example.com>",
                                     "<a@b>\r\nBcc: x@evil.test",
                                     "<<a@b>>", "x" * 300 + "@e.com", 42])
    def test_a_malformed_id_is_refused(self, bad):
        with pytest.raises(MessageError, match="message id"):
            build_message(a_doc(), opts(message_id=bad))


class TestWireFidelity:
    """Details and send are separate requests. What details reports has to be
    what send transmits, byte for byte, apart from the Date stamped at the
    moment of sending."""

    def test_same_inputs_and_id_give_identical_bytes(self):
        from htmail.mail.message import wire_bytes
        o = opts(message_id="<same@example.com>")
        first = build_message(a_doc(), o)
        second = build_message(a_doc(), o)
        second.replace_header("Date", first["Date"])
        assert wire_bytes(first) == wire_bytes(second)

    def test_identical_bytes_hold_for_attachments_and_inline_images(self):
        from htmail.mail.message import wire_bytes
        files = {
            "inline_images": [{"cid": "i", "filename": "a.png",
                               "content_type": "image/png", "data": b"\x89PNG"}],
            "attachments": [{"filename": "a.pdf",
                             "content_type": "application/pdf", "data": b"%PDF"}]}
        o = opts(message_id="<same@example.com>")
        first = build_message(a_doc(), o, **files)
        second = build_message(a_doc(), o, **files)
        second.replace_header("Date", first["Date"])
        assert wire_bytes(first) == wire_bytes(second)

    def test_wire_bytes_use_crlf_and_strip_bcc(self):
        from htmail.mail.message import wire_bytes
        raw = wire_bytes(build_message(a_doc(), opts(bcc="hidden@e.com")))
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b"")
        assert b"hidden@e.com" not in raw

    def test_envelope_includes_bcc(self):
        from htmail.mail.message import envelope
        sender, recipients = envelope(build_message(
            a_doc(), opts(cc="c@e.com", bcc="b@e.com")))
        assert sender == "me@example.com"
        assert recipients == ["you@example.com", "c@e.com", "b@e.com"]


class TestDetailsFromTheWire:
    def test_size_is_the_wire_size(self):
        from htmail.mail.message import wire_bytes
        msg = build_message(a_doc(), opts())
        assert message_details(msg)["size"] == len(wire_bytes(msg))

    def test_mime_and_identity_headers_are_shown(self):
        details = message_details(build_message(a_doc(), opts()))
        for name in ("Date", "Message-ID", "MIME-Version", "Content-Type"):
            assert name in details["headers"], name

    def test_bcc_is_reported_separately_from_the_headers(self):
        details = message_details(build_message(a_doc(), opts(bcc="b@e.com")))
        assert "Bcc" not in details["headers"]
        assert details["bcc"] == "b@e.com"
        assert "b@e.com" in details["recipients"]

    def test_message_id_is_reported(self):
        msg = build_message(a_doc(), opts(message_id="<d@example.com>"))
        assert message_details(msg)["message_id"] == "<d@example.com>"

    def test_tree_is_nested(self):
        msg = build_message(a_doc(), opts(), attachments=[
            {"filename": "a.pdf", "content_type": "application/pdf",
             "data": b"%PDF"}])
        tree = message_details(msg)["tree"]
        assert tree["type"] == "multipart/mixed"
        alternative, pdf = tree["children"]
        assert alternative["type"] == "multipart/alternative"
        assert [c["type"] for c in alternative["children"]] == [
            "text/plain", "text/html"]
        assert pdf["type"] == "application/pdf"
        assert pdf["filename"] == "a.pdf"
        assert pdf["size"] == 4


class TestDetailsShowThePeopleTyped:
    """Python's parser drops the quotes that stray dots need, and up to 3.12
    it puts a space between the parts of a long name."""

    LONG = ("D\u00e9partement des relations internationales, du d\u00e9veloppement "
            "et de la coop\u00e9ration")
    # The accent is a character of its own, and the first of the second part.
    ACCENT = "e" + "x" * 44 + "\u0301 Lee"

    @pytest.mark.parametrize("option, header", [
        ("to", "To"), ("cc", "Cc"), ("reply_to", "Reply-To")])
    @pytest.mark.parametrize("typed, shown", [
        ("a..b@example.com, Ann <.c@example.com>",
         '"a..b"@example.com, Ann <".c"@example.com>'),
        (f'"{LONG}" <d@example.com>', f'"{LONG}" <d@example.com>'),
        (f"{ACCENT} <e@example.com>", f"{ACCENT} <e@example.com>"),
        ('"Lee, Ann" <ann@example.com>, b@example.com',
         '"Lee, Ann" <ann@example.com>, b@example.com'),
        ("Team: b@example.com, c@example.com;",
         "b@example.com, c@example.com"),
    ])
    def test_a_typed_list(self, option, header, typed, shown):
        details = message_details(build_message(a_doc(), opts(
            **{option: typed})))
        assert details["headers"][header] == shown
        assert [value for name, value in details["header_lines"]
                if name == header] == [shown]

    def test_a_reply_to_that_is_the_from_address(self):
        details = message_details(build_message(a_doc(), opts(
            from_addr='"me, too"@ex\u00e4mple.com', display_name="")))
        assert details["headers"]["Reply-To"] == '"me, too"@ex\u00e4mple.com'
        assert ["Reply-To", '"me, too"@ex\u00e4mple.com'] in (
            details["header_lines"])

    def test_the_headers_keep_the_order_they_are_sent_in(self):
        details = message_details(build_message(a_doc(), opts(
            cc="c@example.com", bcc="b@example.com",
            reply_to="r@example.com")))
        names = ["Date", "Message-ID", "From", "To", "Cc", "Subject",
                 "Reply-To", "MIME-Version", "Content-Type"]
        assert [name for name, _ in details["header_lines"]] == names
        assert list(details["headers"]) == names
        assert details["headers"] == dict(details["header_lines"])

    def test_everything_else_is_read_from_the_bytes(self, monkeypatch):
        from htmail.mail import message
        sent = message.wire_bytes
        monkeypatch.setattr(message, "wire_bytes", lambda msg: sent(msg)
                            .replace(b"Subject: Hello", b"Subject: Changed"))
        details = message_details(build_message(a_doc(), opts()))
        assert details["headers"]["Subject"] == "Changed"
        assert details["headers"]["To"] == "you@example.com"


class TestReferenceChain:
    """The UI always sent references: [], so threading held one reply deep.
    These cover the server side of the field that now feeds it."""

    def test_a_full_chain_is_sent_with_the_parent_last(self):
        msg = build_message(a_doc(), opts(
            in_reply_to="<c@x>", references=["<a@x>", "b@x"]))
        assert msg["References"] == "<a@x> <b@x> <c@x>"

    def test_a_chain_without_a_parent_is_refused_not_dropped(self):
        with pytest.raises(MessageError, match="In reply to"):
            build_message(a_doc(), opts(references=["<a@x>"]))

    @pytest.mark.parametrize("bad", ["<a b@x>", "nothing", "<a@x><b@x>"])
    def test_a_malformed_reference_is_refused(self, bad):
        with pytest.raises(MessageError, match="message id"):
            build_message(a_doc(), opts(in_reply_to="<c@x>",
                                        references=[bad]))

    def test_a_malformed_parent_is_refused(self):
        with pytest.raises(MessageError, match="message id"):
            build_message(a_doc(), opts(in_reply_to="two words@x"))

    def test_duplicates_in_a_pasted_chain_are_dropped(self):
        msg = build_message(a_doc(), opts(
            in_reply_to="<c@x>", references=["<a@x>", "<a@x>", "<b@x>"]))
        assert msg["References"] == "<a@x> <b@x> <c@x>"


class TestSenderDomain:
    """The Message-ID is minted on the sender's domain and has to survive
    every address the account form accepts."""

    def test_an_internationalised_domain_is_minted_in_ascii(self):
        msg = build_message(a_doc(), opts(from_addr="me@exämple.com"))
        assert msg["Message-ID"].endswith("@xn--exmple-cua.com>")

    def test_an_internationalised_domain_survives_details_and_the_wire(self):
        from htmail.mail.message import wire_bytes
        msg = build_message(a_doc(), opts(from_addr="me@exämple.com"))
        details = message_details(msg)
        assert details["headers"]["From"] == "Me <me@exämple.com>"
        assert "me@exämple.com".encode() in wire_bytes(msg)

    def test_an_address_without_a_domain_is_a_message_error(self):
        with pytest.raises(MessageError, match="no domain"):
            build_message(a_doc(), opts(from_addr="nobody"))

    def test_a_domain_idna_cannot_encode_is_a_message_error(self):
        with pytest.raises(MessageError, match="from address"):
            build_message(a_doc(), opts(from_addr="me@" + "a" * 70 + ".com"))

    @pytest.mark.parametrize("bad", ["user@foo>bar.com", "a@b.com, c@d.com",
                                     "me@ex(ample).com"])
    def test_an_address_that_does_not_parse_back_whole_is_refused(self, bad):
        with pytest.raises(MessageError, match="from address"):
            build_message(a_doc(), opts(from_addr=bad))

    def test_a_non_ascii_local_part_with_a_name_is_a_message_error(self):
        """The stdlib cannot write that pair into a header; formataddr used
        to raise UnicodeEncodeError, which surfaced as a bare codec error."""
        with pytest.raises(MessageError, match="display name"):
            build_message(a_doc(), opts(from_addr="jos\u00e9@example.com"))

    def test_the_from_header_names_exactly_the_account_address(self):
        msg = build_message(a_doc(), opts(display_name="Real Person "
                                          "<attacker@evil.com>"))
        assert msg["From"].addresses[0].addr_spec == "me@example.com"


class TestTheSenderReadsBackWhole:
    """build_message and the account form share check_sender, so every
    address that saves can be sent from, and the From header, the envelope
    and details all name the same mailbox."""

    @pytest.mark.parametrize("bad", ["me@a..com", "me@example.com.",
                                     "me@.example.com"])
    @pytest.mark.parametrize("display", ["Me", ""])
    def test_an_empty_domain_part_is_a_message_error(self, bad, display):
        """With a name the parser raised HeaderParseError, which is not a
        ValueError, so it escaped as a 500. Without one the message went out
        with an empty envelope sender and details showed From: <>."""
        with pytest.raises(MessageError, match="from address"):
            build_message(a_doc(), opts(from_addr=bad, display_name=display))

    @pytest.mark.parametrize("bad", ["a\x00b@example.com", "a\x7fb@example.com"])
    def test_a_control_character_in_the_address_is_refused(self, bad):
        with pytest.raises(MessageError, match="control character"):
            build_message(a_doc(), opts(from_addr=bad, display_name=""))

    def test_a_control_character_in_the_name_is_refused(self):
        with pytest.raises(MessageError, match="control character"):
            build_message(a_doc(), opts(display_name="Me\x00"))

    def test_a_quoted_local_part_is_sent_as_written(self):
        from htmail.mail.message import envelope
        msg = build_message(a_doc(), opts(from_addr='"foo,bar"@example.com'))
        assert envelope(msg)[0] == '"foo,bar"@example.com'
        assert msg["From"].addresses[0].addr_spec == '"foo,bar"@example.com'

    def test_an_address_that_reads_back_differently_is_refused(self):
        with pytest.raises(MessageError, match="foo@example.com"):
            build_message(a_doc(), opts(from_addr='"foo"@example.com'))

    def test_a_non_ascii_local_part_without_a_name_still_sends(self):
        from htmail.mail.message import envelope
        msg = build_message(a_doc(), opts(from_addr="jos\u00e9@example.com",
                                          display_name=""))
        assert envelope(msg)[0] == "jos\u00e9@example.com"

    def test_check_sender_bounds_both_fields(self):
        from htmail.mail.message import MAX_ADDRESS_FIELD, check_sender
        long_address = "a" * MAX_ADDRESS_FIELD + "@example.com"
        with pytest.raises(MessageError, match="limit"):
            check_sender(long_address, "")
        with pytest.raises(MessageError, match="limit"):
            check_sender("me@example.com", "N" * (MAX_ADDRESS_FIELD + 1))

    @pytest.mark.parametrize("bad", ["me@l\u00a8ou.com",
                                     "me@" + "a" * 60 + ".b" * 100 + ".com"])
    def test_an_address_whose_message_id_cannot_be_made_is_refused(self, bad):
        """The idna codec maps a spacing diaeresis to a space, and a long
        domain makes an id over the length limit. Both passed the From
        check and then failed every Details and Send minting the id."""
        from htmail.mail.message import check_sender
        with pytest.raises(MessageError, match="message id"):
            check_sender(bad, "")

    def test_a_domain_literal_is_refused_on_every_python(self, monkeypatch):
        """Newer patch releases' getaddresses refuse me@[1.2.3.4]; 3.11.9's
        accepts it, and CI's macOS 3.11 job saved the account. Stand in
        the older parser here, so the refusal cannot depend on it."""
        from htmail.mail import message
        monkeypatch.setattr(message, "getaddresses",
                            lambda fields: [("", f) for f in fields])
        with pytest.raises(MessageError, match="domain literal"):
            message.check_sender("me@[1.2.3.4]", "")
        message.check_sender("me@example.com", "")

    def test_a_c1_control_in_the_name_is_refused(self):
        from htmail.mail.message import check_sender
        with pytest.raises(MessageError, match="control character"):
            check_sender("me@example.com", "A\u0085B")
        with pytest.raises(MessageError, match="control character"):
            build_message(a_doc(), opts(display_name="A\u009fB"))

    def test_a_name_that_cannot_be_encoded_is_a_message_error(self):
        """A lone surrogate built an Address, then failed writing the From
        header with a bare codec error on every Details and Send."""
        from htmail.mail.message import check_sender
        with pytest.raises(MessageError, match="display name"):
            check_sender("me@example.com", "A\ud800")
        with pytest.raises(MessageError, match="display name"):
            build_message(a_doc(), opts(display_name="A\ud800"))

    def test_check_sender_accepts_an_ordinary_pair(self):
        from htmail.mail.message import check_sender
        assert check_sender("me@example.com", "Me") is None


class TestSuppliedIdDomain:
    def test_an_id_on_another_domain_is_refused(self):
        with pytest.raises(MessageError, match="domain"):
            build_message(a_doc(), opts(message_id="<d@elsewhere.test>"))

    def test_the_domain_comparison_ignores_case(self):
        msg = build_message(a_doc(), opts(message_id="<d@EXAMPLE.com>"))
        assert msg["Message-ID"] == "<d@EXAMPLE.com>"

    def test_an_internationalised_sender_accepts_its_own_minted_id(self):
        o = opts(from_addr="me@exämple.com")
        minted = build_message(a_doc(), o)["Message-ID"]
        again = build_message(a_doc(), {**o, "message_id": minted})
        assert again["Message-ID"] == minted


# A mail saved to a file: headers, an empty line, a text with CRLF endings, a
# byte above 127 and a line longer than SMTP allows.
SAVED_MAIL = (b"From: a@example.com\r\nSubject: Saved\r\n\r\n"
              b"Caf\xe9\r\n" + b"x" * 2000 + b"\r\n")


def an_upload(content_type):
    return {"filename": "saved.eml", "content_type": content_type,
            "data": SAVED_MAIL}


def last_part(msg, parser_policy=policy.default):
    sent = email.message_from_bytes(wire_bytes(msg), policy=parser_policy)
    return list(sent.walk())[-1]


class TestAttachedMailAndMultipartFiles:
    """Base64 is forbidden for message/rfc822, partial and external-body
    (RFC 2046 5.2) and for multipart/* (RFC 2045 6.4), so such a file has to
    travel as plain bytes."""

    @pytest.mark.parametrize("parser_policy",
                             [policy.default, policy.compat32],
                             ids=["default", "compat32"])
    @pytest.mark.parametrize("content_type", [
        "message/rfc822", "MESSAGE/RFC822", "message/global",
        "message/partial", "message/delivery-status",
        "multipart/related; boundary=x", "multipart/mixed",
        "message", "multipart",
        # The header parser decodes and tidies these into the types above.
        "=?utf-8?q?message?=/rfc822", "=?utf-8?q?message/rfc822?=",
        "(c)message/rfc822", "message(c)/rfc822", "message (c) /rfc822",
        "(c) multipart/mixed"])
    def test_it_is_sent_as_the_file_it_was(self, content_type,
                                           parser_policy):
        msg = build_message(a_doc(), opts(),
                            attachments=[an_upload(content_type)])
        last = last_part(msg, parser_policy)
        assert last.get_content_type() == "application/octet-stream"
        assert last.get_filename() == "saved.eml"
        assert last.get_payload(decode=True) == SAVED_MAIL

    @pytest.mark.parametrize("content_type", [
        "text/plain", "application/pdf", "image/png"])
    def test_other_types_stay(self, content_type):
        msg = build_message(a_doc(), opts(),
                            attachments=[an_upload(content_type)])
        assert last_part(msg).get_content_type() == content_type

    def test_an_inline_image_keeps_its_id_and_bytes(self):
        msg = build_message(a_doc(), opts(), inline_images=[
            {**an_upload("message/rfc822"), "cid": "img1"}])
        last = last_part(msg)
        assert last.get_content_type() == "application/octet-stream"
        assert last["Content-ID"] == "<img1>"
        assert last.get_payload(decode=True) == SAVED_MAIL

    def test_details_list_the_file_with_its_name_and_size(self):
        msg = build_message(a_doc(), opts(),
                            attachments=[an_upload("message/rfc822")])
        attached = message_details(msg)["tree"]["children"][-1]
        assert attached == {"type": "application/octet-stream",
                            "filename": "saved.eml",
                            "size": len(SAVED_MAIL)}
