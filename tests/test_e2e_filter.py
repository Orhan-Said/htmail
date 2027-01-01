"""Browser tests for searching and filtering presets.

One filter serves the rail and Get more, so most of it is tested in Get more
and the rail has tests for what is its own. Shares its fixtures with
test_e2e, and like it is skipped without Playwright.
"""
# ruff: noqa: F811
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail import app as app_module
from htmail import marks, store
from htmail import tags as vocabulary
from tests import test_e2e
from tests.feed_packs import build, write_big_pack, write_preset
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures
from tests.test_e2e_groups import DOCUMENT, texts, ticked
from tests.test_search import LETTERS

pytestmark = pytest.mark.e2e

FEED, RAIL = "#feed-dialog", ".rail"

PACK = [
    ("black-friday", "Black Friday", ["offer", "shop", "plain", "dark",
                                      "white"]),
    ("christmas-dinner", "Christmas: Dinner", [
        "invitation", "personal", "food", "elegant", "dark", "red"]),
    ("christmas-robin", "Christmas: Robin", [
        "greeting", "personal", "animals", "playful", "light", "red"]),
    ("christmas-sale", "Christmas: Sale", [
        "offer", "shop", "gifts", "elegant", "dark", "green"]),
    ("nowruz-fire", "Nowruz: Çərşənbə", [
        "invitation", "community", "lights", "playful", "dark", "orange"]),
    ("nowruz-sweets", "Nowruz: Şəkərbura", [
        "thank-you", "personal", "food", "playful", "light", "yellow"]),
]


@pytest.fixture(scope="module")
def pack(tmp_path_factory):
    directory = tmp_path_factory.mktemp("tagged")
    for slug, name, _ in PACK:
        write_preset(directory, slug, name)
    (directory / "tags.toml").write_text(
        "".join(f"{slug} = {tags}\n" for slug, _, tags in PACK), "utf-8")
    build(directory)
    return directory


def open_feed(page, directory, monkeypatch):
    monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
    monkeypatch.setattr(app_module, "FEED_OPENER", directory_opener(directory))
    page.click("#feed-browse")
    page.wait_for_selector(".feed-item", state="attached")
    return page


@pytest.fixture
def dialog(page, pack, monkeypatch):
    """Get more, open on the six presets of PACK."""
    return open_feed(page, pack, monkeypatch)


def search(tab, words, scope=FEED):
    tab.fill(f"{scope} .filter-query", words)


def panel(tab, scope=FEED):
    if tab.get_attribute(f"{scope} .filter-toggle", "aria-expanded") != "true":
        tab.click(f"{scope} .filter-toggle")
    return tab.locator(f"{scope} .filter-panel")


def choose(tab, *labels, scope=FEED):
    for label in labels:
        panel(tab, scope).locator(".choice", has=tab.get_by_text(
            label, exact=True)).locator("input").click()


def facet(tab, legend, scope=FEED):
    """What a facet offers: {label: count}, and those that are disabled."""
    box = panel(tab, scope).locator(".facet", has=tab.locator(
        "legend", has_text=legend))
    choices = box.locator(".choice").evaluate_all(
        "all => all.map(c => [c.querySelector('.choice-name').textContent,"
        " Number(c.querySelector('.choice-count').textContent),"
        " c.querySelector('input').disabled])")
    return ({label: count for label, count, _ in choices},
            [label for label, _, disabled in choices if disabled])


def offered(tab):
    """The presets on show in Get more, by id."""
    return tab.evaluate("[...document.querySelectorAll('.feed-row input')]"
                        ".filter(b => b.checkVisibility()).map(b => b.value)")


def summary(tab, scope=FEED):
    return tab.text_content(f"{scope} .filter-found")


def chips(tab, scope=FEED):
    return texts(tab, f"{scope} .filter-chip")


@pytest.mark.parametrize("written, compared", LETTERS)
def test_the_page_compares_letters_as_the_server_does(page, written, compared):
    assert page.evaluate("t => foldText(t)", written) == compared


