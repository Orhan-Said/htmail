"""End-to-end tests for the composer UI.

Every other layer is covered by unit tests; this covers the one that only a
browser can exercise. Skipped when Playwright is not installed, so the default
`pytest` run stays fast and dependency-free:

    pip install pytest-playwright && playwright install chromium
    pytest -m e2e
"""
import re
import socket
import threading

import pytest

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="playwright is not installed")

pytestmark = pytest.mark.e2e


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def browser():
    """Launched once for the module. Starting Chromium per test costs more
    than every assertion in this file put together."""
    playwright = playwright_api.sync_playwright().start()
    instance = playwright.chromium.launch()
    yield instance
    instance.close()
    playwright.stop()


@pytest.fixture
def server(tmp_path):
    """The real app on a real port. conftest's isolated_home fixture has
    already pointed HTMAIL_HOME at a temporary directory."""
    from werkzeug.serving import make_server

    from htmail import app as app_module

    httpd = make_server("127.0.0.1", _free_port(), app_module.create_app(),
                        threaded=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        thread.join(timeout=5)


@pytest.fixture
def page(browser, server):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server)
    # `htmail` is a top-level const in a classic script, so it lives in the
    # global lexical scope and is NOT a property of window. Reference it bare.
    page.wait_for_function("() => typeof htmail !== 'undefined' && htmail.doc")
    page.wait_for_function(
        "() => document.getElementById('preview').srcdoc.length > 0")
    page.errors = errors
    yield page
    context.close()


def test_loads_with_a_preset_and_a_rendered_preview(page):
    assert page.evaluate("htmail.doc.preset").startswith("builtin:")
    srcdoc = page.evaluate("document.getElementById('preview').srcdoc")
    assert srcdoc.startswith("<!DOCTYPE html>")
    assert page.errors == []


def test_all_nineteen_builtins_are_listed(page):
    count = page.evaluate(
        "htmail.presets.filter(p => p.source === 'builtin').length")
    assert count == 19


def test_switching_preset_changes_the_preview(page):
    before = page.evaluate("document.getElementById('preview').srcdoc")
    page.evaluate("htmail.dirty = false")
    page.evaluate("loadPreset('builtin:newsletter')")
    page.wait_for_function(
        "() => document.getElementById('preview').srcdoc.includes('shipped')")
    after = page.evaluate("document.getElementById('preview').srcdoc")
    assert before != after
    assert page.errors == []


def test_every_element_type_can_be_added(page):
    types = page.evaluate("Object.keys(NEW_BLOCK)")
    assert len(types) == 12
    for block_type in types:
        page.evaluate(f"addBlock('body', {block_type!r})")
    page.wait_for_function(
        "() => htmail.doc.body.blocks.length >= 12 && !htmail.errorPath")
    assert page.evaluate("htmail.errorPath") is None
    assert page.errors == []


def test_a_rejected_url_is_reported_on_the_offending_block(page):
    page.evaluate("addBlock('body', 'button')")
    page.evaluate(
        "htmail.doc.body.blocks.at(-1).href = 'javascript:alert(1)'; touch()")
    page.wait_for_selector(".block.has-error")
    assert ".href" in page.evaluate("htmail.errorPath")
    assert "javascript" in page.inner_text(".block-error")


def test_the_preview_recovers_once_the_url_is_repaired(page):
    page.evaluate("addBlock('body', 'button')")
    page.evaluate(
        "htmail.doc.body.blocks.at(-1).href = 'javascript:alert(1)'; touch()")
    page.wait_for_selector(".block.has-error")
    page.evaluate(
        "htmail.doc.body.blocks.at(-1).href = 'https://example.com'; touch()")
    page.wait_for_function("() => htmail.errorPath === null")
    assert page.query_selector(".block.has-error") is None


def test_blocks_can_be_reordered_and_removed(page):
    page.evaluate("addBlock('body', 'heading')")
    page.wait_for_function("() => htmail.doc.body.blocks.at(-1).type === 'heading'")
    block_id = page.evaluate("htmail.doc.body.blocks.at(-1).id")
    page.evaluate(f"moveBlock('body', {block_id!r}, -1)")
    assert page.evaluate(f"htmail.doc.body.blocks.at(-2).id === {block_id!r}")
    page.evaluate(f"removeBlock('body', {block_id!r})")
    assert page.evaluate(
        f"htmail.doc.body.blocks.every(b => b.id !== {block_id!r})")


