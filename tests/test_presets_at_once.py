"""Two windows, or the app and the MCP server, changing presets at once.

Each test stops one change half-way and lets another go ahead. What the other
was told is saved has to be there at the end.
"""
import json
import threading

import pytest

from htmail import app as app_module
from htmail import config, feed, marks, store
from htmail.mail import data_lock
from tests.feed_packs import build, write_preset
from tests.feed_server import MANIFEST_URL, directory_opener

DOCUMENT = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}


def listed(preset_id):
    return next(p for p in store.list_presets() if p["id"] == preset_id)


def downloaded():
    return sorted(p.stem for p in config.remote_presets_dir().glob("*.json"))


@pytest.fixture
def meanwhile(monkeypatch):
    """meanwhile(module, name, other): the first time module.name is called,
    `other` runs in another thread and gets a moment to finish first. Call
    the function this returns to wait until it has."""
    started = []

    def finish():
        assert started, "module.name was never called"
        started[0].join(15)
        assert not started[0].is_alive()

    def arrange(module, name, other):
        real = getattr(module, name)

        def paused(*args, **kwargs):
            if not started:
                thread = threading.Thread(target=other)
                started.append(thread)
                thread.start()
                thread.join(0.3)
            return real(*args, **kwargs)
        monkeypatch.setattr(module, name, paused)
        return finish
    yield arrange
    if started:
        finish()


@pytest.fixture
def busy(monkeypatch):
    """busy(): from now on another thread has the data directory."""
    monkeypatch.setattr(data_lock, "LOCK_TIMEOUT", 0.05)
    release, threads = threading.Event(), []

    def start():
        taken = threading.Event()

        def hold():
            with data_lock.DATA_LOCK.held():
                taken.set()
                release.wait(15)
        threads.append(threading.Thread(target=hold))
        threads[-1].start()
        assert taken.wait(5)
    yield start
    release.set()
    for thread in threads:
        thread.join(15)


@pytest.fixture
def pack(tmp_path, monkeypatch):
    directory = tmp_path / "pack"
    directory.mkdir()
    write_preset(directory, "nest", "Easter: Nest")
    write_preset(directory, "lamb", "Easter: Lamb")
    (directory / "tags.toml").write_text('nest = ["blue"]\nlamb = ["kids"]\n')
    build(directory)
    monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
    monkeypatch.setattr(app_module, "FEED_OPENER", directory_opener(directory))
    return directory


@pytest.fixture
def ask(client, token):
    def send(path, body=None, status=200):
        answer = (client.get(path, headers=token) if body is None
                  else client.post(path, headers=token, json=body))
        assert answer.status_code == status, answer.get_json()
        return answer.get_json()
    return send


def new_revision(pack, slug="nest", tags='nest = ["red"]\nlamb = ["kids"]\n'):
    write_preset(pack, slug, "Easter: Nest", subject="Newer")
    (pack / "tags.toml").write_text(tags)
    build(pack, "--bump")


@pytest.fixture
def newer_elsewhere(pack, token):
    """Call it to re-tag nest, raise its revision, and check for it and
    install it in another window."""
    def update():
        new_revision(pack)
        other = app_module.create_app().test_client()
        for path, body in (("check", {}), ("install", {"ids": ["nest"]})):
            answer = other.post(f"/api/feed/{path}", headers=token, json=body)
            assert answer.status_code == 200, answer.get_json()
    return update


class TestAPresetOfOnesOwn:
    def save_and_mark(self):
        store.save_preset("Note", DOCUMENT)
        marks.set_favorite("user", "note", True)
        marks.change_own_tags("user", "note", add=["Team"])

    def assert_marked(self):
        entry = listed("user:note")
        assert (entry["favorite"], entry["own_tags"]) == (True, ["Team"])

    def test_a_save_does_not_erase_what_another_window_marked(
            self, meanwhile):
        finish = meanwhile(marks, "forget", self.save_and_mark)
        store.save_preset("Note", DOCUMENT, replace=False)
        finish()
        self.assert_marked()

    def test_a_delete_does_not_erase_what_another_window_marked(
            self, meanwhile):
        store.save_preset("Note", DOCUMENT)
        finish = meanwhile(marks, "forget", self.save_and_mark)
        store.delete_preset("user:note")
        finish()
        self.assert_marked()

    def test_a_star_is_not_left_on_a_preset_that_was_just_deleted(
            self, meanwhile, ask):
        store.save_preset("Note", DOCUMENT)
        finish = meanwhile(marks, "set_favorite",
                           lambda: store.delete_preset("user:note"))
        ask("/api/presets/user:note/favorite", {"favorite": True})
        finish()
        assert marks.read() == {}


