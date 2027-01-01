"""Browser tests for favorites, deleting, and the person's own tags."""
# ruff: noqa: F811
import json

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail import marks, store
from tests.feed_packs import build, write_preset
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures
from tests.test_e2e_filter import (  # noqa: F401  fixtures
    RAIL,
    choose,
    dialog,
    facet,
    listed,
    offered,
    open_feed,
    pack,
    rail,
    search,
)
from tests.test_e2e_groups import DOCUMENT, texts, ticked

pytestmark = pytest.mark.e2e


def row(tab, name, section="all"):
    """A preset's row in the list, or in the Favorites section."""
    return tab.locator(
        f"#preset-list .preset-row[data-section={section}]",
        has=tab.locator(".preset", has_text=name))


def star(tab, name, section="all"):
    return row(tab, name, section).locator(".star")


def favorites(tab):
    return texts(tab, "#preset-list [data-section=favorites] .preset")


def headings(tab):
    return texts(tab, "#preset-list .preset-group")


def leave(tab):
    tab.mouse.move(700, 300)


def saved(tab, preset_id, favorite):
    """Wait until the server has it."""
    tab.evaluate("marking")
    entry = next(p for p in store.list_presets() if p["id"] == preset_id)
    assert entry["favorite"] is favorite


def answer_later(tab, url):
    """Holds back the page's next answer from `url`, which the server has
    given by then. Later ones pass. arrived(tab, release)() lets it
    through."""
    release = []

    def handle(route):
        if release:
            return route.continue_()
        response = route.fetch()
        release.append(lambda: route.fulfill(response=response))
    tab.route(url, handle)
    return release


def arrived(tab, held):
    """The first thing a route put in `held`, waiting for it if need be."""
    for _ in range(500):
        if held:
            return held[0]
        tab.wait_for_timeout(20)
    raise AssertionError("the page sent no such request in 10 seconds")


def begin(tab, call):
    """Start something in the page without waiting for it to finish."""
    tab.evaluate(f"() => {{ window.__done = false; "
                 f"{call}.then(() => {{ window.__done = true; }}); }}")


def finished(tab):
    tab.wait_for_function("() => window.__done")