def test_emptying_a_zone_leaves_a_valid_document(page):
    page.evaluate("""
        for (const zone of ZONES) { htmail.doc[zone].blocks = []; }
        renderEditor(); touch();
    """)
    page.wait_for_function("() => htmail.errorPath === null")
    assert page.evaluate(
        "document.querySelectorAll('#zones .empty').length") == 3
    assert page.errors == []


def test_the_empty_state_does_not_assume_a_desktop_layout(page):
    page.evaluate("htmail.doc.header.blocks = []; renderEditor();")
    text = page.inner_text("#zones .empty")
    assert "left" not in text.lower()


def test_saving_and_deleting_a_user_preset(page):
    page.evaluate("""
        window.prompt = () => 'My E2E Preset';
        window.confirm = () => true;
    """)
    page.evaluate("saveCurrentAsPreset()")
    page.wait_for_function(
        "() => htmail.presets.some(p => p.id === 'user:my-e2e-preset')")
    page.evaluate("""
        api('/api/presets/user:my-e2e-preset', {method: 'DELETE'})
          .then(() => loadPresetList())
    """)
    page.wait_for_function(
        "() => !htmail.presets.some(p => p.id === 'user:my-e2e-preset')")


# Linux Chromium's fonts are wider than macOS's: CI found the Subject field
# squeezed to 22px with its label hanging past the edge of the page, a layout
# that passed here. Letter spacing stands in for a wider font on any platform.
WIDER_TEXT = "* { letter-spacing: 2px !important; }"


@pytest.mark.parametrize("style", ["", WIDER_TEXT],
                         ids=["default-text", "wider-text"])
def test_mobile_layout_has_no_horizontal_overflow(page, style):
    if style:
        page.add_style_tag(content=style)
    page.set_viewport_size({"width": 390, "height": 840})
    page.wait_for_timeout(300)
    overflow = page.evaluate(
        "document.documentElement.scrollWidth > window.innerWidth + 1")
    squeezed = page.evaluate("""
        [...document.querySelectorAll('.field')]
          .filter(f => f.offsetParent && f.scrollWidth > f.clientWidth + 1)
          .map(f => f.querySelector('.label').textContent.trim())
    """)
    assert (overflow, squeezed) == (False, [])


class TestAppearance:
    """The theme toggle, and the guarantee that it never touches the email."""

    def test_defaults_to_following_the_system(self, page):
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") is None
        assert page.evaluate("htmail.theme") == "system"

    def test_cycles_system_light_dark(self, page):
        seen = []
        for _ in range(4):
            page.evaluate("cycleTheme()")
            seen.append(page.evaluate("htmail.theme"))
        assert seen == ["light", "dark", "system", "light"]

    def test_an_explicit_choice_sets_the_attribute(self, page):
        page.evaluate("applyTheme('dark')")
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") == "dark"
        page.evaluate("applyTheme('light')")
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") == "light"

    def test_system_clears_the_attribute_and_the_stored_value(self, page):
        page.evaluate("applyTheme('dark')")
        page.evaluate("applyTheme('system')")
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") is None
        assert page.evaluate("localStorage.getItem('htmail-theme')") is None

    def test_choice_survives_a_reload_without_flashing(self, page):
        page.evaluate("applyTheme('dark')")
        page.reload()
        page.wait_for_function("() => typeof htmail !== 'undefined'")
        # The inline head script must have applied it before first paint,
        # which means the attribute is present the moment scripting resumes.
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") == "dark"

    def test_dark_actually_darkens_the_chrome(self, page):
        page.evaluate("applyTheme('light')")
        light = page.evaluate(
            "getComputedStyle(document.body).backgroundColor")
        page.evaluate("applyTheme('dark')")
        dark = page.evaluate(
            "getComputedStyle(document.body).backgroundColor")
        assert light != dark

        def brightness(rgb):
            return sum(int(n) for n in re.findall(r"\d+", rgb)[:3])

        assert brightness(dark) < brightness(light)

    def test_the_toggle_is_labelled_for_screen_readers(self, page):
        for theme, expected in (("system", "system"), ("light", "light"),
                                ("dark", "dark")):
            page.evaluate(f"applyTheme('{theme}')")
            label = page.get_attribute("#theme-toggle", "aria-label")
            assert expected in label.lower(), label

    def test_the_toggle_does_not_shift_the_layout_as_it_cycles(self, page):
        widths = set()
        for theme in ("system", "light", "dark"):
            page.evaluate(f"applyTheme('{theme}')")
            box = page.query_selector("#theme-toggle").bounding_box()
            widths.add(round(box["width"]))
        assert len(widths) == 1, f"toggle width changes across states: {widths}"

    def test_the_email_preview_is_unaffected_by_the_app_theme(self, page):
        """The whole point of the preview is that it shows what recipients
        get. Darkening it would make it lie."""
        page.evaluate("applyTheme('light')")
        page.wait_for_timeout(400)
        light_srcdoc = page.evaluate(
            "document.getElementById('preview').srcdoc")
        page.evaluate("applyTheme('dark')")
        page.wait_for_timeout(400)
        dark_srcdoc = page.evaluate(
            "document.getElementById('preview').srcdoc")
        assert light_srcdoc == dark_srcdoc

    def test_the_preview_sheet_stays_white_in_dark_mode(self, page):
        page.evaluate("applyTheme('dark')")
        background = page.evaluate(
            "getComputedStyle(document.getElementById('preview'))"
            ".backgroundColor")
        assert background in ("rgb(255, 255, 255)", "rgba(255, 255, 255, 1)")