class TestMarksThatCannotBeCleared:
    @pytest.fixture
    def full_disk(self, monkeypatch):
        """Marks cannot be written until the returned function is called."""
        real = marks.write_private

        def full(*_):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(marks, "write_private", full)
        return lambda: monkeypatch.setattr(marks, "write_private", real)

    def test_a_new_preset_never_gets_a_deleted_ones(self, request):
        store.save_preset("Note", DOCUMENT)
        marks.set_favorite("user", "note", True)
        space_again = request.getfixturevalue("full_disk")
        store.delete_preset("user:note")
        with pytest.raises(marks.MarksError, match="No space left"):
            store.save_preset("Note", DOCUMENT)
        assert not store.is_installed("user:note")

        space_again()
        store.save_preset("Note", DOCUMENT)
        assert listed("user:note")["favorite"] is False


@pytest.mark.usefixtures("pack")
class TestAnInstall:
    def test_all_or_nothing_when_the_directory_is_busy(
            self, ask, busy, monkeypatch):
        ask("/api/feed/check", {})
        fetch = feed.fetch_preset

        def then_busy(entry, **kwargs):
            raw = fetch(entry, **kwargs)
            if entry["id"] == "lamb":
                busy()
            return raw
        monkeypatch.setattr(feed, "fetch_preset", then_busy)
        answer = ask("/api/feed/install", {"ids": ["nest", "lamb"]}, 503)
        assert "is busy in another htmail window" in answer["error"]
        assert downloaded() == []
        assert feed.read_cache()["ever_installed"] is False

    def test_all_or_nothing_when_the_disk_is_full(self, ask, monkeypatch):
        ask("/api/feed/check", {})

        def full(*_):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(feed, "write_private", full)
        answer = ask("/api/feed/install", {"ids": ["nest", "lamb"]}, 500)
        assert "No space left" in answer["error"]
        assert downloaded() == []

    def test_a_slow_one_does_not_undo_a_newer_one(self, ask, monkeypatch):
        ask("/api/feed/check", {})
        fetch = feed.fetch_preset

        def overtaken(entry, **kwargs):
            raw = fetch(entry, **kwargs)
            store.install_remote({**entry, "revision": 4}, DOCUMENT)
            return raw
        monkeypatch.setattr(feed, "fetch_preset", overtaken)
        answer = ask("/api/feed/install", {"ids": ["nest"]}, 400)
        assert "refusing to downgrade" in answer["error"]
        assert listed("remote:nest")["revision"] == 4


    def test_another_window_cannot_slip_in_before_the_write(
            self, ask, newer_elsewhere, meanwhile):
        """It installs a newer revision once this one has been found to be
        no downgrade, and before it is written."""
        ask("/api/feed/check", {})
        finish = meanwhile(store, "snapshot_remote", newer_elsewhere)
        ask("/api/feed/install", {"ids": ["nest"]})
        finish()
        entry = listed("remote:nest")
        assert (entry["revision"], entry["tags"]) == (2, ["red"])

    def test_newer_tags_that_a_check_brought_meanwhile_are_kept(
            self, ask, pack, token, monkeypatch):
        ask("/api/feed/check", {})
        fetch = feed.fetch_preset

        def overtaken(entry, **kwargs):
            (pack / "tags.toml").write_text('nest = ["red"]\nlamb = ["kids"]\n')
            build(pack)
            other = app_module.create_app().test_client()
            assert other.post("/api/feed/check", headers=token,
                              json={}).status_code == 200
            return fetch(entry, **kwargs)
        monkeypatch.setattr(feed, "fetch_preset", overtaken)
        ask("/api/feed/install", {"ids": ["nest"]})
        entry = listed("remote:nest")
        assert (entry["revision"], entry["tags"]) == (1, ["red"])


