"""The SMTP commands for a typed list, and the guard that reads its header
back before anything is sent."""
import smtplib
from email import errors
from email.headerregistry import AddressHeader, BaseHeader
from email.message import EmailMessage
from email.utils import getaddresses

import pytest

from htmail.mail import recipients
from htmail.mail.message import envelope, needs_smtputf8, wire_bytes
from htmail.mail.sender import SMTPTransport
from tests.recipient_lists import build, read_people, refusal

# --- the commands sent ---

class FakeSocket:
    """A mail server's end of the connection. smtplib writes its own lines."""

    def __init__(self):
        self.lines, self.replies, self.in_body = [], [b"220 hi\r\n"], False

    def sendall(self, data: bytes):
        if self.in_body:
            self.in_body = False
            self.replies.append(b"250 queued\r\n")
            return
        # A command is the same in any case, and Python's versions differ.
        command, colon, argument = data.decode("utf-8").partition(":")
        self.lines.append(command.upper() + colon
                          + argument.removesuffix("\r\n"))
        verb = command.split()[0].upper()
        self.in_body = verb == "DATA"
        self.replies += {
            "EHLO": [b"250-hi\r\n", b"250-SMTPUTF8\r\n", b"250-8BITMIME\r\n",
                     b"250 AUTH PLAIN\r\n"],
            "AUTH": [b"235 ok\r\n"], "DATA": [b"354 go\r\n"],
            "QUIT": [b"221 bye\r\n"]}.get(verb, [b"250 ok\r\n"])

    def makefile(self, _mode):
        return self

    def readline(self, _limit=-1) -> bytes:
        return self.replies.pop(0)

    def close(self):
        pass


@pytest.fixture
def commands(monkeypatch):
    """Sends a message through the real smtplib, and returns its lines."""
    server = FakeSocket()
    monkeypatch.setattr(smtplib.SMTP, "_get_socket", lambda *_: server)
    monkeypatch.setattr(smtplib.socket, "getfqdn", lambda: "me.example")

    def send(**options):
        account = {"host": "mail.example", "port": 25, "user": "me",
                   "security": "none"}
        assert SMTPTransport().send(account, "pw", build(**options)) == {}
        return [line for line in server.lines
                if line.startswith(("MAIL", "RCPT"))]
    return send


def test_the_commands_name_each_recipient_and_nothing_else(commands):
    assert commands(
        to='"Doe, J" <j@x.com>, "k@x.com"', cc='"a> NOTIFY=NEVER"@x.com',
        bcc="Team: b@x.com, c@x.com;") == [
            "MAIL FROM:<me@sender.example>", "RCPT TO:<j@x.com>",
            "RCPT TO:<k@x.com>", 'RCPT TO:<"a> NOTIFY=NEVER"@x.com>',
            "RCPT TO:<b@x.com>", "RCPT TO:<c@x.com>"]


def test_quotes_that_stray_dots_need_are_in_the_commands(commands):
    assert commands(to='a..b@x.com, Ann <"c."@x.com>', bcc=".d@x.com") == [
        "MAIL FROM:<me@sender.example>", 'RCPT TO:<"a..b"@x.com>',
        'RCPT TO:<"c."@x.com>', 'RCPT TO:<".d"@x.com>']


@pytest.mark.parametrize("field", ["to", "cc", "bcc"])
def test_nobody_in_a_comment_is_in_the_commands(commands, field):
    lines = commands(**{"to": "first@y.example", field:
                        "ann@x.com (old \\), bob (b \\()), jane@x.com"})
    assert lines[-2:] == ["RCPT TO:<ann@x.com>", "RCPT TO:<jane@x.com>"]
    assert "bob" not in "".join(lines)


@pytest.mark.parametrize("reply_to", ["zo\u00eb@x.com", "z@b\u00fccher.de"])
def test_a_non_ascii_reply_to_asks_the_server_for_smtputf8(
        commands, reply_to):
    msg = build(reply_to=f"Zo\u00eb <{reply_to}>")
    assert needs_smtputf8(msg) is True
    assert (f"\r\nReply-To: Zo\u00eb <{reply_to}>\r\n".encode()
            in wire_bytes(msg))
    assert commands(reply_to=reply_to) == [
        "MAIL FROM:<me@sender.example> SMTPUTF8 BODY=8BITMIME",
        "RCPT TO:<first@y.example>"]


def test_a_non_ascii_name_alone_does_not_ask_for_smtputf8(commands):
    assert commands(to="Zo\u00eb <z@x.com>", reply_to="Zo\u00eb <z@x.com>") == [
        "MAIL FROM:<me@sender.example>", "RCPT TO:<z@x.com>"]


# --- the read back ---

def test_the_read_back_refuses_when_getaddresses_disagrees(monkeypatch):
    monkeypatch.setattr(recipients, "getaddresses",
                        lambda _: [("", "a@x.com"), ("", "c@x.com")])
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_the_read_back_refuses_when_the_header_parser_disagrees(monkeypatch):
    whole = AddressHeader.addresses.fget
    monkeypatch.setattr(AddressHeader, "addresses",
                        property(lambda header: whole(header)[:1]))
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_the_read_back_refuses_a_header_with_a_defect(monkeypatch):
    whole = BaseHeader.defects.fget
    found = [errors.NonASCIILocalPartDefect("allowed")]
    monkeypatch.setattr(BaseHeader, "defects",
                        property(lambda header: (*whole(header), *found)))
    assert envelope(build(to="a@x.com"))[1] == ["a@x.com"]
    found.append(errors.InvalidHeaderDefect("anything else"))
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com")