@pytest.mark.parametrize("one", [
    "Caf\u00e9", "Cafe\u0301", "IŞIQ", "ışıq", "I\u0307lk", "Q-1", "ΟΔΟΣ"])
def test_the_page_tells_own_tags_apart_as_the_server_does(page, one):
    assert page.evaluate("ownTagKey", one) == vocabulary.own_key(one)


def test_thousands_of_accents_take_the_page_no_time(page):
    assert page.evaluate("""() => {
        const text = "a" + "\\u0344".repeat(40000) + "\\u0323".repeat(40000);
        const began = performance.now();
        return [foldText(text), performance.now() - began < 1000];
    }""") == ["a", True]


class TestSearch:
    @pytest.mark.parametrize("words, found", [
        ("sekerbura", ["nowruz-sweets"]),
        ("CERSENBE", ["nowruz-fire"]),
        ("christmas", ["christmas-dinner", "christmas-robin",
                       "christmas-sale"]),
        ("dinner christmas", ["christmas-dinner"]),
        ("about black", ["black-friday"]),
        ("thank you", ["nowruz-sweets"]),
        ("  food   ", ["christmas-dinner", "nowruz-sweets"]),
        ("christmas nowruz", []),
        (".*", []),
    ])
    def test_every_word_must_be_somewhere(self, dialog, words, found):
        search(dialog, words)
        assert offered(dialog) == found
        assert summary(dialog) == f"{len(found)} of 6"

    def test_groups_open_by_themselves_and_go_back(self, dialog):
        nowruz = dialog.locator(".occasion", has_text="Nowruz")
        nowruz.locator("summary").click()
        search(dialog, "robin")
        assert texts(dialog, ".feed-group .occasion-name") == ["Christmas"]
        assert offered(dialog) == ["christmas-robin"]
        search(dialog, "")
        assert offered(dialog) == ["black-friday", "nowruz-fire",
                                   "nowruz-sweets"]
        assert summary(dialog) == ""

    def test_a_group_closed_while_searching_stays_closed_until_the_next_word(
            self, dialog):
        search(dialog, "christmas")
        dialog.locator(".occasion-head").click()
        assert offered(dialog) == []
        dialog.locator(".feed-group-all").click()
        assert offered(dialog) == []
        search(dialog, "christmas in")
        assert offered(dialog) == ["christmas-dinner", "christmas-robin"]

    def test_the_persons_own_choice_of_open_groups_comes_back(self, dialog):
        christmas = dialog.locator(".occasion", has_text="Christmas")
        christmas.locator("summary").click()
        search(dialog, "e")
        christmas.locator("summary").click()
        dialog.evaluate("renderFeedList()")
        assert offered(dialog) == ["black-friday", "nowruz-fire",
                                   "nowruz-sweets"]
        search(dialog, "")
        assert offered(dialog) == ["black-friday", "christmas-dinner",
                                   "christmas-robin", "christmas-sale"]

    def test_nothing_found_says_so_and_offers_to_clear(self, dialog):
        search(dialog, "xyzzy")
        assert "No presets match" in dialog.inner_text("#feed-list")
        dialog.click("#feed-list button")
        assert len(dialog.query_selector_all(".feed-row")) == 6
        assert dialog.input_value(f"{FEED} .filter-query") == ""
        assert dialog.evaluate("document.activeElement.className") == \
            "filter-query"

    def test_with_nothing_available_there_is_nothing_to_search(self, page):
        page.evaluate("document.getElementById('feed-dialog').showModal()")
        assert page.locator("#feed-list .empty").is_visible()
        assert page.locator(f"{FEED} .filter-query").is_hidden()
        assert page.locator(f"{FEED} .filter-toggle").is_hidden()

    def test_text_from_the_feed_is_only_ever_text(self, page):
        test_e2e.TestPresetFeed._stub(page, presets=[{
            "id": "a", "name": "<b>X</b>: <i>Y</i>", "kind": "new",
            "description": "<img src=x onerror='window.__ran=1'>",
            "revision": 1, "installed_revision": None, "favorite": False,
            "tags": ["from-later"], "own_tags": ["<u>mine</u>"]}])
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        assert facet(page, "Occasion") == ({"<b>X</b>": 1}, [])
        assert facet(page, "More") == ({"From later": 1}, [])
        assert facet(page, "My tags") == ({"<u>mine</u>": 1}, [])
        choose(page, "<b>X</b>", "<u>mine</u>")
        assert chips(page) == ["<u>mine</u>", "<b>X</b>"]
        assert page.locator("#feed-dialog :is(b, i, u, img)").count() == 0
        assert page.evaluate("window.__ran") is None


