"""Browser tests for the send path: message details, threading, the preview
that Send has to wait for, and the account security choice.

Shares the browser, server and page fixtures with test_e2e, and like it is
skipped when Playwright is not installed.
"""
# The fixtures imported from test_e2e are what the tests' `page` arguments
# resolve to, so pyflakes sees each argument as redefining the import.
# ruff: noqa: F811
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail.mail.message import envelope
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures

pytestmark = pytest.mark.e2e


@pytest.fixture
def outbox(monkeypatch):
    """Swap in a transport that records instead of connecting. The server
    runs in a thread of this process, so the patch reaches it."""
    from htmail import app as app_module

    sent = []

    class Recorder:
        def send(self, account, password, msg):
            sent.append(msg)

        def check(self, account, password):
            pass

    monkeypatch.setattr(app_module, "TRANSPORT", Recorder())
    return sent


@pytest.fixture
def ready(page, outbox):
    """A page with one account selected and a recipient filled in."""
    from htmail.mail import accounts

    saved = accounts.save_account({
        "label": "Work", "host": "smtp.example.com", "port": 587,
        "user": "me@example.com", "from_addr": "me@example.com"})
    accounts.set_password(saved["id"], "pw")
    page.evaluate("loadAccounts()")
    page.wait_for_function(
        "() => document.getElementById('account-select').value !== ''")
    page.fill("#to", "you@example.com")
    page.click("#more-toggle")
    return page


def _status(tab, text):
    tab.wait_for_function(
        "(t) => document.getElementById('status').textContent.includes(t)",
        arg=text)
    return tab.inner_text("#status")


class TestMessageDetails:
    def test_details_show_identity_and_mime_headers(self, ready):
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        body = ready.inner_text("#details-body")
        for name in ("Date:", "Message-ID:", "MIME-Version:", "Content-Type:"):
            assert name in body, body

    def test_bcc_is_shown_but_marked_as_not_a_header(self, ready):
        ready.fill("#bcc", "hidden@example.com")
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        body = ready.inner_text("#details-body")
        assert "hidden@example.com" in body
        assert "not in the headers" in body

    def test_the_part_tree_is_indented(self, ready):
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        lines = ready.inner_text("#details-body").splitlines()
        outer = next(l for l in lines if "multipart/alternative" in l)
        inner = next(l for l in lines if "text/plain" in l)
        indent = lambda s: len(s) - len(s.lstrip())
        assert indent(inner) > indent(outer)

    @pytest.mark.parametrize("typed", [
        "ann@stra\u00dfe.de", "ann@b\u00fccher.example",
        '"Lee, Ann" <ann@stra\u00dfe.de>'])
    def test_what_is_typed_in_to_arrives_unchanged(self, ready, typed):
        """A field for one address let the browser write the domain in its
        ASCII form, strasse.de, which is another domain."""
        ready.fill("#to", "")
        ready.click("#to")
        ready.keyboard.type(typed)
        with ready.expect_request("**/api/message/details") as request:
            ready.click("#details-btn")
        assert request.value.post_data_json["options"]["to"] == typed
        ready.wait_for_selector("#details-dialog[open]")
        lines = ready.inner_text("#details-body").splitlines()
        address = typed.partition("<")[2].rstrip(">") or typed
        assert f"To: {typed}" in lines
        assert f"Recipients  {address}" in lines

    def test_to_keeps_the_keyboard_help_of_an_email_field(self, ready):
        """What type="email" implied: the @ on a phone's keyboard, no capital
        letter at the start and no red line under an address."""
        assert ready.evaluate("""() => {
            const to = document.getElementById("to");
            return [to.type, to.inputMode, to.autocapitalize, to.spellcheck];
        }""") == ["text", "email", "none", False]     # none is off's own name

    def test_send_uses_the_message_id_details_showed(self, ready, outbox):
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        shown = ready.evaluate("state.messageId")
        assert shown and shown in ready.inner_text("#details-body")
        ready.click("#details-dialog button")
        ready.click("#send-btn")
        status = _status(ready, "Sent to")
        assert outbox[0]["Message-ID"] == shown
        assert shown in status

    def test_a_test_send_does_not_spend_the_draft_id(self, ready, outbox):
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        reviewed = ready.evaluate("state.messageId")
        ready.click("#details-dialog button")
        ready.click("#test-btn")
        _status(ready, "Sent to")
        assert outbox[0]["Message-ID"] != reviewed
        assert ready.evaluate("state.messageId") == reviewed

    def test_a_real_send_starts_a_new_draft(self, ready, outbox):
        ready.click("#send-btn")
        _status(ready, "Sent to")
        ready.click("#send-btn")
        _wait_for(ready, lambda: len(outbox) == 2)
        assert outbox[0]["Message-ID"] != outbox[1]["Message-ID"]