class TestFavorites:
    def test_there_is_no_section_without_any(self, rail):
        assert headings(rail) == ["Built-in", "Downloaded", "Yours"]

    def test_a_star_says_what_it_is_and_whether_it_is_on(self, rail):
        button = star(rail, "Announcement")
        assert button.evaluate("e => e.tagName") == "BUTTON"
        assert button.get_attribute("aria-label") == "Favorite Announcement"
        assert button.get_attribute("aria-pressed") == "false"
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        saved(rail, "builtin:announcement", True)

    def test_starring_does_not_move_the_row_under_the_pointer(self, rail):
        button = star(rail, "Newsletter")
        button.hover()
        before = button.bounding_box()
        button.click()
        rail.evaluate("marking")
        assert button.bounding_box() == before
        assert favorites(rail) == []
        leave(rail)
        assert favorites(rail) == ["Newsletter"]
        assert headings(rail)[0] == "Favorites"
        assert listed(rail).count("Newsletter") == 2

    def test_a_section_that_appears_above_moves_nothing_in_view(self, rail):
        button = star(rail, "Meeting: Monday")
        button.click()
        before = button.bounding_box()
        leave(rail)
        assert favorites(rail) == ["Meeting: Monday"]
        assert abs(button.bounding_box()["y"] - before["y"]) <= 1

    def test_nor_when_the_focus_is_elsewhere_by_then(self, rail):
        button = star(rail, "Meeting: Monday")
        button.click()
        rail.evaluate("document.activeElement.blur()")
        before = button.bounding_box()
        leave(rail)
        assert favorites(rail) == ["Meeting: Monday"]
        assert abs(button.bounding_box()["y"] - before["y"]) <= 1

    def test_the_persons_own_preset_has_a_star_of_its_own(self, rail):
        store.save_preset("Newsletter", DOCUMENT)
        rail.evaluate("loadPresetList()")
        rail.wait_for_function("() => htmail.presets.some("
                               "p => p.id === 'user:newsletter')")
        stars = star(rail, "Newsletter")
        assert stars.count() == 2
        stars.nth(1).click()
        assert stars.nth(0).get_attribute("aria-pressed") == "false"
        assert stars.nth(1).get_attribute("aria-pressed") == "true"
        saved(rail, "user:newsletter", True)
        saved(rail, "builtin:newsletter", False)

    def test_a_favorite_from_a_group_has_its_full_name(self, rail):
        marks.set_favorite("remote", "christmas-robin", True)
        rail.evaluate("loadPresetList()")
        rail.wait_for_selector("[data-section=favorites]")
        assert favorites(rail) == ["Christmas: Robin"]

    def test_unstarring_in_the_section_waits_for_the_pointer_too(self, rail):
        for name in ("Announcement", "Newsletter"):
            star(rail, name).click()
        leave(rail)
        assert favorites(rail) == ["Announcement", "Newsletter"]
        star(rail, "Announcement", "favorites").click()
        assert favorites(rail) == ["Announcement", "Newsletter"]
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "false"
        leave(rail)
        assert favorites(rail) == ["Newsletter"]
        saved(rail, "builtin:announcement", False)

    def test_the_keyboard_keeps_its_place(self, rail):
        button = star(rail, "Newsletter")
        button.focus()
        before = button.bounding_box()["y"]
        rail.keyboard.press("Space")
        assert favorites(rail) == ["Newsletter"]
        assert rail.evaluate("document.activeElement.getAttribute("
                             "'aria-label')") == "Favorite Newsletter"
        assert rail.evaluate("document.activeElement.closest('.preset-row')"
                             ".dataset.section") == "all"
        assert abs(star(rail, "Newsletter").bounding_box()["y"] - before) <= 1

    def test_the_keyboard_can_undo_in_the_section(self, rail):
        for slug in ("announcement", "newsletter"):
            marks.set_favorite("builtin", slug, True)
        rail.evaluate("loadPresetList()")
        rail.wait_for_selector("[data-section=favorites]")
        star(rail, "Announcement", "favorites").focus()
        rail.keyboard.press("Space")
        assert favorites(rail) == ["Announcement", "Newsletter"]
        rail.keyboard.press("Space")
        assert favorites(rail) == ["Announcement", "Newsletter"]
        assert rail.evaluate("document.activeElement.closest('.preset-row')"
                             ".dataset.section") == "favorites"
        rail.keyboard.press("Space")
        for _ in range(6):                  # to the end of the section
            rail.keyboard.press("Tab")
        rail.wait_for_function(
            "() => document.querySelectorAll('[data-section=favorites]')"
            ".length === 1")
        assert rail.evaluate(
            "document.activeElement.closest('#preset-list') !== null")

    def test_the_keyboard_can_undo_with_only_favorites_on_show(self, rail):
        for slug in ("announcement", "newsletter"):
            marks.set_favorite("builtin", slug, True)
        rail.evaluate("loadPresetList()")
        rail.wait_for_selector("[data-section=favorites]")
        choose(rail, "Favorites only", scope=RAIL)
        star(rail, "Announcement").focus()
        rail.keyboard.press("Space")
        assert listed(rail) == ["Announcement", "Newsletter"]
        rail.keyboard.press("Space")
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "true"

    def test_quick_presses_end_on_the_last(self, rail):
        button = star(rail, "Announcement")
        for _ in range(5):
            button.click()
        saved(rail, "builtin:announcement", True)

    def test_a_failure_is_said_and_undone(self, rail):
        rail.route("**/favorite", lambda route: route.fulfill(
            status=400, json={"error": "the disk is full"}))
        star(rail, "Announcement").click()
        rail.wait_for_function("() => document.getElementById('status')"
                               ".textContent === 'the disk is full'")
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "false"
        leave(rail)
        assert favorites(rail) == []

    def test_a_filter_lists_each_match_once(self, rail):
        star(rail, "Announcement").click()
        leave(rail)
        search(rail, "announcement", RAIL)
        assert favorites(rail) == []
        assert "Announcement" in listed(rail)
        search(rail, "", RAIL)
        assert favorites(rail) == ["Announcement"]

    def test_one_starred_in_get_more_arrives_starred(self, dialog):
        dialog.get_by_role("button", name="Favorite Black Friday").click()
        dialog.evaluate("marking")
        dialog.locator(".feed-row", has_text="Black Friday").locator(
            "input").check()
        dialog.click("#feed-install")
        dialog.wait_for_selector("[data-section=favorites]", state="attached")
        assert favorites(dialog) == ["Black Friday"]

    def test_get_more_and_the_rail_agree(self, rail, tmp_path, monkeypatch):
        write_preset(tmp_path, "announcement", "Announcement")
        build(tmp_path)
        manifest = json.loads((tmp_path / "index.json").read_text("utf-8"))
        manifest["presets"][0]["revision"] = 99
        (tmp_path / "index.json").write_text(json.dumps(manifest), "utf-8")
        star(rail, "Announcement").click()
        open_feed(rail, tmp_path, monkeypatch)
        in_dialog = rail.locator("#feed-list .star")
        assert in_dialog.get_attribute("aria-pressed") == "true"
        in_dialog.click()
        rail.keyboard.press("Escape")
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "false"
        saved(rail, "builtin:announcement", False)


    def test_a_star_in_the_rail_reaches_a_filtered_get_more(
            self, rail, tmp_path, monkeypatch):
        write_preset(tmp_path, "easter-nest", "Easter: Nest")
        write_preset(tmp_path, "newsletter", "Newsletter")
        build(tmp_path)
        manifest = json.loads((tmp_path / "index.json").read_text("utf-8"))
        manifest["presets"][1]["revision"] = 99
        (tmp_path / "index.json").write_text(json.dumps(manifest), "utf-8")
        marks.set_favorite("remote", "easter-nest", True)
        open_feed(rail, tmp_path, monkeypatch)
        choose(rail, "Favorites only", scope="#feed-dialog")
        rail.evaluate("document.getElementById('feed-dialog').close()")
        star(rail, "Newsletter").click()
        rail.click("#feed-browse")
        assert texts(rail, "#feed-list .feed-row-name") == [
            "Nest", "Newsletter"]


    def test_the_count_in_the_filter_follows_at_once(self, rail):
        panel_count = rail.locator(
            f"{RAIL} .choice", has_text="Favorites only").locator(
            ".choice-count")
        rail.click(f"{RAIL} .filter-toggle")
        assert panel_count.text_content() == "0"
        # With the pointer on it, so the list itself is not drawn again yet.
        star(rail, "Announcement").click()
        assert favorites(rail) == []
        assert panel_count.text_content() == "1"


