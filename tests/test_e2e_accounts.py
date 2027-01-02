"""Browser tests for the accounts sheet: which account From stays on, what
"Test connection" tests, and the provider menu.

Shares its fixtures with test_e2e and test_e2e_sending, and like them is
skipped when Playwright is not installed.
"""
# The imported fixtures are what the tests' arguments resolve to, so pyflakes
# sees each argument as redefining the import.
# ruff: noqa: F811
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail.mail import accounts
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures
from tests.test_e2e_sending import (  # noqa: F401  fixtures
    _status,
    outbox,
    ready,
)

pytestmark = pytest.mark.e2e

SAVE_FIRST = "Save your changes first, then test the connection"


def _says(tab, text):
    tab.wait_for_function(
        "(t) => document.getElementById('acct-status').textContent"
        ".includes(t)", arg=text)


def _edit(tab, label):
    tab.click(f".account-row:has(strong:text-is('{label}')) "
              "button:text-is('Edit')")


def _from(tab):
    return tab.evaluate("document.getElementById('account-select')"
                        ".selectedOptions[0].textContent")


@pytest.fixture
def two(ready):
    """Two accounts, From on the second, and the accounts sheet open."""
    home = accounts.save_account({
        "label": "Home", "host": "smtp.example.com", "port": 587,
        "user": "home@example.com", "from_addr": "home@example.com"})
    accounts.set_password(home["id"], "pw")
    ready.evaluate("loadAccounts()")
    ready.wait_for_function("() => state.accounts.length === 2")
    ready.select_option("#account-select", home["id"])
    ready.click("#accounts-open")
    return ready


class TestFromStaysOnTheChosenAccount:
    """Every new list put From back on the first account, and the next email
    went out from that one."""

    def test_after_an_account_is_saved(self, two, outbox):
        _edit(two, "Home")
        two.fill("#acct-display", "Me")
        two.click("#account-form button[type=submit]")
        _says(two, "Account saved")
        assert _from(two) == "Home"
        two.keyboard.press("Escape")
        two.click("#send-btn")
        _status(two, "Sent to")
        assert outbox[0]["From"].addresses[0].addr_spec == "home@example.com"

    def test_after_another_account_is_deleted(self, two):
        two.once("dialog", lambda dialog: dialog.accept())
        two.click(".account-row:has(strong:text-is('Work')) "
                  "button:text-is('Delete')")
        two.wait_for_function("() => state.accounts.length === 1")
        assert _from(two) == "Home"

    def test_a_deleted_account_gives_way_to_the_first(self, two):
        two.once("dialog", lambda dialog: dialog.accept())
        two.click(".account-row:has(strong:text-is('Home')) "
                  "button:text-is('Delete')")
        two.wait_for_function("() => state.accounts.length === 1")
        assert _from(two) == "Work"


class TestConnectionTest:
    """htmail tests the account as it is saved. A wrong server in the form
    was called good, because the saved one had answered."""

    @pytest.mark.parametrize("field, value", [
        ("host", "smtp.typo.example"), ("port", "465"), ("user", "else"),
        ("password", "new")])
    def test_a_changed_form_has_to_be_saved_first(self, two, field, value):
        _edit(two, "Home")
        before = two.input_value(f"#acct-{field}")
        two.fill(f"#acct-{field}", value)
        two.click("#acct-test")
        _says(two, SAVE_FIRST)
        # Without the change there is nothing to save.
        two.fill(f"#acct-{field}", before)
        two.click("#acct-test")
        _says(two, "Connected and signed in")

    def test_another_security_is_a_change(self, two):
        _edit(two, "Home")
        two.select_option("#acct-security", "tls")
        two.click("#acct-test")
        _says(two, SAVE_FIRST)


def test_the_same_provider_can_be_picked_twice_in_a_row(two):
    """The menu stayed on the provider just saved, so picking it again for a
    second account changed nothing and left the server empty."""
    two.select_option("#acct-provider", "gmail")
    two.fill("#acct-user", "one@gmail.com")
    two.fill("#acct-from", "one@gmail.com")
    two.click("#account-form button[type=submit]")
    _says(two, "Account saved")
    assert two.input_value("#acct-provider") == "custom"
    two.select_option("#acct-provider", "gmail")
    assert two.input_value("#acct-host") == "smtp.gmail.com"