class TestFacets:
    def test_what_is_offered(self, dialog):
        legends = panel(dialog).locator("legend").all_text_contents()
        assert legends == ["Occasion", "Type", "For", "Picture", "Style",
                           "Background", "Color"]
        assert facet(dialog, "Occasion") == (
            {"Christmas": 3, "Nowruz": 2}, [])
        assert facet(dialog, "Type") == (
            {"Invitation": 2, "Greeting": 1, "Thank you": 1, "Offer": 2}, [])
        assert facet(dialog, "Color") == (
            {"Red": 2, "Orange": 1, "Yellow": 1, "Green": 1, "White": 1}, [])

    def test_or_inside_a_facet_and_between_facets(self, dialog):
        choose(dialog, "Invitation")
        assert offered(dialog) == ["christmas-dinner", "nowruz-fire"]
        choose(dialog, "Offer")
        assert offered(dialog) == ["black-friday", "christmas-dinner",
                                   "christmas-sale", "nowruz-fire"]
        choose(dialog, "Red")
        assert offered(dialog) == ["christmas-dinner"]

    def test_counts_are_what_a_choice_would_give(self, dialog):
        choose(dialog, "Invitation")
        assert facet(dialog, "Type")[0] == {
            "Invitation": 2, "Greeting": 1, "Thank you": 1, "Offer": 2}
        assert facet(dialog, "Color") == (
            {"Red": 1, "Orange": 1, "Yellow": 0, "Green": 0, "White": 0},
            ["Yellow", "Green", "White"])
        search(dialog, "christmas")
        assert facet(dialog, "Type") == (
            {"Invitation": 1, "Greeting": 1, "Thank you": 0, "Offer": 1},
            ["Thank you"])

    def test_a_choice_made_can_always_be_undone(self, dialog):
        choose(dialog, "Yellow")
        search(dialog, "robin")
        assert offered(dialog) == []
        assert facet(dialog, "Color") == (
            {"Red": 1, "Orange": 0, "Yellow": 0, "Green": 0, "White": 0},
            ["Orange", "Green", "White"])
        choose(dialog, "Yellow")
        assert offered(dialog) == ["christmas-robin"]

    def test_choices_show_while_the_panel_is_closed(self, dialog):
        choose(dialog, "Dark", "Offer", "Christmas")
        dialog.click(f"{FEED} .filter-toggle")
        assert dialog.locator(f"{FEED} .filter-panel").is_hidden()
        assert chips(dialog) == ["Christmas", "Offer", "Dark"]
        assert summary(dialog) == "1 of 6"
        assert " ".join(dialog.text_content(
            f"{FEED} .filter-toggle").split()) == "Filter 3"
        dialog.get_by_role("button", name="Remove the filter Christmas"
                           ).click()
        assert offered(dialog) == ["black-friday", "christmas-sale"]
        assert dialog.evaluate("document.activeElement.textContent") == "Offer"

    def test_one_button_clears_everything(self, dialog):
        search(dialog, "christmas")
        choose(dialog, "Dark", "Offer")
        dialog.click(f"{FEED} .filter-clear")
        assert (chips(dialog), summary(dialog)) == ([], "")
        assert dialog.input_value(f"{FEED} .filter-query") == ""
        assert panel(dialog).locator("input:checked").count() == 0
        assert len(dialog.query_selector_all(".feed-row")) == 6
        assert dialog.locator(f"{FEED} .filter-clear").is_hidden()

    def test_favorites_only(self, dialog):
        assert panel(dialog).get_by_label("Favorites only").is_disabled()
        dialog.get_by_role("button", name="Favorite Black Friday").click()
        choose(dialog, "Favorites only")
        assert offered(dialog) == ["black-friday"]
        assert chips(dialog) == ["Favorites only"]

    def test_unstarring_there_leaves_the_row_until_the_filter_changes(
            self, dialog):
        dialog.get_by_role("button", name="Favorite Black Friday").click()
        choose(dialog, "Favorites only")
        star = dialog.get_by_role("button", name="Favorite Black Friday")
        star.click()
        assert offered(dialog) == ["black-friday"]
        assert star.get_attribute("aria-pressed") == "false"
        search(dialog, "b")
        assert offered(dialog) == []


