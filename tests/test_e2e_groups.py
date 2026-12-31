"""Browser tests for presets grouped by occasion, in Get more and the rail.

The feed here is the size of the real one: 12 occasions of 13 presets, and
Black Friday, which belongs to none. Shares the browser, server and page
fixtures with test_e2e, and like it is skipped without Playwright.
"""
# The fixtures imported from test_e2e are what the tests' `page` arguments
# resolve to, so pyflakes sees each argument as redefining the import.
# ruff: noqa: F811
import json

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail import app as app_module
from htmail import store
from tests import test_e2e
from tests.feed_packs import OCCASIONS, write_big_pack
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures

pytestmark = pytest.mark.e2e

DOCUMENT = {"version": 1, "subject": "Downloaded", "preset": "", "theme": {},
            "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}


@pytest.fixture(scope="module")
def big_pack(tmp_path_factory):
    directory = tmp_path_factory.mktemp("pack")
    write_big_pack(directory)
    return directory


@pytest.fixture
def dialog(page, big_pack, monkeypatch):
    """Get more, open on the big feed."""
    monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
    monkeypatch.setattr(app_module, "FEED_OPENER", directory_opener(big_pack))
    page.click("#feed-browse")
    page.wait_for_selector(".feed-group")
    return page


def texts(scope, selector):
    return [" ".join(e.text_content().split())
            for e in scope.query_selector_all(selector)]


def feed_group(tab, occasion):
    return tab.locator(".feed-group", has=tab.locator(
        ".occasion-name", has_text=occasion)).first


def group_tick(tab, occasion):
    """(ticked, partly ticked, what the heading counts)."""
    group = feed_group(tab, occasion)
    box = group.locator(".feed-group-all")
    return (box.is_checked(), box.evaluate("e => e.indeterminate"),
            group.locator(".occasion-count").text_content())


def button(tab):
    return tab.text_content("#feed-install")


def ticked(tab):
    return tab.evaluate("[...document.querySelectorAll("
                        "'.feed-row input:checked')].map(b => b.value)")


class TestGetMore:
    def test_twelve_closed_groups_in_alphabetical_order(self, dialog):
        assert texts(dialog, ".feed-group .occasion-name") == [
            "Anniversary", "Birthday", "Christmas", "Easter",
            "Fourth of July", "Halloween", "Lunar New Year", "New Year",
            "Nowruz", "School", "Valentine's Day", "Wedding"]
        assert texts(dialog, ".occasion-count") == ["13 presets"] * 12
        assert dialog.locator("#feed-list details[open]").count() == 0
        assert dialog.locator(".feed-row").count() == 157
        assert dialog.errors == []

    def test_an_ungrouped_preset_is_listed_among_the_groups(self, dialog):
        top = dialog.evaluate(
            "[...document.getElementById('feed-list').children]"
            ".slice(0, 4).map(e => (e.querySelector('.occasion-name') "
            "|| e.querySelector('.feed-row-name')).textContent)")
        assert top == ["Anniversary", "Birthday", "Black Friday", "Christmas"]

    def test_nothing_new_starts_ticked(self, dialog):
        assert ticked(dialog) == []
        assert button(dialog) == "Install selected"
        assert group_tick(dialog, "Christmas") == (False, False, "13 presets")

    def test_rows_in_a_group_drop_the_occasion_from_the_name(self, dialog):
        feed_group(dialog, "Christmas").locator("summary").click()
        names = feed_group(dialog, "Christmas").locator(
            ".feed-row-name").all_text_contents()
        assert (names[0], names[-1], len(names)) == (
            "Design 01", "Design 13", 13)

    def test_ticking_a_group_takes_all_of_it_and_leaves_it_closed(self,
                                                                  dialog):
        feed_group(dialog, "Christmas").locator(".feed-group-all").click()
        assert group_tick(dialog, "Christmas") == (
            True, False, "13 of 13 selected")
        assert button(dialog) == "Install selected (13)"
        assert dialog.locator("#feed-list details[open]").count() == 0
        feed_group(dialog, "Christmas").locator(".feed-group-all").click()
        assert group_tick(dialog, "Christmas") == (False, False, "13 presets")
        assert button(dialog) == "Install selected"

    def test_a_partly_ticked_group_shows_it_and_one_press_fills_it(self,
                                                                   dialog):
        group = feed_group(dialog, "Easter")
        group.locator("summary").click()
        group.locator(".feed-row input").nth(1).check()
        assert group_tick(dialog, "Easter") == (
            False, True, "1 of 13 selected")
        group.locator(".feed-group-all").click()
        assert group_tick(dialog, "Easter") == (
            True, False, "13 of 13 selected")
        group.locator(".feed-row input").nth(0).uncheck()
        assert group_tick(dialog, "Easter") == (
            False, True, "12 of 13 selected")

    def test_checking_again_keeps_the_ticks_and_the_open_group(self, dialog):
        feed_group(dialog, "Nowruz").locator("summary").click()
        feed_group(dialog, "Nowruz").locator(".feed-row input").nth(2).check()
        dialog.evaluate("document.querySelector('.feed-row').dataset.old = 1")
        dialog.click("#feed-check")
        dialog.wait_for_function(
            "() => !document.querySelector('.feed-row').dataset.old")
        assert ticked(dialog) == ["nowruz-03"]
        assert dialog.locator("#feed-list details[open] .occasion-name"
                              ).all_text_contents() == ["Nowruz"]

    def test_installing_a_group_moves_it_to_the_rail(self, dialog):
        feed_group(dialog, "Christmas").locator(".feed-group-all").click()
        dialog.click("#feed-install")
        dialog.wait_for_function(
            "() => document.getElementById('feed-status').textContent"
            " === 'Installed 13'")
        # Said first, and then the list is loaded again.
        dialog.wait_for_selector("#preset-list .occasion", state="attached")
        assert texts(dialog, "#preset-list .occasion-name") == ["Christmas"]
        assert texts(dialog, "#preset-list .occasion-count") == ["13"]
        dialog.wait_for_function(
            "() => document.querySelectorAll('.feed-group').length === 11")
        assert ticked(dialog) == []
        assert button(dialog) == "Install selected"
        assert sorted(p["slug"] for p in store.list_presets()
                      if p["source"] == "remote") == [
            f"christmas-{n:02}" for n in range(1, 14)]

    def test_a_filter_starts_the_list_from_the_top(self, dialog):
        feed_group(dialog, "Christmas").locator("summary").click()
        view = "document.getElementById('feed-list')"
        dialog.evaluate(f"{view}.scrollTop = 200")
        assert dialog.evaluate(f"{view}.scrollTop") == 200
        dialog.fill("#feed-dialog .filter-query", "design")
        assert dialog.evaluate(f"{view}.scrollTop") == 0
        assert dialog.evaluate(
            f"{view}.scrollHeight - {view}.clientHeight") > 200

    def test_a_second_press_while_installing_does_nothing(self, dialog):
        held = []
        dialog.route("**/api/feed/install", held.append)
        feed_group(dialog, "Christmas").locator(".feed-group-all").click()
        dialog.click("#feed-install")
        dialog.click("#feed-install")
        dialog.wait_for_timeout(200)
        assert len(held) == 1
        held[0].continue_()
        dialog.wait_for_function(
            "() => document.getElementById('feed-status').textContent"
            " === 'Installed 13'")
        dialog.wait_for_function(
            "() => document.querySelectorAll('.feed-group').length === 11")
        feed_group(dialog, "Easter").locator(".feed-group-all").click()
        dialog.click("#feed-install")
        dialog.wait_for_timeout(200)
        assert len(held) == 2

    def test_installing_nothing_says_so(self, dialog):
        dialog.locator(".feed-row", has_text="Black Friday").locator(
            "input").uncheck()
        dialog.click("#feed-install")
        assert dialog.inner_text("#feed-status").startswith("Nothing selected")

    def test_a_group_works_from_the_keyboard(self, dialog):
        feed_group(dialog, "Anniversary").locator(".feed-group-all").focus()
        dialog.keyboard.press("Space")
        assert group_tick(dialog, "Anniversary")[0] is True
        assert dialog.locator("#feed-list details[open]").count() == 0
        dialog.keyboard.press("Tab")
        dialog.keyboard.press("Enter")
        assert dialog.locator("#feed-list details[open]").count() == 1
        dialog.keyboard.press("Tab")
        dialog.keyboard.press("Space")
        assert group_tick(dialog, "Anniversary") == (
            False, True, "12 of 13 selected")

    def test_the_group_tick_box_says_what_it_selects(self, dialog):
        box = feed_group(dialog, "Halloween").locator(".feed-group-all")
        assert box.get_attribute("aria-label") == "Select all Halloween presets"


def available(slug, name, kind="new"):
    return {"id": slug, "name": name, "kind": kind, "description": "",
            "revision": 2, "installed_revision": None if kind == "new" else 1}


class TestWhatStartsTicked:
    def _open(self, page, *entries):
        test_e2e.TestPresetFeed._stub(page, presets=list(entries))
        page.evaluate("loadFeedStatus()")
        page.wait_for_selector("#feed-banner:not([hidden])")
        page.click("#feed-browse")
        page.wait_for_selector(".feed-row", state="attached")

    def test_an_update_does_and_a_new_one_does_not(self, page):
        self._open(page, available("a", "Easter: A", "update"),
                   available("b", "Easter: B"),
                   available("c", "Plain", "update"),
                   available("d", "Portfolio"))
        assert ticked(page) == ["a", "c"]
        assert group_tick(page, "Easter") == (False, True, "1 of 2 selected")
        assert texts(page, ".feed-group summary .feed-tag") == ["1 update"]
        page.click("#feed-install")
        page.wait_for_function("() => window.__installed.length > 0")
        assert page.evaluate("window.__installed") == ["a", "c"]

    def test_a_name_from_the_feed_is_only_ever_text(self, page):
        self._open(page, available(
            "a", '<img src=x onerror="window.__ran=1">: <b>Bold</b>'))
        assert texts(page, ".feed-group .occasion-name") == [
            '<img src=x onerror="window.__ran=1">']
        assert texts(page, ".feed-row-name") == ["<b>Bold</b>"]
        assert page.locator("#feed-list img, #feed-list b").count() == 0
        assert page.evaluate("window.__ran") is None

    def test_groups_named_like_object_properties_are_ordinary(self, page):
        self._open(page, available("constructor", "constructor: A"),
                   available("proto", "__proto__: B"))
        assert sorted(texts(page, ".feed-group .occasion-name")) == [
            "__proto__", "constructor"]
        assert ticked(page) == []


class TestTheOrder:
    """By name. The feed is in the order of its ids, which nobody sees:
    "baby-stork" would put New baby before Birthday."""

    ENTRIES = (("baby-stork", "New baby: Stork"),
               ("birthday-cake", "Birthday: Drip cake"),
               ("birthday-zoo", "Birthday: Animals"),
               ("cards", "Portfolio"),
               ("july-fair", "Fourth of July: Fair"),
               ("spring", "Easter: Émile"), ("spring-b", "Easter: Zinnia"))

    def test_groups_and_what_is_in_them(self, page):
        found = page.evaluate(
            "(entries) => byOccasion(entries.map(([id, name]) => ({ id, name "
            "}))).map((g) => [g.occasion, g.entries.map((e) => e.id)])",
            list(self.ENTRIES))
        assert found == [
            ["Birthday", ["birthday-zoo", "birthday-cake"]],
            ["Easter", ["spring", "spring-b"]],
            ["Fourth of July", ["july-fair"]],
            ["New baby", ["baby-stork"]],
            [None, ["cards"]]]

    def test_the_entries_given_are_left_as_they_were(self, page):
        assert page.evaluate(
            "() => { const given = [{ name: 'B' }, { name: 'A' }];"
            " byOccasion(given); return given.map((e) => e.name); }") == [
            "B", "A"]


@pytest.mark.parametrize("name, occasion, label", [
    ("Christmas: Garland", "Christmas", "Garland"),
    ("Birthday: Kids: Dinosaurs", "Birthday", "Kids: Dinosaurs"),
    ("New Year :  Clock", "New Year", "Clock"),
    ("Black Friday", None, "Black Friday"),
    ("Meet at 10:30", None, "Meet at 10:30"),
    (": Garland", None, ": Garland"),
])
def test_the_occasion_is_the_part_before_the_first_colon_and_space(
        page, name, occasion, label):
    assert page.evaluate(f"splitOccasion({json.dumps(name)})") == {
        "occasion": occasion, "label": label}


@pytest.fixture
def rail(page):
    """Three Christmas presets, two Easter ones and Black Friday, all
    downloaded, and one of the person's own with a colon in its name."""
    for slug, name in [("black-friday", "Black Friday"),
                       ("christmas-a", "Christmas: Garland"),
                       ("christmas-b", "Christmas: Wreath"),
                       ("christmas-c", "Christmas: Robin"),
                       ("easter-a", "Easter: Nest"),
                       ("easter-b", "Easter: Lamb")]:
        store.install_remote({"id": slug, "name": name, "revision": 1},
                             DOCUMENT)
    store.save_preset("Re: lunch", DOCUMENT)
    page.evaluate("loadPresetList()")
    page.wait_for_selector("#preset-list .occasion")
    page.evaluate("window.confirm = (m) => { window.__asked = m; return true; }")
    return page


def rail_group(tab, occasion):
    return tab.locator("#preset-list .occasion", has=tab.locator(
        ".occasion-name", has_text=occasion))


def open_groups(tab):
    return tab.locator(
        "#preset-list .occasion[open] .occasion-name").all_text_contents()


def rerender(tab):
    tab.evaluate("document.querySelector('#preset-list > *').dataset.old = 1;"
                 "loadPresetList()")
    tab.wait_for_function(
        "() => !document.querySelector('#preset-list > *').dataset.old")


class TestRail:
    def test_downloaded_presets_are_in_closed_groups(self, rail):
        assert texts(rail, "#preset-list .occasion-name") == [
            "Christmas", "Easter"]
        assert texts(rail, "#preset-list .occasion-count") == ["3", "2"]
        assert open_groups(rail) == []
        assert not rail_group(rail, "Christmas").locator(
            ".preset").first.is_visible()

    def test_only_downloaded_presets_are_grouped(self, rail):
        loose = rail.evaluate(
            "[...document.querySelectorAll("
            "'#preset-list > .preset-row > .preset')].map(e => e.textContent)")
        assert loose[-2:] == ["Black Friday", "Re: lunch"]
        assert "Announcement" in loose

    def test_a_built_in_holiday_preset_keeps_its_full_name(self, page):
        entry = test_e2e.TestInstalledPresetsAreVisible()._entry
        test_e2e.TestInstalledPresetsAreVisible._stub_presets(page, [
            entry("builtin", "announcement", "Announcement"),
            entry("builtin", "christmas-garland", "Christmas: Garland"),
            entry("remote", "christmas-wreath", "Christmas: Wreath")])
        page.evaluate("loadPresetList()")
        page.wait_for_selector("#preset-list .occasion")
        assert page.evaluate(
            "[...document.querySelectorAll('#preset-list .preset')]"
            ".map(e => e.textContent)") == [
            "Announcement", "Christmas: Garland", "Wreath"]
        assert texts(page, "#preset-list .occasion-count") == ["1"]

    def test_the_group_of_the_preset_in_use_is_open(self, rail):
        rail.evaluate("loadPreset('remote:easter-b')")
        rail.wait_for_function("() => htmail.doc.preset === 'remote:easter-b'")
        rail.wait_for_selector("#preset-list .preset.is-on")
        assert open_groups(rail) == ["Easter"]
        assert rail.locator(".preset.is-on").evaluate(
            "e => e.textContent") == "Lamb"

    def test_a_group_the_person_opened_or_closed_stays_that_way(self, rail):
        rail_group(rail, "Christmas").locator("summary").click()
        rerender(rail)
        assert open_groups(rail) == ["Christmas"]
        rail_group(rail, "Easter").locator("summary").click()
        rail_group(rail, "Easter").locator(".preset", has_text="Nest").click()
        rail.wait_for_selector("#preset-list .preset.is-on")
        assert open_groups(rail) == ["Christmas", "Easter"]
        rail_group(rail, "Easter").locator("summary").click()
        rerender(rail)
        assert open_groups(rail) == ["Christmas"]

    def test_deleting_from_a_group(self, rail):
        rail_group(rail, "Easter").locator("summary").click()
        for left in (1, 0):
            rail_group(rail, "Easter").locator(".preset-del").first.click()
            rail.wait_for_function(
                "(n) => document.querySelectorAll("
                "'#preset-list .occasion[open] .preset').length === n",
                arg=left)
        assert rail.evaluate("window.__asked") == \
            'Delete the preset "Easter: Nest"?'
        assert texts(rail, "#preset-list .occasion-name") == ["Christmas"]
        assert [p["slug"] for p in store.list_presets()
                if p["source"] == "remote"] == [
            "black-friday", "christmas-a", "christmas-b", "christmas-c"]

    def test_the_rail_works_from_the_keyboard(self, rail):
        rail_group(rail, "Christmas").locator("summary").focus()
        rail.keyboard.press("Enter")
        assert open_groups(rail) == ["Christmas"]
        rail.keyboard.press("Tab")          # the star
        rail.keyboard.press("Tab")
        rail.keyboard.press("Enter")
        rail.wait_for_selector("#preset-list .preset.is-on")
        # Loading a preset redraws the list; the keyboard stays where it was.
        assert rail.evaluate(
            "document.activeElement.textContent") == "Garland"

    def test_elements_stay_in_reach_under_every_group(self, page):
        for occasion in OCCASIONS:
            store.install_remote(
                {"id": store.slugify(occasion), "name": f"{occasion}: One",
                 "revision": 1}, DOCUMENT)
        page.evaluate("loadPresetList()")
        page.wait_for_selector("#preset-list .occasion")
        assert page.locator("#preset-list .occasion").count() == 12
        assert page.locator(".rail-grow").bounding_box()["height"] >= 200
        for selector in ("#save-preset", "#feed-browse"):
            assert page.evaluate(
                "(s) => { const b = document.querySelector(s)"
                ".getBoundingClientRect(); return document.elementFromPoint("
                "b.x + b.width / 2, b.y + b.height / 2)"
                "?.closest('button')?.id }", selector) == selector[1:]