class TestACheck:
    def test_a_slow_one_does_not_bring_back_older_tags(
            self, ask, newer_elsewhere, meanwhile):
        ask("/api/feed/check", {})
        ask("/api/feed/install", {"ids": ["nest"]})
        finish = meanwhile(marks, "record_tags", newer_elsewhere)
        ask("/api/feed/check", {})
        finish()
        entry = listed("remote:nest")
        assert (entry["revision"], entry["tags"]) == (2, ["red"])

    def test_a_slow_one_does_not_bring_back_an_older_list(
            self, ask, newer_elsewhere, monkeypatch):
        ask("/api/feed/install", {"ids": ["nest"]})
        fetch = feed.fetch_manifest

        def overtaken(**kwargs):
            older = fetch(**kwargs)
            monkeypatch.setattr(feed, "fetch_manifest", fetch)
            newer_elsewhere()
            return older
        monkeypatch.setattr(feed, "fetch_manifest", overtaken)
        ask("/api/feed/check", {})
        kept = {e["id"]: e for e in feed.read_cache()["manifest"]["presets"]}
        assert (kept["nest"]["revision"], kept["nest"]["tags"]) == (2, ["red"])
        assert listed("remote:nest")["tags"] == ["red"]

    def test_the_first_of_two_to_start_loses_only_to_a_later_answer(self):
        """The later one failed, so the slow one's answer is the newest."""
        first, second = feed.begin_check(), feed.begin_check()
        assert second > first
        kept = feed.finish_check(first, {"schema": 1, "updated": "now",
                                         "presets": []})
        assert feed.read_cache()["manifest"] == kept
        assert feed.begin_check() > second

    def test_automatic_has_to_be_a_boolean(self, ask, pack):
        ask("/api/feed/check", {"automatic": "no"}, 400)
        assert app_module.FEED_OPENER.requested == []

    def test_an_automatic_one_asks_the_switch_again(self, ask, pack):
        """The page was told it may check, and then another window switched
        automatic checks off."""
        feed.write_cache(ever_installed=True)
        assert ask("/api/feed")["should_check"] is True
        feed.write_cache(auto_check=False)
        answer = ask("/api/feed/check", {"automatic": True})
        assert app_module.FEED_OPENER.requested == []
        assert (answer["auto_check"], answer["should_check"],
                answer["last_checked"]) == (False, False, 0)

    def test_two_windows_make_one_automatic_check(self, ask, pack):
        feed.write_cache(ever_installed=True)
        first = ask("/api/feed/check", {"automatic": True})
        second = ask("/api/feed/check", {"automatic": True})
        assert app_module.FEED_OPENER.requested == [MANIFEST_URL]
        assert first["available"] == second["available"]
        assert len(second["available"]) == 2

    def test_two_at_the_same_moment_make_one_too(
            self, ask, pack, token, meanwhile):
        feed.write_cache(ever_installed=True)

        def other_window():
            other = app_module.create_app().test_client()
            other.post("/api/feed/check", headers=token,
                       json={"automatic": True})
        finish = meanwhile(feed, "should_auto_check", other_window)
        ask("/api/feed/check", {"automatic": True})
        finish()
        assert app_module.FEED_OPENER.requested == [MANIFEST_URL]

    def test_one_that_was_asked_for_is_always_made(self, ask, pack):
        feed.write_cache(auto_check=False)
        ask("/api/feed/check", {})
        ask("/api/feed/check", {"automatic": False})
        assert len(app_module.FEED_OPENER.requested) == 2