class TestAnswersThatCrossAMark:
    """A star shows at once and is saved after. A list that was asked for in
    between does not know of it, and must not take it off the page."""

    def test_a_list_asked_for_before_the_star_was_saved(self, rail):
        held = []
        rail.route("**/favorite", held.append)
        star(rail, "Announcement").click()
        begin(rail, "loadPresetList()")
        arrived(rail, held).continue_()
        finished(rail)
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "true"

    def test_a_list_already_on_its_way(self, rail):
        release = answer_later(rail, "**/api/presets")
        begin(rail, "loadPresetList()")
        let_through = arrived(rail, release)
        star(rail, "Announcement").click()
        rail.evaluate("marking")
        let_through()
        finished(rail)
        assert star(rail, "Announcement").get_attribute(
            "aria-pressed") == "true"

    def test_a_check_for_presets_already_on_its_way(self, dialog):
        release = answer_later(dialog, "**/api/feed/check")
        begin(dialog, "checkFeed()")
        let_through = arrived(dialog, release)
        button = dialog.get_by_role("button", name="Favorite Black Friday")
        button.click()
        dialog.evaluate("marking")
        let_through()
        finished(dialog)
        assert button.get_attribute("aria-pressed") == "true"
        assert dialog.text_content("#feed-status") == "6 available"