class TestTheWholeSendBar:
    # Every byte value, so a file that is read as text cannot pass.
    CONTENT = bytes(range(256)) * 40

    def test_all_of_it_is_in_the_sent_message(self, ready, outbox):
        """The page gathers these itself and reports a send either way, so a
        field or a file it dropped would go unnoticed."""
        ready.fill("#cc", "cat@example.com")
        ready.fill("#bcc", "hidden@example.com")
        ready.fill("#reply-to", "desk@example.com")
        ready.set_input_files("#attachments", files=[
            {"name": "contract.pdf", "mimeType": "application/pdf",
             "buffer": self.CONTENT},
            {"name": "notes.txt", "mimeType": "text/plain",
             "buffer": b"two"}])
        ready.wait_for_function("() => state.attachments.length === 2")
        ready.click("#send-btn")
        _status(ready, "Sent to")
        (sent,) = outbox
        assert envelope(sent)[1] == [
            "you@example.com", "cat@example.com", "hidden@example.com"]
        assert sent["Cc"] == "cat@example.com"
        assert sent["Reply-To"] == "desk@example.com"
        assert [(part.get_filename(), part.get_content_type(),
                 part.get_payload(decode=True))
                for part in sent.iter_attachments()] == [
            ("contract.pdf", "application/pdf", self.CONTENT),
            ("notes.txt", "text/plain", b"two")]


class TestATestToMyself:
    """The button says "to myself", so nobody in To, Cc or Bcc gets it."""

    @pytest.fixture
    def addressed(self, ready):
        """A draft with somebody in each of the three lists."""
        ready.fill("#cc", "cat@example.com")
        ready.fill("#bcc", "hidden@example.com")
        return ready

    def test_it_reaches_the_accounts_address_and_nobody_else(self, addressed,
                                                             outbox):
        addressed.fill("#subject", "Quarterly numbers")
        addressed.fill("#reply-to", "desk@example.com")
        addressed.click("#test-btn")
        _status(addressed, "Sent to")
        (sent,) = outbox
        assert envelope(sent)[1] == ["me@example.com"]
        assert sent["To"] == "me@example.com"
        assert (sent["Cc"], sent["Bcc"]) == (None, None)
        # The rest of the draft is what is being tried out.
        assert sent["Subject"] == "Quarterly numbers"
        assert sent["Reply-To"] == "desk@example.com"

    def test_the_real_send_after_it_still_goes_to_everyone(self, addressed,
                                                           outbox):
        addressed.fill("#subject", "Quarterly numbers")
        addressed.click("#details-btn")
        addressed.wait_for_selector("#details-dialog[open]")
        reviewed = addressed.evaluate("state.messageId")
        addressed.click("#details-dialog button")
        addressed.click("#test-btn")
        _status(addressed, "Sent to me@example.com")
        assert [addressed.input_value(field)
                for field in ("#to", "#cc", "#bcc")] == [
            "you@example.com", "cat@example.com", "hidden@example.com"]
        assert addressed.evaluate("state.messageId") == reviewed
        assert addressed.evaluate("htmail.dirty") is True

        addressed.click("#send-btn")
        _status(addressed, "Sent to you@example.com")
        assert envelope(outbox[1])[1] == [
            "you@example.com", "cat@example.com", "hidden@example.com"]
        assert outbox[1]["Message-ID"] == reviewed

    def test_a_cc_that_cannot_be_read_does_not_stop_it(self, ready, outbox):
        ready.fill("#cc", "cat@example.com, bob")
        ready.fill("#bcc", "dan")
        ready.click("#test-btn")
        _status(ready, "Sent to")
        (sent,) = outbox
        assert envelope(sent)[1] == ["me@example.com"]