class TestPresetFeed:
    """The feed, driven through the real UI against a stubbed opener."""

    @staticmethod
    def _stub(page, presets=None, fail=False):
        """Replaces window.fetch for the feed endpoints only, so the browser
        never needs a network and the server never needs a real feed."""
        catalogue = presets if presets is not None else [
            {"id": "newsletter", "name": "Newsletter", "kind": "update",
             "description": "Tighter footer.", "revision": 3,
             "installed_revision": 1},
            {"id": "black-friday", "name": "Black Friday", "kind": "new",
             "description": "One offer, one day.", "revision": 1,
             "installed_revision": None},
        ]
        page.evaluate(
            """([catalogue, fail]) => {
                const real = window.fetch;
                window.__installed = [];
                window.fetch = (url, opts) => {
                    if (typeof url === 'string' && url.startsWith('/api/feed')) {
                        if (fail) {
                            return Promise.resolve(new Response(
                                JSON.stringify({error: 'could not reach the feed'}),
                                {status: 502,
                                 headers: {'Content-Type': 'application/json'}}));
                        }
                        let body = {url: 'https://example.com/f/index.json',
                                    last_checked: 1, auto_check: true,
                                    ever_installed: true, available: catalogue};
                        if (url === '/api/feed/install') {
                            const ids = JSON.parse(opts.body).ids;
                            window.__installed = ids;
                            body = {installed: ids.map(id => ({id: 'remote:' + id}))};
                        }
                        return Promise.resolve(new Response(JSON.stringify(body),
                            {status: 200,
                             headers: {'Content-Type': 'application/json'}}));
                    }
                    return real(url, opts);
                };
            }""",
            [catalogue, fail])

    def test_a_fresh_install_shows_no_update_banner(self, page):
        assert page.is_hidden("#feed-banner")

    def test_the_banner_summarises_updates_and_new_presets(self, page):
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        text = page.inner_text("#feed-banner")
        assert "1 update" in text
        assert "1 new" in text

    def test_the_banner_is_for_new_presets_not_yet_seen(self, page):
        """The feed has far more than anybody installs, so what they have
        looked at and left would be announced for good."""
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.keyboard.press("Escape")
        assert page.inner_text("#feed-banner-text") == "1 update available"
        page.reload()
        page.wait_for_function("() => typeof htmail !== 'undefined' "
                               "&& htmail.doc")
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        assert page.inner_text("#feed-banner-text") == "1 update available"

    def test_with_everything_seen_there_is_no_banner(self, page):
        self._stub(page, presets=[
            {"id": "a", "name": "A", "kind": "new", "description": "",
             "revision": 1, "installed_revision": None}])
        page.click("#feed-browse")
        page.wait_for_selector(".feed-row")
        assert page.is_hidden("#feed-banner")

    def test_opening_the_sheet_lists_what_is_available(self, page):
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.wait_for_selector(".feed-row")
        assert len(page.query_selector_all(".feed-row")) == 2

    def test_an_update_shows_the_revision_change_and_new_shows_new(self, page):
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.wait_for_selector(".feed-tag")
        # CSS uppercases these, and inner_text reflects the rendered form.
        tags = [t.inner_text().lower()
                for t in page.query_selector_all(".feed-tag")]
        assert any("r1" in t and "r3" in t for t in tags), tags
        assert any(t.strip() == "new" for t in tags), tags

    def test_installing_sends_only_the_ticked_presets(self, page):
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.wait_for_selector(".feed-row input")
        page.get_by_role("checkbox", name="Newsletter").uncheck()
        page.get_by_role("checkbox", name="Black Friday").check()
        page.click("#feed-install")
        page.wait_for_function("() => window.__installed.length > 0")
        assert page.evaluate("window.__installed") == ["black-friday"]

    def test_a_feed_failure_is_reported_and_does_not_break_the_editor(
            self, page):
        self._stub(page, fail=True)
        page.click("#feed-browse")
        # Not "textContent !== ''": checkFeed sets "Checking..." first, so
        # waiting for non-empty resolves on the in-flight state.
        page.wait_for_function(
            "() => document.getElementById('feed-status')"
            ".classList.contains('is-error')")
        assert "could not reach" in page.inner_text("#feed-status")
        # the composer is unaffected
        page.evaluate("document.getElementById('feed-dialog').close()")
        page.evaluate("addBlock('body', 'paragraph')")
        page.wait_for_function("() => htmail.errorPath === null")
        assert page.errors == []

    def test_the_source_url_is_shown_so_it_is_never_a_mystery(self, page):
        self._stub(page)
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.wait_for_selector("#feed-source")
        assert "https://" in page.inner_text("#feed-source")