class TestDelete:
    def test_a_download_is_offered_again_and_not_ticked(self, dialog):
        row_in_feed = dialog.locator(".feed-row", has_text="Black Friday")
        row_in_feed.locator("input").check()
        dialog.click("#feed-install")
        dialog.wait_for_function("() => htmail.presets.some("
                                 "p => p.id === 'remote:black-friday')")
        dialog.wait_for_function(
            "() => !feedState.available.some(e => e.id === 'black-friday')")
        dialog.keyboard.press("Escape")
        dialog.evaluate("window.confirm = () => true")
        row(dialog, "Black Friday").locator(".preset-del").click()
        dialog.wait_for_function(
            "() => feedState.available.some(e => e.id === 'black-friday')")
        dialog.click("#feed-browse")
        assert "black-friday" in offered(dialog)
        assert ticked(dialog) == []

    def test_one_that_another_window_deleted_goes_too(self, rail):
        rail.evaluate("window.confirm = () => true")
        store.delete_preset("user:meeting-monday")
        row(rail, "Meeting: Monday").locator(".preset-del").click()
        rail.wait_for_function("() => !htmail.presets.some("
                               "p => p.id === 'user:meeting-monday')")
        rail.wait_for_function("() => document.getElementById('status')"
                               ".textContent.includes('not found')")
        assert rail.errors == []

    def test_it_is_a_button_that_names_the_preset(self, rail):
        button = row(rail, "Meeting: Monday").locator(".preset-del")
        assert button.evaluate("e => e.tagName") == "BUTTON"
        assert button.get_attribute("aria-label") == "Delete Meeting: Monday"

    def test_from_the_keyboard(self, rail):
        rail.evaluate("window.confirm = () => true")
        rail.locator(".occasion", has_text="Christmas").locator(
            "summary").click()
        row(rail, "Dinner").locator(".preset-del").focus()
        rail.keyboard.press("Enter")
        rail.wait_for_function("() => !htmail.presets.some("
                               "p => p.id === 'remote:christmas-dinner')")
        # The row that took its place, so the next Tab carries on from there.
        assert rail.evaluate("document.activeElement.textContent") == "Robin"

    def test_the_last_of_an_open_group(self, rail):
        """The next preset is in a closed group and cannot take the focus."""
        rail.evaluate("window.confirm = () => true")
        rail.locator(".occasion", has_text="Christmas").locator(
            "summary").click()
        row(rail, "Sale").locator(".preset-del").focus()
        rail.keyboard.press("Enter")
        rail.wait_for_function("() => !htmail.presets.some("
                               "p => p.id === 'remote:christmas-sale')")
        assert rail.evaluate("document.activeElement.textContent") == \
            "Meeting: Monday"

    def test_a_failure_is_said(self, rail):
        rail.evaluate("window.confirm = () => true")
        rail.route("**/api/presets/user:*", lambda route: route.fulfill(
            status=500, json={"error": "could not delete"}))
        row(rail, "Meeting: Monday").locator(".preset-del").click()
        rail.wait_for_function("() => document.getElementById('status')"
                               ".textContent === 'could not delete'")
        assert rail.errors == []


@pytest.fixture
def tagging(rail):
    """The tags of a built-in preset, open."""
    row(rail, "Announcement").locator(".preset-tags").click()
    rail.wait_for_selector("#tags-dialog[open]")
    return rail


def own(tab):
    return texts(tab, "#tags-own .tag-name")


def add(tab, typed):
    tab.fill("#tags-input", typed)
    tab.keyboard.press("Enter")