class TestKeyboard:
    def test_the_whole_filter(self, dialog):
        dialog.focus(f"{FEED} .filter-query")
        dialog.keyboard.press("Tab")
        dialog.keyboard.press("Enter")
        assert dialog.locator(f"{FEED} .filter-panel").is_visible()
        dialog.keyboard.press("Tab")         # past a disabled Favorites only
        dialog.keyboard.press("Space")
        assert chips(dialog) == ["Christmas"]
        assert dialog.evaluate(
            "document.activeElement.closest('.choice').textContent"
        ).startswith("Christmas")

    def test_escape_closes_the_panel_then_the_search_then_the_dialog(
            self, dialog):
        search(dialog, "robin")
        panel(dialog)
        dialog.focus(f"{FEED} .filter-query")
        dialog.keyboard.press("Escape")
        assert dialog.locator(f"{FEED} .filter-panel").is_hidden()
        assert dialog.input_value(f"{FEED} .filter-query") == "robin"
        dialog.keyboard.press("Escape")
        assert dialog.input_value(f"{FEED} .filter-query") == ""
        assert len(dialog.query_selector_all(".feed-row")) == 6
        assert dialog.locator(FEED).is_visible()
        dialog.keyboard.press("Escape")
        assert dialog.locator(FEED).is_hidden()

    def test_escape_in_the_panel_goes_back_to_its_button(self, dialog):
        choose(dialog, "Christmas")
        dialog.keyboard.press("Escape")
        assert dialog.evaluate("document.activeElement.className") == \
            "ghost-btn filter-toggle"

    def test_going_through_the_choices_scrolls_only_the_panel(self, dialog):
        """The boxes are out of sight. Placed against the window rather than
        their own words, they made it scroll on into nothing."""
        dialog.set_viewport_size({"width": 1280, "height": 640})
        panel(dialog).locator(".choice input:enabled").last.focus()
        assert dialog.evaluate("""() => {
            const sheet = document.getElementById("feed-dialog");
            const view = sheet.querySelector(".filter-panel")
              .getBoundingClientRect();
            const at = document.activeElement.closest(".choice")
              .getBoundingClientRect();
            return {
              inPanel: at.top >= view.top - 1 && at.bottom <= view.bottom + 1,
              sheetScrolled: sheet.scrollTop,
              sheetGoesOn: sheet.scrollHeight - sheet.clientHeight,
            };
        }""") == {"inPanel": True, "sheetScrolled": 0, "sheetGoesOn": 0}

    def test_a_choice_turned_off_keeps_the_focus(self, dialog):
        """It has no matches then, and a disabled box cannot have it."""
        choose(dialog, "Yellow")
        search(dialog, "robin")
        panel(dialog).locator(".choice", has_text="Yellow").locator(
            "input").focus()
        dialog.keyboard.press("Space")
        assert chips(dialog) == []
        # The browser takes the focus from a disabled box a frame later.
        dialog.wait_for_timeout(100)
        assert dialog.evaluate(
            "document.activeElement.closest('.choice')?.textContent"
        ) == "Yellow 0"


