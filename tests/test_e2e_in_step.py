"""Browser tests for the page and the server saying the same thing: after a
save that failed, two quick presses, or a change made in another window."""
# ruff: noqa: F811
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from htmail import app as app_module
from htmail import feed, marks, store
from tests.feed_packs import build, write_preset
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.test_e2e import browser, page, server  # noqa: F401  fixtures
from tests.test_e2e_filter import (  # noqa: F401  fixtures
    PACK,
    facet,
    offered,
    open_feed,
    pack,
    rail,
    search,
)
from tests.test_e2e_groups import DOCUMENT, ticked
from tests.test_e2e_marks import (
    add,
    answer_later,
    arrived,
    begin,
    finished,
    row,
    star,
)

pytestmark = pytest.mark.e2e

FULL = "the disk is full"


def refuse(tab, url, *plan):
    """The next requests to `url` are refused where `plan` has True."""
    left = list(plan)

    def handle(route):
        if left and left.pop(0):
            return route.fulfill(status=500, json={"error": FULL})
        return route.continue_()
    tab.route(url, handle)


class Later:
    """What came into `held` after the first `number`, for arrived()."""

    def __init__(self, held, number):
        self.held, self.number = held, number

    def __len__(self):
        return max(0, len(self.held) - self.number)

    def __getitem__(self, at):
        return self.held[self.number + at]


def press(locator, times):
    """All at once, so that no answer comes in between, and with the pointer
    there, as it is for a person: the list is not drawn again under it."""
    locator.hover()
    locator.evaluate("(e, n) => { while (n--) e.click(); }", times)


class TestAStarPressedQuickly:
    @pytest.mark.parametrize("refused, ends, said", [
        ([True], False, True),
        ([True, True], False, True),
        ([False, True], True, True),
        ([True, False, False], True, False),
        ([True, False, True], False, True),
        ([False, True, True], True, True),
        ([True, True, False], True, False)])
    def test_it_ends_as_the_server_has_it(self, page, refused, ends, said):
        refuse(page, "**/favorite", *refused)
        button = star(page, "Announcement")
        press(button, len(refused))
        page.evaluate("marking")
        page.wait_for_timeout(50)
        kept = next(p for p in store.list_presets()
                    if p["id"] == "builtin:announcement")["favorite"]
        assert kept is ends
        assert button.get_attribute("aria-pressed") == str(ends).lower()
        assert page.evaluate("htmail.presets.find(p => p.id === "
                             "'builtin:announcement').favorite") is ends
        # One that a later press made good is nobody's business.
        assert (page.text_content("#status") == FULL) is said

    def test_what_was_pressed_last_shows_meanwhile(self, page):
        """On, off, on. The first is refused while the others are still to
        be answered, and that is no reason to show the star as off."""
        held = []
        page.route("**/favorite", held.append)
        button = star(page, "Announcement")
        press(button, 3)
        arrived(page, held).fulfill(status=500, json={"error": FULL})
        second = arrived(page, Later(held, 1))
        assert button.get_attribute("aria-pressed") == "true"
        second.continue_()
        arrived(page, Later(held, 2)).continue_()
        page.evaluate("marking")
        assert button.get_attribute("aria-pressed") == "true"
        assert page.text_content("#status") != FULL


class TestTheAutomaticCheck:
    @pytest.fixture
    def switch(self, page, pack, monkeypatch):
        return open_feed(page, pack, monkeypatch).locator("#feed-auto")

    def settle(self, page):
        page.evaluate("marking")
        page.wait_for_timeout(100)

    def test_it_is_saved(self, page, switch):
        switch.uncheck()
        self.settle(page)
        assert feed.read_cache()["auto_check"] is False
        assert switch.is_checked() is False

    @pytest.mark.parametrize("refused, ends", [
        ([True], True), ([True, True], True), ([False, True], False),
        ([True, False, False], False)])
    def test_it_shows_what_was_kept(self, page, switch, refused, ends):
        refuse(page, "**/api/feed/settings", *refused)
        press(switch, len(refused))
        self.settle(page)
        assert feed.read_cache()["auto_check"] is ends
        assert switch.is_checked() is ends
        assert page.evaluate("feedState.autoCheck") is ends
        assert (page.text_content("#feed-status") == FULL) is refused[-1]
        assert page.errors == []

    def test_a_status_that_arrives_meanwhile_does_not_turn_it_back(
            self, page, switch):
        held = []
        page.route("**/api/feed/settings", held.append)
        switch.uncheck()
        begin(page, "loadFeedStatus()")
        save = arrived(page, held)
        assert switch.is_checked() is False
        save.continue_()
        finished(page)
        assert switch.is_checked() is False
        assert page.evaluate("feedState.autoCheck") is False

    def test_nor_does_a_check_that_was_already_on_its_way(self, page, switch):
        release = answer_later(page, "**/api/feed/check")
        begin(page, "checkFeed()")
        let_through = arrived(page, release)
        switch.uncheck()
        page.evaluate("marking")
        let_through()
        finished(page)
        assert switch.is_checked() is False

    def test_one_switched_off_in_another_window_is_not_made(
            self, page, switch):
        feed.write_cache(ever_installed=True, last_checked=0)
        page.evaluate("loadFeedStatus()")
        assert page.evaluate("feedState.shouldCheck") is True
        feed.write_cache(auto_check=False)
        asked = len(app_module.FEED_OPENER.requested)
        page.evaluate("maybeAutoCheck()")
        assert len(app_module.FEED_OPENER.requested) == asked
        assert switch.is_checked() is False