class TestOwnTags:
    def test_the_dialog_shows_the_tags_the_preset_comes_with(self, tagging):
        assert tagging.text_content("#tags-preset") == "Announcement"
        assert texts(tagging, "#tags-fixed .tag") == [
            "Announcement", "Business", "Plain", "Light", "Gray"]
        assert own(tagging) == []
        assert tagging.evaluate("document.activeElement.id") == "tags-input"

    def test_adding_and_removing(self, tagging):
        add(tagging, "  Müştərilər ")
        tagging.wait_for_selector("#tags-own .tag")
        add(tagging, "Q1, müştərilər, Team A")
        tagging.wait_for_function(
            "() => document.querySelectorAll('#tags-own .tag').length === 3")
        assert own(tagging) == ["Müştərilər", "Q1", "Team A"]
        assert tagging.input_value("#tags-input") == ""
        tagging.get_by_role("button", name="Remove the tag Q1").click()
        tagging.wait_for_function(
            "() => document.querySelectorAll('#tags-own .tag').length === 2")
        assert tagging.evaluate("document.activeElement.id") == "tags-input"
        assert marks.of(marks.read(), "builtin", "announcement")[
            "own_tags"] == ["Müştərilər", "Team A"]

    def test_they_can_be_searched_and_filtered_by(self, tagging):
        add(tagging, "Müştərilər")
        tagging.wait_for_selector("#tags-own .tag")
        tagging.keyboard.press("Escape")
        search(tagging, "musteri", RAIL)
        assert listed(tagging) == ["Announcement"]
        assert facet(tagging, "My tags", RAIL)[0] == {
            "Müştərilər": 1, "Weekly": 0}

    def test_a_tag_filtered_by_and_then_removed_can_be_let_go(self, tagging):
        add(tagging, "Q1")
        tagging.wait_for_selector("#tags-own .tag")
        tagging.keyboard.press("Escape")
        choose(tagging, "Q1", scope=RAIL)
        tagging.keyboard.press("Escape")
        row(tagging, "Announcement").locator(".preset-tags").click()
        tagging.get_by_role("button", name="Remove the tag Q1").click()
        tagging.wait_for_selector("#tags-own .tag", state="detached")
        tagging.keyboard.press("Escape")
        assert listed(tagging) == []
        tagging.get_by_role("button", name="Remove the filter Q1").click()
        assert "Announcement" in listed(tagging)

    def test_spellings_that_differ_in_capitals_are_one_choice(self, tagging):
        add(tagging, "WEEKLY")
        tagging.wait_for_selector("#tags-own .tag")
        tagging.keyboard.press("Escape")
        assert facet(tagging, "My tags", RAIL)[0] == {"WEEKLY": 2}
        choose(tagging, "WEEKLY", scope=RAIL)
        assert listed(tagging) == ["Announcement", "Meeting: Monday"]

    def test_tags_typed_faster_than_they_are_saved(self, tagging):
        """The first answer comes late, and must not clear what was typed
        since or bring back an older list."""
        held = []
        tagging.route("**/tags", lambda route: held.append(route)
                      if not held else route.continue_())
        add(tagging, "One")
        add(tagging, "Two")
        tagging.keyboard.type("Thr")
        arrived(tagging, held).continue_()
        tagging.wait_for_function(
            "() => document.querySelectorAll('#tags-own .tag').length === 2")
        assert own(tagging) == ["One", "Two"]
        assert tagging.input_value("#tags-input") == "Thr"

    def test_a_tag_that_is_refused_stays_to_be_corrected(self, tagging):
        add(tagging, "x" * 41)
        tagging.wait_for_function("() => document.getElementById("
                                  "'tags-status').textContent !== ''")
        assert tagging.text_content("#tags-status") == \
            "a tag can have at most 40 characters"
        assert tagging.input_value("#tags-input") == "x" * 41

    def test_done_keeps_a_tag_still_being_typed(self, tagging):
        tagging.fill("#tags-input", "Q1")
        tagging.click("#tags-done")
        tagging.wait_for_selector("#tags-dialog", state="hidden")
        assert marks.of(marks.read(), "builtin", "announcement")[
            "own_tags"] == ["Q1"]

    def test_closing_goes_back_to_the_row(self, tagging):
        add(tagging, "Q1")
        tagging.wait_for_selector("#tags-own .tag")
        tagging.keyboard.press("Escape")
        tagging.wait_for_function(
            "() => document.activeElement.getAttribute('aria-label')"
            " === 'Tags of Announcement'")

    def test_closing_goes_back_to_the_row_it_was_opened_from(self, rail):
        """A favorite has two rows, and the other is out of sight above."""
        rail.set_viewport_size({"width": 1280, "height": 560})
        star(rail, "Meeting: Monday").click()
        leave(rail)
        button = row(rail, "Meeting: Monday").locator(".preset-tags")
        button.scroll_into_view_if_needed()
        before = button.bounding_box()["y"]
        button.click()
        rail.keyboard.press("Escape")
        rail.wait_for_function("() => document.activeElement.matches("
                               "'.preset-tags')")
        assert rail.evaluate("document.activeElement.closest('.preset-row')"
                             ".dataset.section") == "all"
        assert abs(button.bounding_box()["y"] - before) <= 1

    def test_closing_when_the_row_has_gone_goes_to_the_search(self, tagging):
        add(tagging, "Q1")
        tagging.wait_for_selector("#tags-own .tag")
        tagging.keyboard.press("Escape")
        choose(tagging, "Q1", scope=RAIL)
        tagging.keyboard.press("Escape")
        row(tagging, "Announcement").locator(".preset-tags").click()
        tagging.get_by_role("button", name="Remove the tag Q1").click()
        tagging.wait_for_selector("#tags-own .tag", state="detached")
        tagging.keyboard.press("Escape")
        tagging.wait_for_function("() => document.activeElement.matches("
                                  "'.rail .filter-query')")

    def test_a_preset_of_the_persons_own_comes_with_none(self, rail):
        row(rail, "Meeting: Monday").locator(".preset-tags").click()
        assert rail.locator("#tags-fixed-part").is_hidden()
        assert own(rail) == ["Weekly"]

    def test_a_tag_is_only_ever_text(self, tagging):
        add(tagging, "<img src=x onerror='window.__ran=1'>")
        tagging.wait_for_selector("#tags-own .tag")
        assert own(tagging) == ["<img src=x onerror='window.__ran=1'>"]
        assert tagging.locator("#tags-dialog img").count() == 0
        assert tagging.evaluate("window.__ran") is None


