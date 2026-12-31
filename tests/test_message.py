import pytest

from htmail.mail.message import (
    MessageError,
    build_message,
    envelope,
    message_details,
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


@pytest.mark.parametrize("field", ["to", "cc", "bcc"])
@pytest.mark.parametrize("typed", [
    "a@x.com; b@x.com", "Ann <a@x.com>; Bob <b@x.com>", "a@x.com; bob",
    "a@x.com b@x.com", "<a@x.com><b@x.com>", "a@x.com/b@x.com",
    "j@work <j@x.com>",
    # An address typed in quotes must not stand in for a lost one.
    '"ann@x.com", bob@x.com cat@x.com', '"ann@x.com", bob@x.com <cat@x.com>',
    '"ann@x.com", bob@x.com "c d"@z.com', '"ann@x.com", bob@x.com"c"@z.com',
    '"ann@x.com", ann@y.com bob @x.com', 'a@x.com; "bob@x.com"',
    # Read as "Bob Smith bob"@x.com, so bob@x.com would get nothing.
    "Bob Smith bob@x.com, ann@x.com",
    # Read as one mailbox, "Bobbob"@x.com or "Doe, Jj"@x.com.
    '"Bob"bob@x.com', '"Doe, J"j@x.com', '"Doe, J".j@x.com',
    # An address typed in quotes is a recipient too.
    'a@x.com "b@x.com"', '<a@x.com> "b@x.com"', 'a@x.com "b@x.com";',
    '"a@x.com" "b@x.com"', 'a@x.com, "b@x.com" "c@x.com"',
    '"a@x.com" bob, d@x.com', '"a@x.com""b@x.com"', "a@x.com bob",
    # A name before <address> must not hide a second address.
    "ann@x.com bob@y.com <ann@x.com>", "ann@x.com bob@y.com <bob@y.com>",
    "ann@x.com and bob@y.com <ann@x.com>"])
def test_a_list_that_would_lose_someone_is_refused(field, typed):
    options = {"to": "z@x.com", "from_addr": "me@x.com", field: typed}
    with pytest.raises(MessageError, match="separate addresses with commas"):
        build_message(a_doc(), options)


@pytest.mark.parametrize("typed", [
    # An unclosed quote or comment, or an escaped one, must not hide the rest.
    'a@x.com "; b@x.com', "a@x.com (; b@x.com", 'a@x.com \\" ; b@x.com "',
    "a@x.com \\( b@x.com)",
    # The standard library's parser raises on these rather than answering.
    "Team: a@x.com; b@x.com", "a@x.com " + "(" * 1500 + ")" * 1500,
    "(" * 3999, ":),?=a@[\t"])
def test_a_list_that_cannot_be_read_back_is_refused(typed):
    with pytest.raises(MessageError, match="separate addresses with commas"):
        build_message(a_doc(), {"to": typed, "from_addr": "me@x.com"})


@pytest.mark.parametrize("typed, read", [
    ("a@x.com, b@x.com", ["a@x.com", "b@x.com"]),
    ("A <a@x.com>, b@x.com,", ["a@x.com", "b@x.com"]),
    ("Team: a@x.com, b@x.com;", ["a@x.com", "b@x.com"]),
    ('"Doe, J" <j@x.com>, k@x.com', ["j@x.com", "k@x.com"]),
    ('"j@work; me" <j@x.com>', ["j@x.com"]),
    ("Ann (at home; a@b) <a@x.com>", ["a@x.com"]),
    ('"foo@bar"@x.com', ['"foo@bar"@x.com']),
    ('"abc"@x.com', ["abc@x.com"]),
    ('"Doe, J"<j@x.com>,"Roe, K"<k@x.com>', ["j@x.com", "k@x.com"]),
    ("(Jo)j@x.com", ["j@x.com"]),
    # A no-break space is a space here too, so this ; still ends the list.
    ("a@x.com;\u00a0,", ["a@x.com"]),
    ("a@x.com ,b@x.com", ["a@x.com", "b@x.com"]),
    ("O'Brien <o'brien@x.com>", ["o'brien@x.com"]),
    ("Zo\u00eb <zo\u00eb@stra\u00dfe.de>, B@X.com",
     ["zo\u00eb@stra\u00dfe.de", "B@X.com"]),
    # How some mail programs copy a contact: the address as its own name.
    ("ann@x.com <ann@x.com>", ["ann@x.com"]),
    ("ann@x.com <ann@x.com>, bob@x.com", ["ann@x.com", "bob@x.com"]),
    ('"a@x.com", b@x.com', ["a@x.com", "b@x.com"]),
    ('"a@x.com"', ["a@x.com"]),
    ('"ann@x.com", "bob@x.com"', ["ann@x.com", "bob@x.com"]),
    ("a@x.com;", ["a@x.com"]),
    ("a@x.com, b@x.com;", ["a@x.com", "b@x.com"]),
    ("a@x.com ;, ; (bye)", ["a@x.com"]),
    ("a@x.com, a@x.com", ["a@x.com", "a@x.com"]),
    ("Ann@X.com, ann@x.com", ["Ann@X.com", "ann@x.com"]),
    ("<a@x.com>", ["a@x.com"]),
    ("\u00e9@x.com, Zo\u00eb <z@b\u00fccher.de>",
     ["\u00e9@x.com", "z@b\u00fccher.de"])])
def test_a_list_that_reads_back_whole_is_kept(typed, read):
    message = build_message(a_doc(), {"to": typed, "from_addr": "me@x.com"})
    assert envelope(message)[1] == read