@pytest.mark.parametrize("sent", [b"One:;", b"Two:;, One:;", b"one:;, Two:;"])
def test_the_read_back_refuses_other_groups(monkeypatch, sent):
    whole = EmailMessage.as_bytes
    monkeypatch.setattr(EmailMessage, "as_bytes", lambda *args, **kwargs: whole(
        *args, **kwargs).replace(b"One:;, Two:;", sent))
    assert recipients.READ_BACK_FAILED in refusal(cc="One:;, Two:;")


def test_the_read_back_refuses_an_address_smtplib_would_change(monkeypatch):
    monkeypatch.setattr(smtplib, "quoteaddr", lambda _: "<other@x.com>")
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com")


@pytest.mark.parametrize("broken", range(6))
def test_each_of_the_six_readings_counts(monkeypatch, broken):
    """In both modes getaddresses reads the header as the user is shown it,
    and as it is sent, on one line and with its line breaks."""
    readings = []

    def loses_b_once(values):
        readings.append(values)
        found = getaddresses(values)
        return found[:1] if len(readings) == broken + 1 else found
    monkeypatch.setattr(recipients, "getaddresses", loses_b_once)
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com, b@x.com")


def test_the_read_back_refuses_a_line_break_in_quotes(monkeypatch):
    """getaddresses finds nobody in it, though on one line it finds both."""
    whole = EmailMessage.as_bytes
    monkeypatch.setattr(EmailMessage, "as_bytes", lambda *args, **kwargs: whole(
        *args, **kwargs).replace(b'"Lee, Ann"', b'"Lee,\r\n Ann"'))
    assert recipients.READ_BACK_FAILED in refusal(
        to='"Lee, Ann" <ann@x.com>, bob@x.com')


def test_a_quoted_name_longer_than_a_line_is_read_back():
    name = "Doe, " + "John " * 30 + "Jr."
    msg = build(to=f'"{name}" <j@x.com>, b@x.com')
    assert read_people(msg, "To") == [(name, "j@x.com"), ("", "b@x.com")]
    assert b'"Doe, John' in wire_bytes(msg)


def test_the_read_back_reads_the_header_as_it_is_sent(monkeypatch):
    """Python's modern parser repairs this Cc and finds both people. Any
    other program finds no one, or b@x.com=?utf-8?q?=3B?=."""
    whole = EmailMessage.as_bytes

    def as_bytes(self, *args, **kwargs):
        raw = whole(self, *args, **kwargs)
        return raw.replace(b"Cc: A <a@x.com>, B <b@x.com>\r\n",
                           b"Cc: Team: A <a@x.com>, B <b@x.com>\r\n"
                           b" =?utf-8?q?=3B?=\r\n")
    monkeypatch.setattr(EmailMessage, "as_bytes", as_bytes)
    assert recipients.READ_BACK_FAILED in refusal(
        cc="A <a@x.com>, B <b@x.com>")


@pytest.mark.parametrize("fault", [
    ValueError("no"), errors.HeaderParseError("no"), AttributeError("no"),
    IndexError("no")])
def test_a_fault_in_pythons_parser_is_a_refusal(monkeypatch, fault):
    def fails(_):
        raise fault
    monkeypatch.setattr(recipients, "getaddresses", fails)
    assert recipients.READ_BACK_FAILED in refusal(to="a@x.com")


@pytest.fixture
def losing_b(monkeypatch):
    """Breaks the writing of a header in one of the two modes: b is lost."""
    whole = EmailMessage.as_bytes

    def break_mode(utf8: bool):
        def as_bytes(self, *args, policy=None, **kwargs):
            raw = whole(self, *args, policy=policy, **kwargs)
            lost = policy is not None and policy.utf8 is utf8
            return raw.replace(b", b@x.com", b"") if lost else raw
        monkeypatch.setattr(EmailMessage, "as_bytes", as_bytes)
    return break_mode


@pytest.mark.parametrize("utf8", [False, True])
@pytest.mark.parametrize("field", ["to", "cc", "bcc", "reply_to"])
def test_a_list_is_read_back_in_both_modes(losing_b, field, utf8):
    losing_b(utf8)
    # Another field can turn utf8 on for the whole message, so a list with
    # ASCII addresses may be written either way, whatever its names hold.
    for typed in ("a@x.com, b@x.com", "Zo\u00eb <a@x.com>, b@x.com"):
        assert recipients.READ_BACK_FAILED in refusal(**{field: typed})


def test_a_non_ascii_address_is_read_back_as_it_is_sent(losing_b):
    losing_b(False)
    msg = build(to="zo\u00eb@x.com, b@x.com")
    assert envelope(msg)[1] == ["zo\u00eb@x.com", "b@x.com"]
    losing_b(True)
    assert recipients.READ_BACK_FAILED in refusal(to="zo\u00eb@x.com, b@x.com")