class TestTagsSavedAfterTheDialogMovedOn:
    """The save can wait for another window. By the time it is answered the
    dialog may be closed, or open on another preset."""

    @pytest.fixture
    def held(self, tagging):
        """The save of Q1 on Announcement, on its way, with the dialog open
        on Newsletter by now."""
        held = []
        tagging.route("**/tags", held.append)
        tagging.fill("#tags-input", "Q1")
        tagging.click("#tags-done")
        arrived(tagging, held)
        tagging.keyboard.press("Escape")
        row(tagging, "Newsletter").locator(".preset-tags").click()
        assert tagging.text_content("#tags-preset") == "Newsletter"
        return held[0]

    def test_they_go_to_their_own_preset(self, tagging, held):
        held.continue_()
        tagging.wait_for_function(
            "() => htmail.presets.find(p => p.id === 'builtin:announcement')"
            ".own_tags.length === 1")
        assert own(tagging) == []
        assert tagging.text_content("#tags-preset") == "Newsletter"
        assert tagging.locator("#tags-dialog").is_visible()

    def test_a_refusal_is_said_and_offered_to_no_other_preset(self, tagging,
                                                              held):
        held.fulfill(status=400, json={"error": "the disk is full"})
        tagging.wait_for_function("() => document.getElementById('status')"
                                  ".textContent === 'the disk is full'")
        assert tagging.input_value("#tags-input") == ""
        assert tagging.text_content("#tags-status") == ""
        assert tagging.locator("#tags-dialog").is_visible()


def test_marks_that_cannot_be_read_are_mentioned(page):
    from htmail import config
    assert page.locator("#preset-notice").is_hidden()
    config.preset_marks_path().write_bytes(b"{{{")
    page.evaluate("loadPresetList()")
    page.wait_for_selector("#preset-notice:not([hidden])")
    assert page.inner_text("#preset-notice").startswith(
        "Some of your favorites and tags could not be read")
    assert "Announcement" in listed(page)