class TestInstalledPresetsAreVisible:
    """The rail rendered only builtin and user groups, so every downloaded
    preset was invisible -- and one shadowing a builtin removed it entirely.

    The earlier tests checked htmail.presets, the data array. These assert on
    the rendered list, which is what a person actually sees.
    """

    @staticmethod
    def _stub_presets(page, presets):
        page.evaluate(
            """(presets) => {
                const real = window.fetch;
                window.fetch = (url, opts) => {
                    if (url === '/api/presets') {
                        return Promise.resolve(new Response(
                            JSON.stringify({presets}),
                            {status: 200,
                             headers: {'Content-Type': 'application/json'}}));
                    }
                    return real(url, opts);
                };
            }""", presets)

    def _entry(self, source, slug, name):
        return {"id": f"{source}:{slug}", "slug": slug, "name": name,
                "description": "", "revision": 1, "source": source}

    def test_a_downloaded_preset_appears_in_the_rail(self, page):
        self._stub_presets(page, [
            self._entry("builtin", "announcement", "Announcement"),
            self._entry("remote", "black-friday", "Black Friday"),
        ])
        page.evaluate("loadPresetList()")
        page.wait_for_function(
            "() => [...document.querySelectorAll('.preset')]"
            ".some(e => e.textContent.includes('Black Friday'))")
        names = [e.inner_text() for e in page.query_selector_all(".preset")]
        assert any("Black Friday" in n for n in names), names

    def test_the_downloaded_group_is_labelled(self, page):
        self._stub_presets(page, [
            self._entry("remote", "black-friday", "Black Friday")])
        page.evaluate("loadPresetList()")
        page.wait_for_selector(".preset-group")
        groups = [g.inner_text().lower()
                  for g in page.query_selector_all(".preset-group")]
        assert any("download" in g for g in groups), groups

    def test_a_shadowing_update_still_shows_one_entry(self, page):
        """The bundled newsletter is replaced, not removed: exactly one
        Newsletter must be visible, and it must be the downloaded one."""
        self._stub_presets(page, [
            self._entry("builtin", "announcement", "Announcement"),
            self._entry("remote", "newsletter", "Newsletter"),
        ])
        page.evaluate("loadPresetList()")
        page.wait_for_function(
            "() => [...document.querySelectorAll('.preset')]"
            ".some(e => e.textContent.includes('Newsletter'))")
        names = [e.inner_text() for e in page.query_selector_all(".preset")]
        assert sum("Newsletter" in n for n in names) == 1, names

    def test_a_downloaded_preset_can_be_removed_from_the_rail(self, page):
        self._stub_presets(page, [
            self._entry("remote", "black-friday", "Black Friday")])
        page.evaluate("loadPresetList()")
        page.wait_for_selector(".preset-del")
        assert page.query_selector(".preset-del") is not None

    def test_builtin_presets_carry_no_delete_control(self, page):
        self._stub_presets(page, [
            self._entry("builtin", "announcement", "Announcement")])
        page.evaluate("loadPresetList()")
        page.wait_for_selector(".preset")
        assert page.query_selector(".preset-del") is None
