"""When a failed send may still have been delivered.

These run the real smtplib.SMTP.sendmail and data() with only the socket
replaced by a script, so the point where the message changes hands is the
standard library's own: the server's 354 reply to DATA. That also makes
them the canary for the one implementation detail the flag relies on.
"""
import smtplib
from typing import ClassVar

import pytest

from htmail.mail.sender import SendError, SMTPTransport, deliver
from tests.test_sender import FakeMessage, an_account

DEFAULTS = {"mail": (250, b"ok"), "rcpt": (250, b"ok"),
            "data": (354, b"go ahead"), "end": (250, b"queued"),
            "rset": (250, b"ok"), "quit": (221, b"bye")}


class ScriptedSMTP(smtplib.SMTP):
    """The real client, talking to a script instead of a socket."""

    script: ClassVar[dict] = {}
    instances: ClassVar[list] = []

    def __init__(self, host, port, timeout=None):
        super().__init__()            # no host given, so no connection
        self.ehlo_resp, self.does_esmtp = b"ok", True
        self.commands, self.body_bytes, self.stage = [], 0, None
        ScriptedSMTP.instances.append(self)

    def ehlo(self, name=""):
        return 250, b"ok"

    def starttls(self, context=None):
        return 220, b"ok"

    def login(self, user, password, *, initial_response_ok=True):
        return 235, b"ok"

    def send(self, s):
        if isinstance(s, bytes):      # data() sends the message as bytes
            self.stage = "end"
            failure = self.script.get("body")
            if failure is not None:
                raise failure
            self.body_bytes += len(s)
            return
        self.stage = s.split()[0].lower()
        self.commands.append(self.stage)

    def getreply(self):
        reply = self.script.get(self.stage, DEFAULTS[self.stage])
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def close(self):
        self.commands.append("close")


@pytest.fixture
def scripted(monkeypatch):
    ScriptedSMTP.script, ScriptedSMTP.instances = {}, []
    monkeypatch.setattr(smtplib, "SMTP", ScriptedSMTP)
    return ScriptedSMTP


def send():
    return deliver(FakeMessage(), an_account(), "pw",
                   transport=SMTPTransport())


def failure():
    with pytest.raises(SendError) as caught:
        send()
    return caught.value


def test_a_clean_send_goes_through_data(scripted):
    _, refused = send()
    smtp = scripted.instances[0]
    assert refused == []
    assert smtp.commands[:3] == ["mail", "rcpt", "data"]
    assert smtp.body_bytes > 0


def test_a_drop_before_354_is_a_plain_failure(scripted):
    scripted.script = {"data": smtplib.SMTPServerDisconnected("reset")}
    error = failure()
    assert error.maybe_delivered is False
    assert scripted.instances[0].body_bytes == 0


def test_a_refused_data_command_is_a_plain_failure(scripted):
    scripted.script = {"data": (421, b"too busy")}
    assert failure().maybe_delivered is False


def test_a_drop_while_sending_the_message_may_be_delivered(scripted):
    scripted.script = {"body": OSError("broken pipe")}
    error = failure()
    assert error.maybe_delivered is True
    assert "may already have been delivered" in str(error)


def test_a_drop_after_the_message_may_be_delivered(scripted):
    scripted.script = {"end": smtplib.SMTPServerDisconnected("reset")}
    assert failure().maybe_delivered is True


def test_a_421_after_the_message_may_be_delivered(scripted):
    # The server closing the connection at that point is a drop too.
    scripted.script = {"end": (421, b"closing")}
    assert failure().maybe_delivered is True


def test_a_rejection_after_the_message_is_a_plain_failure(scripted):
    scripted.script = {"end": (554, b"rejected")}
    error = failure()
    assert error.maybe_delivered is False
    assert "554" in str(error)


def test_a_drop_before_data_is_a_plain_failure(scripted):
    scripted.script = {"rcpt": smtplib.SMTPServerDisconnected("reset")}
    assert failure().maybe_delivered is False


@pytest.mark.parametrize("stage", ["rcpt", "data", "body", "end"])
def test_the_connection_is_closed_whatever_happens(scripted, stage):
    scripted.script = {stage: smtplib.SMTPServerDisconnected("reset")}
    with pytest.raises(SendError):
        send()
    assert scripted.instances[0].commands[-1] == "close"