class TestTheSwitchBesideAnOlderHtmail:
    """htmail 0.1.0 takes no lock. It can read feed.json, wait, and write
    back what it read over what this version has saved since."""

    def older_writes(self, **changes):
        config.feed_cache_path().write_text(json.dumps({
            "last_checked": 0, "manifest": None, "ever_installed": True,
            "auto_check": True, **changes}), "utf-8")

    def test_it_cannot_switch_checks_back_on(self, ask):
        ask("/api/feed/settings", {"auto_check": False})
        self.older_writes()
        status = ask("/api/feed")
        assert (status["auto_check"], status["should_check"]) == (False, False)

    def test_the_next_change_tells_it_again(self, ask):
        ask("/api/feed/settings", {"auto_check": False})
        self.older_writes()
        feed.write_cache(last_checked=5)
        cache = json.loads(config.feed_cache_path().read_text("utf-8"))
        assert cache["auto_check"] is False

    def test_switched_off_there_is_off_here(self, ask):
        ask("/api/feed/settings", {"auto_check": True})
        self.older_writes(auto_check=False)
        assert ask("/api/feed")["auto_check"] is False
        ask("/api/feed/settings", {"auto_check": True})
        assert ask("/api/feed")["auto_check"] is True

    @pytest.mark.parametrize("contents", [
        b"", b"{", b"[]", b"\xff", b'{"auto_check": "yes"}',
        b"[" * 100_000])
    def test_a_damaged_record_keeps_checks_off(self, contents):
        config.feed_settings_path().write_bytes(contents)
        assert feed.read_cache()["auto_check"] is False

    def test_a_save_that_fails_half_way_leaves_it_off(self, monkeypatch):
        feed.write_cache(auto_check=False)
        real = feed.write_private

        def full(path, payload):
            if path == config.feed_cache_path():
                raise OSError(28, "No space left on device")
            real(path, payload)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(feed, "write_private", full)
            with pytest.raises(OSError, match="No space left"):
                feed.write_cache(auto_check=True)
        assert feed.read_cache()["auto_check"] is False


class TestWhatABusyDirectoryAnswers:
    """503, which says to try again, and not that the request was wrong."""

    @pytest.mark.parametrize("path, body", [
        ("/api/presets/builtin:receipt/favorite", {"favorite": True}),
        ("/api/presets/builtin:receipt/tags", {"add": ["Q1"]}),
        ("/api/presets", {"name": "Note", "document": DOCUMENT}),
        ("/api/feed/settings", {"auto_check": False}),
        ("/api/feed/check", {})])
    def test_every_change(self, ask, busy, pack, path, body):
        busy()
        assert ask(path, body, 503)["error"] == (
            "the htmail data directory is busy in another htmail window or "
            "process; try again in a moment")

    def test_a_delete_leaves_the_preset(self, client, token, busy):
        store.save_preset("Note", DOCUMENT)
        busy()
        answer = client.delete("/api/presets/user:note", headers=token)
        assert answer.status_code == 503
        assert store.is_installed("user:note")

    def test_a_full_disk_is_the_servers_error(self, ask, monkeypatch):
        def full(*_):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(marks, "write_private", full)
        answer = ask("/api/presets/builtin:receipt/favorite",
                     {"favorite": True}, 500)
        assert answer["error"].startswith(
            "could not save your favorites and tags: ")


class TestTagsTheFeedTookAway:
    def untag(self, pack, *args):
        (pack / "tags.toml").unlink()
        build(pack, *args)

    def test_a_check_takes_them_off(self, ask, pack):
        ask("/api/feed/install", {"ids": ["nest"]})
        assert listed("remote:nest")["tags"] == ["blue"]
        self.untag(pack)
        ask("/api/feed/check", {})
        assert listed("remote:nest")["tags"] == []

    def test_an_update_takes_them_off(self, ask, pack):
        ask("/api/feed/install", {"ids": ["nest"]})
        write_preset(pack, "nest", "Easter: Nest", subject="Newer")
        self.untag(pack, "--bump")
        ask("/api/feed/check", {})
        assert listed("remote:nest")["tags"] == ["blue"]
        ask("/api/feed/install", {"ids": ["nest"]})
        assert listed("remote:nest")["tags"] == []

    def test_a_list_kept_by_an_older_htmail_says_nothing_of_tags(
            self, ask, pack):
        """0.1.0 drops the tags when it stores what it downloaded."""
        ask("/api/feed/install", {"ids": ["nest"]})
        manifest = feed.read_cache()["manifest"]
        feed.write_cache(manifest={**manifest, "presets": [
            {k: v for k, v in entry.items() if k != "tags"}
            for entry in manifest["presets"]]})
        feed.write_cache(last_checked=1)
        assert [e["tags"] for e in ask("/api/feed")["available"]] == [[]]
        ask("/api/feed/install", {"ids": ["nest", "lamb"]})
        assert listed("remote:nest")["tags"] == ["blue"]
