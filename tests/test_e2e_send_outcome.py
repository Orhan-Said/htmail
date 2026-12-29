"""Browser tests for what the page says after a send that only partly worked.

Shares the browser, server, page and account fixtures with test_e2e and
test_e2e_sending, and like them is skipped when Playwright is not installed.
"""
# The imported fixtures are what the tests' `page` arguments resolve to, so
# pyflakes sees each argument as redefining the import.
# ruff: noqa: F811
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from tests.test_e2e import browser, page, server  # noqa: F401  fixtures
from tests.test_e2e_sending import (  # noqa: F401  fixtures
    _status,
    _wait_for,
    outbox,
    ready,
)

pytestmark = pytest.mark.e2e


@pytest.fixture
def transport(monkeypatch):
    """Put a transport in place of the recording one `ready` installed."""
    from htmail import app as app_module

    def install(fake):
        monkeypatch.setattr(app_module, "TRANSPORT", fake)
        return fake
    return install


class Partial:
    def send(self, account, password, msg):
        return {"gone@example.com": (550, b"no such user")}


class DropsFirst:
    """Drops the connection after the message the first time only."""

    def __init__(self):
        self.seen = []

    def send(self, account, password, msg):
        from htmail.mail import sender
        self.seen.append(str(msg["Message-ID"]))
        if len(self.seen) == 1:
            raise sender._DeliveryUnknown(OSError("reset"))


class TestRefusedRecipients:
    def test_the_status_names_them_as_a_problem(self, ready, transport):
        transport(Partial())
        ready.click("#send-btn")
        status = _status(ready, "The server refused")
        assert "gone@example.com (550 no such user)" in status
        assert "Sent to" in status
        assert "is-error" in ready.get_attribute("#status", "class")


class TestMaybeDelivered:
    def test_the_status_says_it_may_have_gone(self, ready, transport):
        transport(DropsFirst())
        ready.click("#send-btn")
        status = _status(ready, "may already have been delivered")
        assert "is-error" in ready.get_attribute("#status", "class")
        assert "Check your Sent folder" in status

    def test_a_resend_goes_out_under_the_same_message_id(
            self, ready, transport):
        drops = transport(DropsFirst())
        ready.click("#send-btn")
        _status(ready, "may already have been delivered")
        assert ready.evaluate("state.messageId") == drops.seen[0]
        ready.click("#send-btn")
        _status(ready, "Sent to")
        assert drops.seen[1] == drops.seen[0]

    def test_a_test_send_does_not_take_the_drafts_id(self, ready, transport):
        drops = transport(DropsFirst())
        ready.click("#test-btn")
        _status(ready, "may already have been delivered")
        assert ready.evaluate("state.messageId") is None
        ready.click("#send-btn")
        _wait_for(ready, lambda: len(drops.seen) == 2)
        assert drops.seen[1] != drops.seen[0]