class TestTicksUnderAFilter:
    def test_a_group_tick_takes_only_what_is_shown(self, dialog):
        choose(dialog, "Red")
        dialog.click(".feed-group-all")
        assert ticked(dialog) == ["christmas-dinner", "christmas-robin"]
        assert texts(dialog, ".occasion-count") == ["2 of 2 selected"]
        choose(dialog, "Red")
        assert ticked(dialog) == ["christmas-dinner", "christmas-robin"]
        assert texts(dialog, ".occasion-count") == [
            "2 of 3 selected", "2 presets"]

    def test_hidden_ticks_are_kept_counted_and_installed(self, dialog):
        dialog.locator(".feed-row", has_text="Black Friday").locator(
            "input").check()
        assert dialog.locator("#feed-hidden").is_hidden()
        search(dialog, "robin")
        dialog.click(".feed-row input")
        assert dialog.locator("#feed-hidden").is_visible()
        assert dialog.text_content("#feed-hidden") == (
            "1 selected preset is hidden by the filter.")
        assert dialog.text_content("#feed-install") == "Install selected (2)"
        dialog.locator(".feed-row", has_text="Robin").locator("input").check()
        search(dialog, "xyzzy")
        assert dialog.text_content("#feed-hidden") == (
            "2 selected presets are hidden by the filter.")
        dialog.click("#feed-install")
        dialog.wait_for_function("() => document.getElementById('feed-status')"
                                 ".textContent === 'Installed 2'")
        assert sorted(p["slug"] for p in store.list_presets()
                      if p["source"] == "remote") == [
            "black-friday", "christmas-robin"]

    def test_clearing_a_shown_group_leaves_the_hidden_ticks(self, dialog):
        dialog.locator(".feed-row", has_text="Black Friday").locator(
            "input").check()
        dialog.locator(".feed-group-all").first.click()
        search(dialog, "sale")
        dialog.click(".feed-group-all")
        search(dialog, "")
        assert ticked(dialog) == ["black-friday", "christmas-dinner",
                                  "christmas-robin"]
        assert dialog.locator("#feed-hidden").is_hidden()

    def test_the_filter_stays_through_an_install(self, dialog):
        search(dialog, "christmas")
        dialog.locator(".feed-row", has_text="Robin").locator("input").check()
        dialog.click("#feed-install")
        dialog.wait_for_function(
            "() => document.querySelectorAll('.feed-row').length === 2")
        assert offered(dialog) == ["christmas-dinner", "christmas-sale"]
        assert summary(dialog) == "2 of 5"


@pytest.fixture
def rail(page):
    """PACK downloaded, beside the built-ins and one of the person's own."""
    for slug, name, tags in PACK:
        store.install_remote({"id": slug, "name": name, "revision": 1},
                             DOCUMENT)
        marks.record_tags({slug: tags})
    store.save_preset("Meeting: Monday", DOCUMENT)
    marks.change_own_tags("user", "meeting-monday", add=["Weekly"])
    page.evaluate("loadPresetList()")
    page.wait_for_selector("#preset-list .occasion")
    return page


def listed(tab):
    return tab.evaluate("[...document.querySelectorAll('#preset-list .preset')]"
                        ".filter(b => b.checkVisibility())"
                        ".map(b => b.textContent)")