class TestTags:
    def test_a_check_brings_new_ones_to_the_list_at_once(
            self, rail, pack, monkeypatch):
        marks.record_tags({"christmas-robin": ["offer"]})
        rail.evaluate("loadPresetList()")
        monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
        monkeypatch.setattr(app_module, "FEED_OPENER", directory_opener(pack))
        rail.evaluate("checkFeed()")
        assert rail.evaluate(
            "htmail.presets.find(p => p.id === 'remote:christmas-robin').tags"
        ) == next(tags for slug, _, tags in PACK
                 if slug == "christmas-robin")

    def test_the_persons_own_reach_get_more(self, page, pack, monkeypatch):
        older("black-friday", "Black Friday")
        page.evaluate("loadPresetList()")
        open_feed(page, pack, monkeypatch)
        page.keyboard.press("Escape")
        row(page, "Black Friday").locator(".preset-tags").click()
        add(page, "Clients")
        page.evaluate("marking")
        page.click("#tags-done")
        page.click("#feed-browse")
        assert facet(page, "My tags")[0] == {"Clients": 1}


def older(slug, name):
    """Downloaded at a revision before the one the feed has."""
    store.install_remote({"id": slug, "name": name, "revision": 0}, DOCUMENT)


class TestATick:
    def test_it_goes_with_the_download_it_was_for(
            self, page, pack, monkeypatch):
        older("black-friday", "Black Friday")
        page.evaluate("loadPresetList()")
        open_feed(page, pack, monkeypatch)
        box = page.locator(".feed-row", has_text="Black Friday").locator(
            "input")
        assert box.is_checked()
        box.uncheck()
        box.check()
        page.keyboard.press("Escape")
        page.evaluate("window.confirm = () => true")
        row(page, "Black Friday").locator(".preset-del").click()
        page.wait_for_function("() => feedState.available.some("
                               "e => e.id === 'black-friday' "
                               "&& e.kind === 'new')")
        page.click("#feed-browse")
        assert ticked(page) == []

    def test_it_goes_when_another_window_installs_the_preset(
            self, page, pack, monkeypatch):
        open_feed(page, pack, monkeypatch)
        page.locator(".feed-row", has_text="Black Friday").locator(
            "input").check()
        store.install_remote({"id": "black-friday", "name": "Black Friday",
                              "revision": 1}, DOCUMENT)
        page.evaluate("loadFeedStatus()")
        assert "black-friday" not in offered(page)
        store.delete_preset("remote:black-friday")
        page.evaluate("loadFeedStatus()")
        assert "black-friday" in offered(page)
        assert ticked(page) == []

    def test_it_stays_through_a_check(self, page, pack, monkeypatch):
        open_feed(page, pack, monkeypatch)
        page.locator(".feed-row", has_text="Black Friday").locator(
            "input").check()
        page.evaluate("checkFeed()")
        assert ticked(page) == ["black-friday"]


def test_a_new_preset_hidden_by_the_filter_is_still_news(
        page, tmp_path, monkeypatch):
    directory = tmp_path / "pack"
    directory.mkdir()
    write_preset(directory, "first", "First")
    build(directory)
    open_feed(page, directory, monkeypatch)
    search(page, "first")
    write_preset(directory, "second", "Second")
    build(directory)
    page.evaluate("checkFeed()")
    assert offered(page) == ["first"]
    page.evaluate("document.getElementById('feed-dialog').close()")
    assert page.inner_text("#feed-banner-text") == "1 new available"

    page.click("#feed-browse")
    assert page.evaluate("[...feedState.seen]") == ["first"]
    search(page, "")
    assert sorted(offered(page)) == ["first", "second"]
    page.evaluate("document.getElementById('feed-dialog').close()")
    assert page.is_hidden("#feed-banner")