def _wait_for(tab, condition, timeout_ms=5000):
    """Poll a Python-side condition, such as what the outbox has seen."""
    for _ in range(timeout_ms // 50):
        if condition():
            return
        tab.wait_for_timeout(50)
    raise AssertionError("condition never became true")


class TestThreading:
    def test_the_reference_chain_reaches_the_sent_message(self, ready, outbox):
        ready.fill("#in-reply-to", "<parent@example.com>")
        ready.fill("#references", "<root@example.com>\n<middle@example.com>")
        ready.fill("#subject", "Re: Hello")
        ready.click("#send-btn")
        _status(ready, "Sent to")
        sent = outbox[0]
        assert sent["In-Reply-To"] == "<parent@example.com>"
        assert sent["References"] == ("<root@example.com> <middle@example.com>"
                                      " <parent@example.com>")

    def test_commas_and_spaces_both_separate_ids(self, ready):
        ready.fill("#references", "<a@x>, <b@x>  <c@x>")
        assert ready.evaluate("sendOptions().references") == [
            "<a@x>", "<b@x>", "<c@x>"]


PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d00000000"
    "49454e44ae426082")


class TestPreviewImages:
    def test_an_https_image_renders_in_the_preview(self, page):
        page.context.route(
            "https://images.example/**",
            lambda route: route.fulfill(status=200, body=PNG_1X1,
                                        content_type="image/png"))
        page.evaluate("""
            htmail.doc.body.blocks.push({id: 'img-e2e', type: 'image',
              src: 'https://images.example/a.png', alt: 'A test image',
              href: ''});
            touch();
        """)
        page.wait_for_function(
            "() => document.getElementById('preview').srcdoc"
            ".includes('images.example')")
        frame = page.frame_locator("#preview")
        image = frame.locator("img[src='https://images.example/a.png']")
        image.wait_for()
        page.wait_for_timeout(300)
        loaded = image.evaluate("img => img.complete && img.naturalWidth > 0")
        assert loaded is True


class TestAccountSecurity:
    def test_choosing_ssl_tls_moves_the_port_and_is_saved(self, page):
        from htmail.mail import accounts
        page.click("#accounts-open")
        page.select_option("#acct-provider", "custom")
        page.fill("#acct-host", "smtp.example.net")
        page.fill("#acct-user", "me@example.net")
        page.fill("#acct-from", "me@example.net")
        page.select_option("#acct-security", "tls")
        assert page.input_value("#acct-port") == "465"
        page.click("#account-form button[type=submit]")
        page.wait_for_function("() => document.getElementById('acct-status')"
                               ".textContent.includes('saved')")
        saved = accounts.list_accounts()[0]
        assert (saved["security"], saved["port"]) == ("tls", 465)

    def test_editing_shows_the_stored_mode(self, page):
        from htmail.mail import accounts
        accounts.save_account({
            "label": "Mine", "host": "smtp.example.net", "port": 465,
            "user": "u", "from_addr": "me@example.net", "security": "tls"})
        page.evaluate("loadAccounts()")
        page.click("#accounts-open")
        page.click(".account-row .ghost-btn")
        assert page.input_value("#acct-security") == "tls"


class _MemoryKeychain:
    """Stands in for the OS keychain; the real one is never touched."""

    def __init__(self):
        self.store = {}

    def set_password(self, service, name, password):
        self.store[(service, name)] = password

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        self.store.pop((service, name), None)


def _save_account(page, password=None):
    page.click("#accounts-open")
    page.select_option("#acct-provider", "custom")
    page.fill("#acct-host", "smtp.example.net")
    page.fill("#acct-user", "me@example.net")
    page.fill("#acct-from", "me@example.net")
    if password:
        page.fill("#acct-password", password)
    page.click("#account-form button[type=submit]")
    page.wait_for_function("() => document.getElementById('acct-status')"
                           ".textContent.startsWith('Account saved')")
    return page.inner_text("#acct-status")


class TestSavingSaysWhereThePasswordWent:
    """Saving used to say only "Account saved", so in the normal setup,
    with the keychain, nothing ever told you where the password went."""

    def test_a_password_saved_to_the_keychain(self, page, monkeypatch):
        from htmail.mail import accounts
        monkeypatch.setattr(accounts, "_keyring", _MemoryKeychain())
        assert _save_account(page, "pw") == \
            "Account saved. The password is in your system keychain."

    def test_a_password_saved_to_the_file(self, page):
        assert _save_account(page, "pw") == (
            "Account saved. The password is in ~/.htmail/accounts.json, "
            "which only your user account can read.")

    def test_no_password_entered_says_nothing_about_one(self, page):
        assert _save_account(page) == "Account saved"