class TestInTheRail:
    def test_a_search_opens_groups_and_drops_empty_ones(self, rail):
        search(rail, "food", RAIL)
        assert listed(rail) == ["Birthday: Drip cake",
                                "Nowruz: Haft-sin table", "Dinner",
                                "Şəkərbura"]
        assert texts(rail, "#preset-list .preset-group") == [
            "Built-in", "Downloaded"]
        search(rail, "", RAIL)
        assert rail.locator("#preset-list .occasion[open]").count() == 0

    def test_facets_cover_built_in_and_downloaded_presets(self, rail):
        assert facet(rail, "Occasion", RAIL)[0]["Christmas"] == 4
        choose(rail, "Christmas", scope=RAIL)
        assert listed(rail) == ["Christmas: Garland", "Dinner", "Robin",
                                "Sale"]

    def test_a_colon_in_the_persons_own_name_is_not_an_occasion(self, rail):
        assert "Meeting" not in facet(rail, "Occasion", RAIL)[0]
        assert facet(rail, "My tags", RAIL) == ({"Weekly": 1}, [])
        choose(rail, "Weekly", scope=RAIL)
        assert listed(rail) == ["Meeting: Monday"]

    @pytest.mark.parametrize("x, y", [
        (1000, 500),     # the preview, which is a page of its own
        (700, 20),
    ])
    def test_the_panel_floats_beside_the_list(self, rail, x, y):
        box = panel(rail, RAIL).bounding_box()
        assert box["x"] >= 232
        assert box["y"] + box["height"] <= 900
        choose(rail, "Christmas", scope=RAIL)
        assert panel(rail, RAIL).is_visible()
        rail.mouse.click(x, y)
        rail.wait_for_selector(f"{RAIL} .filter-panel", state="hidden")

    def test_nothing_typed_takes_one_line(self, rail):
        assert rail.locator(f"{RAIL} .filter-line"
                            ).bounding_box()["height"] <= 46
        assert rail.locator(f"{RAIL} .filter-active"
                            ).bounding_box()["height"] == 0

    def test_the_search_stays_in_reach_down_a_long_list(self, rail):
        rail.locator("#preset-list .preset").last.scroll_into_view_if_needed()
        assert rail.evaluate(
            "() => { const b = document.querySelector('.rail .filter-query')"
            ".getBoundingClientRect(); return document.elementFromPoint("
            "b.x + 5, b.y + b.height / 2).className }") == "filter-query"

    def test_a_filter_starts_the_list_from_the_top(self, rail):
        rail.set_viewport_size({"width": 1280, "height": 560})
        rail.locator("#preset-list .preset").last.scroll_into_view_if_needed()
        view = "document.querySelector('#preset-list')" \
               ".closest('.rail-section')"
        assert rail.evaluate(f"{view}.scrollTop") > 0
        search(rail, "e", RAIL)
        assert rail.evaluate(f"{view}.scrollTop") == 0
        assert rail.evaluate(
            f"{view}.scrollHeight - {view}.clientHeight") > 0

    def test_going_back_by_keyboard_nothing_hides_under_the_search(self,
                                                                   rail):
        rail.set_viewport_size({"width": 1280, "height": 640})
        for head in rail.locator("#preset-list summary").all():
            head.click()
        rail.locator("#preset-list .preset").last.focus()
        hidden = []
        for _ in range(100):
            rail.keyboard.press("Shift+Tab")
            name, inside, seen = rail.evaluate("""() => {
                const at = document.activeElement;
                const box = at.getBoundingClientRect();
                const top = document.elementFromPoint(
                    box.x + box.width / 2, box.y + box.height / 2);
                return [at.getAttribute("aria-label") ?? at.textContent,
                        document.getElementById("preset-list").contains(at),
                        at.contains(top)];
            }""")
            if not inside:
                break
            hidden += [] if seen else [name]
        assert not inside
        assert hidden == []

    def test_a_short_window_still_shows_what_was_found(self, rail):
        rail.set_viewport_size({"width": 1280, "height": 640})
        choose(rail, "Christmas", "Dark", scope=RAIL)
        foot = rail.locator(".rail-actions").bounding_box()["y"]
        rows = rail.locator("#preset-list .preset")
        assert rows.all_text_contents() == ["Christmas: Garland", "Dinner",
                                            "Sale"]
        assert rows.first.bounding_box()["y"] + 31 <= foot

    def test_nothing_found(self, rail):
        search(rail, "xyzzy", RAIL)
        assert "No presets match" in rail.inner_text("#preset-list")
        rail.click("#preset-list button")
        assert "Announcement" in listed(rail)


def test_a_big_feed_stays_quick_to_type_through(page, tmp_path, monkeypatch):
    directory = tmp_path / "big"
    directory.mkdir()
    write_big_pack(directory)
    open_feed(page, directory, monkeypatch)
    spent = page.evaluate("""() => {
        const box = document.querySelector('#feed-dialog .filter-query');
        const times = [];
        for (const words of ['d', 'de', 'des', 'design', 'design 0', '']) {
            const start = performance.now();
            box.value = words;
            box.dispatchEvent(new Event('input', { bubbles: true }));
            document.body.offsetHeight;
            times.push(performance.now() - start);
        }
        return Math.max(...times);
    }""")
    assert spent < 150
