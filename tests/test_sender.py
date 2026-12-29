import smtplib
from typing import ClassVar

import pytest

from htmail.mail.sender import SendError, check_connection, send_message, translate


class FakeTransport:
    def __init__(self, raises=None):
        self.raises = raises
        self.sent = []
        self.tested = []

    def send(self, account, password, msg):
        if self.raises:
            raise self.raises
        self.sent.append((account, password, msg))

    def check(self, account, password):
        if self.raises:
            raise self.raises
        self.tested.append((account, password))


def an_account():
    return {"id": "a1", "host": "smtp.mail.me.com", "port": 587,
            "user": "me@icloud.com", "from_addr": "me@example.com",
            "use_starttls": True}


def FakeMessage(**over):
    """A real message. The transport flattens it, so a stand-in object that
    only knew its own length no longer exercises anything."""
    from htmail.mail.message import build_message
    from htmail.render.document import validate_document
    doc = validate_document({
        "version": 1, "subject": "Hi", "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": [{"id": "b1", "type": "paragraph", "text": "Hi"}]},
        "footer": {"blocks": []}})
    return build_message(doc, {"from_addr": "me@example.com",
                               "to": "you@example.com", "subject": "Hi",
                               **over})


class TestSend:
    def test_returns_the_wire_size(self):
        from htmail.mail.message import wire_bytes
        transport = FakeTransport()
        msg = FakeMessage()
        assert send_message(msg, an_account(), "pw",
                            transport=transport) == len(wire_bytes(msg))

    def test_passes_credentials_through(self):
        transport = FakeTransport()
        send_message(FakeMessage(), an_account(), "pw", transport=transport)
        assert transport.sent[0][1] == "pw"

    def test_missing_password_is_rejected_before_connecting(self):
        transport = FakeTransport()
        with pytest.raises(SendError, match="password"):
            send_message(FakeMessage(), an_account(), None,
                         transport=transport)
        assert transport.sent == []


class TestCheckConnection:
    def test_calls_the_transport(self):
        transport = FakeTransport()
        check_connection(an_account(), "pw", transport=transport)
        assert transport.tested


class TestTranslate:
    def test_auth_error_names_app_specific_passwords_for_icloud(self):
        exc = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad")
        message = translate(exc, an_account())
        assert "app-specific password" in message
        assert "appleid.apple.com" in message

    def test_auth_error_for_gmail_mentions_app_passwords_generically(self):
        account = {**an_account(), "host": "smtp.gmail.com"}
        message = translate(smtplib.SMTPAuthenticationError(535, b"bad"),
                            account)
        assert "app password" in message.lower()
        assert "Zoho" not in message

    @pytest.mark.parametrize("host", [
        "smtp.zoho.com", "smtppro.zoho.com", "smtp.zoho.eu", "SMTP.Zoho.In",
        "smtp.zohocloud.ca"])
    def test_auth_error_for_zoho_names_app_passwords_and_regions(self, host):
        account = {**an_account(), "host": host}
        message = translate(smtplib.SMTPAuthenticationError(535, b"bad"),
                            account)
        assert message.startswith("Authentication was rejected. Zoho")
        assert "Security -> App Passwords" in message
        assert "Server Configuration" in message
        assert "smtp.zoho.eu" in message
        assert "smtppro" in message

    def test_a_host_that_only_contains_zoho_gets_the_generic_hint(self):
        account = {**an_account(), "host": "mail.notzoho.example"}
        message = translate(smtplib.SMTPAuthenticationError(535, b"bad"),
                            account)
        assert "Zoho" not in message

    def test_sender_refused_explains_verification(self):
        exc = smtplib.SMTPSenderRefused(550, b"not allowed", "me@example.com")
        message = translate(exc, an_account())
        assert "verified" in message
        assert "me@example.com" in message

    def test_connection_error_names_host_and_port(self):
        message = translate(OSError("refused"), an_account())
        assert "smtp.mail.me.com" in message
        assert "587" in message

    def test_recipients_refused_lists_them(self):
        exc = smtplib.SMTPRecipientsRefused({"a@e.com": (550, b"no")})
        assert "a@e.com" in translate(exc, an_account())

    def test_send_wraps_the_translation_in_a_send_error(self):
        exc = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad")
        with pytest.raises(SendError, match="app-specific password"):
            send_message(FakeMessage(), an_account(), "pw",
                         transport=FakeTransport(raises=exc))