DELAY_RENDERS = """(delays) => {
    // Hold each /api/render response for the next delay in the list, so
    // responses can be made to land out of order. Logs when each settles.
    window.__log = [];
    const real = window.fetch;
    window.fetch = (url, opts) => {
        if (url === '/api/send') window.__log.push('send');
        if (url !== '/api/render') return real(url, opts);
        const delay = delays.length ? delays.shift() : 0;
        const sent = JSON.parse(opts.body).document.body.blocks.at(-1).text;
        return real(url, opts).then((r) => new Promise((resolve) =>
            setTimeout(() => { window.__log.push('render:' + sent);
                               resolve(r); }, delay)));
    };
}"""

EDIT_LAST = """(text) => {
    const blocks = htmail.doc.body.blocks;
    if (blocks.at(-1)?.id !== 'race') {
        blocks.push({id: 'race', type: 'paragraph', text: ''});
    }
    blocks.at(-1).text = text;
    touch();
}"""


class TestThePreviewSendWaitsFor:
    """Rendering is debounced and asynchronous. A slow response could land
    after a newer one and leave the preview showing an older edit, and Send
    did not wait, so an edit could go out before it was ever on screen."""

    def test_an_older_render_cannot_overwrite_a_newer_one(self, page):
        page.evaluate(DELAY_RENDERS, [1500, 0])
        page.evaluate(EDIT_LAST, "OLDER EDIT")
        page.wait_for_timeout(400)          # past the debounce: request 1 out
        page.evaluate(EDIT_LAST, "NEWER EDIT")
        page.wait_for_function(
            "() => window.__log.includes('render:OLDER EDIT')", timeout=5000)
        page.wait_for_timeout(100)
        srcdoc = page.evaluate("document.getElementById('preview').srcdoc")
        assert "NEWER EDIT" in srcdoc
        assert "OLDER EDIT" not in srcdoc

    def test_send_waits_until_the_latest_edit_has_rendered(self, ready, outbox):
        ready.evaluate(DELAY_RENDERS, [1200])
        ready.evaluate(EDIT_LAST, "LAST SECOND CHANGE")
        ready.click("#send-btn")            # inside the debounce window
        _status(ready, "Sent to")
        log = ready.evaluate("window.__log")
        assert log.index("render:LAST SECOND CHANGE") < log.index("send"), log
        html = outbox[0].get_body(("html",)).get_content()
        assert "LAST SECOND CHANGE" in html
        srcdoc = ready.evaluate("document.getElementById('preview').srcdoc")
        assert "LAST SECOND CHANGE" in srcdoc

    def test_send_waits_for_the_new_preview_to_finish_loading(self, ready,
                                                              outbox):
        """Settling when srcdoc was assigned let Send go out while the
        frame was still showing the previous edit."""
        ready.evaluate(DELAY_RENDERS, [300])
        ready.evaluate("""() => document.getElementById('preview')
            .addEventListener('load', () => window.__log.push('load'))""")
        ready.evaluate(EDIT_LAST, "LOADED BEFORE SENDING")
        ready.click("#send-btn")
        _status(ready, "Sent to")
        log = ready.evaluate("window.__log")
        rendered = log.index("render:LOADED BEFORE SENDING")
        assert "load" in log[rendered:log.index("send")], log


FAIL_RENDERS = """() => {
    // Every /api/render fails as a dropped connection would. /api/send
    // still works, which is the case that matters: the server would accept
    // a message the preview never showed.
    window.__log = [];
    const real = window.fetch;
    window.fetch = (url, opts) => {
        if (url === '/api/send') window.__log.push('send');
        if (url === '/api/render') return Promise.reject(
            new TypeError('Failed to fetch'));
        return real(url, opts);
    };
}"""

HANG_RENDERS = """() => {
    window.__log = [];
    const real = window.fetch;
    window.fetch = (url, opts) => {
        if (url === '/api/send') window.__log.push('send');
        if (url === '/api/render') return new Promise(() => {});
        return real(url, opts);
    };
}"""


class TestSendRefusesAPreviewThatIsNotCurrent:
    def test_a_failed_render_stops_the_send(self, ready, outbox):
        ready.evaluate(FAIL_RENDERS)
        ready.evaluate(EDIT_LAST, "NEVER SHOWN")
        ready.click("#send-btn")
        status = _status(ready, "could not show")
        ready.wait_for_timeout(300)
        assert outbox == []
        assert ready.evaluate("window.__log") == []
        assert "Failed to fetch" in status
        assert ready.is_enabled("#send-btn")

    def test_a_render_that_never_answers_gives_the_button_back(self, ready,
                                                               outbox):
        ready.evaluate("htmail.previewPatienceMs = 600")
        ready.evaluate(HANG_RENDERS)
        ready.evaluate(EDIT_LAST, "STUCK")
        ready.click("#send-btn")
        status = _status(ready, "did not finish")
        assert outbox == []
        assert ready.is_enabled("#send-btn"), status

    def test_details_also_refuse_a_failed_render(self, ready):
        ready.evaluate(FAIL_RENDERS)
        ready.evaluate(EDIT_LAST, "NEVER SHOWN")
        ready.click("#details-btn")
        _status(ready, "could not show")
        assert not ready.is_visible("#details-dialog[open]")


class TestTheDraftIdBelongsToOneAccount:
    def test_switching_account_drops_the_reviewed_id(self, ready, outbox):
        from htmail.mail import accounts
        other = accounts.save_account({
            "label": "Other", "host": "smtp.other.test", "port": 587,
            "user": "me@other.test", "from_addr": "me@other.test"})
        accounts.set_password(other["id"], "pw")
        ready.evaluate("loadAccounts()")
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        reviewed = ready.evaluate("state.messageId")
        ready.click("#details-dialog button")
        ready.select_option("#account-select", other["id"])
        ready.click("#send-btn")
        _status(ready, "Sent to")
        assert outbox[0]["Message-ID"] != reviewed
        assert outbox[0]["Message-ID"].endswith("@other.test>")

    def test_editing_the_accounts_domain_drops_the_reviewed_id(self, ready,
                                                               outbox):
        """The id was keyed to the account id alone, so after the account's
        address moved to another domain every Details and Send carried the
        old id and the server refused it until the page was reloaded."""
        from htmail.mail import accounts
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        reviewed = ready.evaluate("state.messageId")
        ready.click("#details-dialog button")
        current = accounts.get_account(ready.evaluate("currentAccountId()"))
        accounts.save_account({**current, "from_addr": "me@moved.test"})
        ready.evaluate("loadAccounts()")
        ready.click("#send-btn")
        _status(ready, "Sent to")
        assert outbox[0]["Message-ID"] != reviewed
        assert outbox[0]["Message-ID"].endswith("@moved.test>")

    def test_an_edit_from_another_tab_drops_the_reviewed_id(self, ready,
                                                            outbox):
        """This page never reloads its account list, so only the server
        can tell that the address changed. Same domain, so the old domain
        check passed and the reviewed id went out from another mailbox."""
        from htmail.mail import accounts
        ready.click("#details-btn")
        ready.wait_for_selector("#details-dialog[open]")
        reviewed = ready.evaluate("state.messageId")
        ready.click("#details-dialog button")
        current = accounts.get_account(ready.evaluate("currentAccountId()"))
        accounts.save_account({**current, "from_addr": "other@example.com"})
        ready.click("#send-btn")
        _status(ready, "Sent to")
        assert outbox[0]["Message-ID"] != reviewed
        assert str(outbox[0]["From"]) == "other@example.com"

    def test_switching_account_while_details_loads_does_not_mislabel(
            self, ready, outbox):
        """The account was read after the Details reply arrived, so a switch
        in between tagged the first account's id with the second."""
        from htmail.mail import accounts
        other = accounts.save_account({
            "label": "Other", "host": "smtp.other.test", "port": 587,
            "user": "me@other.test", "from_addr": "me@other.test"})
        accounts.set_password(other["id"], "pw")
        ready.evaluate("loadAccounts()")
        ready.evaluate("""() => {
            const real = window.fetch;
            window.fetch = (url, opts) => url === '/api/message/details'
                ? new Promise((done) => setTimeout(
                    () => done(real(url, opts)), 800))
                : real(url, opts);
        }""")
        ready.click("#details-btn")
        ready.select_option("#account-select", other["id"])
        ready.wait_for_selector("#details-dialog[open]")
        ready.click("#details-dialog button")
        ready.click("#send-btn")
        status = _status(ready, "Sent to")
        assert outbox[0]["Message-ID"].endswith("@other.test>"), status