class FakeSMTP:
    """Stands in for smtplib.SMTP so the transport's own logic is exercised
    without a socket. Records the call order, which is the part that matters:
    ehlo, starttls, ehlo, login."""

    instances: ClassVar[list] = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.calls = []
        self.sent = []
        self.login_error = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("close")
        return False

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self, context=None):
        self.calls.append("starttls")
        self.context = context

    def login(self, user, password):
        self.calls.append("login")
        self.user, self.password = user, password
        if self.login_error:
            raise self.login_error

    def sendmail(self, from_addr, to_addrs, msg, mail_options=()):
        self.calls.append("send_message")
        self.sent.append((from_addr, to_addrs, msg, tuple(mail_options)))

    def noop(self):
        self.calls.append("noop")


class FakeSMTPSSL(FakeSMTP):
    def __init__(self, host, port, timeout=None, context=None):
        super().__init__(host, port, timeout)
        self.context = context
        self.calls.append("tls-connect")


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)
    return FakeSMTP


class TestSMTPTransport:
    """The real transport, with smtplib swapped out. Still no socket."""

    def test_starttls_handshake_order(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        SMTPTransport().send(an_account(), "pw", FakeMessage())
        server = fake_smtp.instances[0]
        assert server.calls == ["ehlo", "starttls", "ehlo", "login",
                               "send_message", "close"]

    def test_starttls_is_skipped_when_the_account_opts_out(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        account = {**an_account(), "use_starttls": False}
        SMTPTransport().send(account, "pw", FakeMessage())
        assert "starttls" not in fake_smtp.instances[0].calls

    def test_connects_to_the_account_host_and_port(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        SMTPTransport().send(an_account(), "pw", FakeMessage())
        server = fake_smtp.instances[0]
        assert (server.host, server.port) == ("smtp.mail.me.com", 587)
        assert server.timeout == 30

    def test_credentials_are_passed_to_login(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        SMTPTransport().send(an_account(), "hunter2", FakeMessage())
        server = fake_smtp.instances[0]
        assert (server.user, server.password) == ("me@icloud.com", "hunter2")

    def test_starttls_gets_a_verifying_ssl_context(self, fake_smtp):
        import ssl

        from htmail.mail.sender import SMTPTransport
        SMTPTransport().send(an_account(), "pw", FakeMessage())
        context = fake_smtp.instances[0].context
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True

    def test_check_issues_noop_and_never_sends(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        SMTPTransport().check(an_account(), "pw")
        server = fake_smtp.instances[0]
        assert "noop" in server.calls
        assert server.sent == []

    def test_auth_failure_from_the_real_transport_is_translated(
            self, fake_smtp, monkeypatch):
        from htmail.mail.sender import send_message
        original = FakeSMTP.__init__

        def failing_init(self, host, port, timeout=None):
            original(self, host, port, timeout)
            self.login_error = smtplib.SMTPAuthenticationError(535, b"5.7.8")

        # Through monkeypatch: assigned directly, the failing __init__
        # outlived this test and broke every later login in the module.
        monkeypatch.setattr(fake_smtp, "__init__", failing_init)
        with pytest.raises(SendError, match="appleid.apple.com"):
            send_message(FakeMessage(), an_account(), "pw")


class TestImplicitTLS:
    def test_tls_mode_connects_with_smtp_ssl_and_no_starttls(self, fake_smtp):
        import ssl

        from htmail.mail.sender import SMTPTransport
        account = {**an_account(), "security": "tls", "port": 465}
        SMTPTransport().send(account, "pw", FakeMessage())
        server = fake_smtp.instances[0]
        assert isinstance(server, FakeSMTPSSL)
        assert server.calls == ["tls-connect", "ehlo", "login",
                                "send_message", "close"]
        assert server.context.verify_mode == ssl.CERT_REQUIRED
        assert (server.host, server.port, server.timeout) == (
            "smtp.mail.me.com", 465, 30)

    def test_none_mode_skips_starttls(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        account = {**an_account(), "security": "none", "host": "localhost"}
        SMTPTransport().send(account, "pw", FakeMessage())
        assert "starttls" not in fake_smtp.instances[0].calls

    @pytest.mark.parametrize("security,port", [("starttls", 465),
                                               ("tls", 587)])
    def test_a_mode_that_does_not_suit_the_port_is_named(self, security,
                                                         port):
        account = {**an_account(), "security": security, "port": port}
        message = translate(OSError("timed out"), account)
        assert "465" in message and "587" in message

    def test_a_matching_mode_gets_no_port_hint(self):
        message = translate(OSError("refused"), an_account())
        assert "465" not in message


class TestWhatGoesOnTheWire:
    def test_the_transport_sends_exactly_the_wire_bytes(self, fake_smtp):
        from htmail.mail.message import wire_bytes
        from htmail.mail.sender import SMTPTransport
        msg = FakeMessage(bcc="hidden@e.com", cc="c@e.com")
        SMTPTransport().send(an_account(), "pw", msg)
        sender, recipients, data, options = fake_smtp.instances[0].sent[0]
        assert data == wire_bytes(msg)
        assert sender == "me@example.com"
        assert recipients == ["you@example.com", "c@e.com", "hidden@e.com"]
        assert b"hidden@e.com" not in data
        assert options == ()

    def test_a_non_ascii_address_asks_for_smtputf8(self, fake_smtp):
        from htmail.mail.sender import SMTPTransport
        msg = FakeMessage(to="jos\u00e9@example.com")
        SMTPTransport().send(an_account(), "pw", msg)
        options = fake_smtp.instances[0].sent[0][3]
        assert "SMTPUTF8" in options


class TestTranslateFallbacks:
    def test_other_smtp_errors_are_reported_plainly(self):
        exc = smtplib.SMTPDataError(552, b"message too large")
        message = translate(exc, an_account())
        assert "rejected the message" in message
        assert "552" in message

    def test_unexpected_exceptions_fall_through_to_their_own_text(self):
        assert translate(ValueError("something odd"), an_account()) \
            == "something odd"

    def test_tls_failure_is_reported_as_unreachable(self):
        import ssl
        message = translate(ssl.SSLError("handshake failed"), an_account())
        assert "smtp.mail.me.com" in message


class StagedSMTP(FakeSMTP):
    """Runs sendmail's stages the way smtplib does -- envelope, then DATA --
    so a failure can be placed before delivery or after it. Failures inside
    DATA are in test_sender_handover, which runs the real smtplib."""

    fail_at: ClassVar[str | None] = None    # "rcpt", "quit"
    refuse: ClassVar[dict] = {}

    def data(self, msg):
        self.calls.append("data")
        return 250, b"queued"

    def sendmail(self, from_addr, to_addrs, msg, mail_options=()):
        if self.fail_at == "rcpt":
            raise smtplib.SMTPServerDisconnected("connection reset")
        self.data(msg)
        self.sent.append((from_addr, to_addrs, msg, tuple(mail_options)))
        return dict(self.refuse)

    def __exit__(self, *exc):
        self.calls.append("close")
        if self.fail_at == "quit":
            raise smtplib.SMTPResponseException(502, b"bad quit")
        return False


@pytest.fixture
def staged(monkeypatch):
    # FakeSMTP.__init__ records every instance on FakeSMTP itself.
    FakeSMTP.instances = []
    StagedSMTP.fail_at, StagedSMTP.refuse = None, {}
    monkeypatch.setattr(smtplib, "SMTP", StagedSMTP)
    return StagedSMTP


def _deliver(msg=None):
    from htmail.mail.sender import SMTPTransport, deliver
    return deliver(msg or FakeMessage(), an_account(), "pw",
                   transport=SMTPTransport())


class TestDeliveryOutcome:
    def test_a_failed_quit_after_delivery_is_still_a_send(self, staged):
        staged.fail_at = "quit"
        size, refused = _deliver()
        assert size > 0
        assert refused == []
        assert staged.instances[0].calls[-1] == "close"

    def test_refused_recipients_are_reported_with_the_send(self, staged):
        staged.refuse = {"gone@example.com": (550, b"no such user")}
        size, refused = _deliver(FakeMessage(cc="gone@example.com"))
        assert size > 0
        assert refused == ["gone@example.com (550 no such user)"]

    def test_a_drop_before_handing_over_is_a_plain_failure(self, staged):
        staged.fail_at = "rcpt"
        with pytest.raises(SendError) as caught:
            _deliver()
        assert caught.value.maybe_delivered is False
        assert "may already" not in str(caught.value)

    def test_the_connection_is_closed_whatever_happens(self, staged):
        for stage in ("rcpt", "quit", None):
            FakeSMTP.instances = []
            staged.fail_at = stage
            try:
                _deliver()
            except SendError:
                pass
            assert staged.instances[0].calls[-1] == "close", stage

    def test_send_message_still_returns_the_size(self, staged):
        from htmail.mail.message import wire_bytes
        from htmail.mail.sender import SMTPTransport
        msg = FakeMessage()
        assert send_message(msg, an_account(), "pw",
                            transport=SMTPTransport()) == len(wire_bytes(msg))
