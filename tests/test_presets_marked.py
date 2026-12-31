"""Tags and favorites on the presets the app and the MCP server list."""
import json
import threading

import pytest

from htmail import app as app_module
from htmail import config, feed, marks, store, tags
from tests.feed_packs import build, write_preset
from tests.feed_server import MANIFEST_URL, directory_opener

DOCUMENT = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}


def install(slug, name="A preset", revision=1):
    store.install_remote({"id": slug, "name": name, "revision": revision},
                         DOCUMENT)


def listed(preset_id):
    return next(p for p in store.list_presets() if p["id"] == preset_id)


class TestTheListOfPresets:
    def test_a_built_in_preset_has_the_tags_it_ships_with(self):
        assert listed("builtin:receipt")["tags"] == [
            "confirmation", "receipt", "business", "shop", "plain", "light",
            "gray"]

    def test_every_built_in_tag_is_in_the_vocabulary(self):
        for entry in store.list_presets():
            assert entry["tags"], entry["id"]
            assert set(entry["tags"]) <= tags.KNOWN, entry["id"]

    def test_a_built_in_document_does_not_contain_them(self):
        assert "tags" not in store.load_preset("builtin:receipt")

    def test_only_a_built_in_file_may_have_them(self):
        """htmail 0.1.0 would refuse such a file, so this one does too."""
        store.save_preset("Note", DOCUMENT)
        path = config.user_presets_dir() / "note.json"
        raw = json.loads(path.read_text("utf-8"))
        path.write_text(json.dumps({**raw, "tags": ["kids"]}), "utf-8")
        assert listed("user:note")["tags"] == []
        with pytest.raises(store.PresetError, match="not a valid document"):
            store.load_preset("user:note")

    def test_a_download_has_the_tags_recorded_for_it(self):
        install("easter-nest")
        assert listed("remote:easter-nest")["tags"] == []
        marks.record_tags({"easter-nest": ["greeting", "light"]})
        assert listed("remote:easter-nest")["tags"] == ["greeting", "light"]

    def test_a_download_with_none_recorded_has_the_built_ins(self):
        install("receipt", revision=9)
        assert listed("remote:receipt")["tags"][:2] == [
            "confirmation", "receipt"]

    def test_a_favorite_and_own_tags(self):
        marks.set_favorite("builtin", "receipt", True)
        marks.change_own_tags("builtin", "receipt", add=["Shop"])
        entry = listed("builtin:receipt")
        assert (entry["favorite"], entry["own_tags"]) == (True, ["Shop"])
        assert (listed("builtin:plain")["favorite"],
                listed("builtin:plain")["own_tags"]) == (False, [])

    def test_a_damaged_file_of_marks_leaves_the_list_whole(self):
        config.preset_marks_path().write_bytes(b"{{{")
        assert len(store.list_presets()) == 19

    def test_no_preset_file_gains_a_field(self):
        install("easter-nest")
        store.save_preset("Note", DOCUMENT)
        for source, slug in (("remote", "easter-nest"), ("user", "note")):
            marks.set_favorite(source, slug, True)
            marks.change_own_tags(source, slug, add=["Q1"])
        marks.record_tags({"easter-nest": ["kids"]})
        for path in (config.remote_presets_dir() / "easter-nest.json",
                     config.user_presets_dir() / "note.json"):
            assert sorted(json.loads(path.read_text("utf-8"))) == sorted([
                "name", "description", *DOCUMENT,
                *(["revision"] if "remote" in str(path) else [])])


class TestWhatAMarkOutlives:
    def mark(self, source, slug):
        marks.set_favorite(source, slug, True)
        marks.change_own_tags(source, slug, add=["Q1"])

    def marked(self, preset_id):
        entry = listed(preset_id)
        return entry["favorite"], entry["own_tags"]

    def test_a_download_over_the_built_in_and_back(self):
        self.mark("builtin", "receipt")
        install("receipt", revision=9)
        assert self.marked("remote:receipt") == (True, ["Q1"])
        store.delete_preset("remote:receipt")
        assert self.marked("builtin:receipt") == (True, ["Q1"])

    def test_an_update_and_a_delete(self):
        install("easter-nest")
        self.mark("remote", "easter-nest")
        install("easter-nest", revision=2)
        assert self.marked("remote:easter-nest") == (True, ["Q1"])
        store.delete_preset("remote:easter-nest")
        install("easter-nest", revision=2)
        assert self.marked("remote:easter-nest") == (True, ["Q1"])

    def test_the_persons_own_preset_takes_them_with_it(self):
        store.save_preset("Note", DOCUMENT)
        self.mark("user", "note")
        store.save_preset("Note", DOCUMENT)
        assert self.marked("user:note") == (True, ["Q1"])
        store.delete_preset("user:note")
        assert marks.read() == {}
        store.save_preset("Note", DOCUMENT)
        assert self.marked("user:note") == (False, [])

    def test_one_deleted_by_an_older_htmail_leaves_none_behind(self):
        store.save_preset("Note", DOCUMENT)
        self.mark("user", "note")
        (config.user_presets_dir() / "note.json").unlink()
        store.save_preset("Note", DOCUMENT, replace=False)
        assert self.marked("user:note") == (False, [])

    def test_a_refused_save_keeps_them(self):
        store.save_preset("Note", DOCUMENT)
        self.mark("user", "note")
        with pytest.raises(store.PresetError, match="already exists"):
            store.save_preset("Note", DOCUMENT, replace=False)
        assert self.marked("user:note") == (True, ["Q1"])

    def test_marks_that_cannot_be_cleared_do_not_stop_a_delete(
            self, monkeypatch):
        store.save_preset("Note", DOCUMENT)

        def busy(*_):
            raise marks.MarksError("busy")
        monkeypatch.setattr(marks, "forget", busy)
        store.delete_preset("user:note")
        store.save_preset("Note", DOCUMENT)
        assert listed("user:note")["name"] == "Note"


@pytest.fixture
def pack(tmp_path, monkeypatch, token):
    """A feed of three presets, two of them tagged, that installs."""
    directory = tmp_path / "pack"
    directory.mkdir()
    write_preset(directory, "easter-nest", "Easter: Nest")
    write_preset(directory, "easter-lamb", "Easter: Lamb")
    write_preset(directory, "receipt", "Receipt")
    (directory / "tags.toml").write_text(
        'easter-nest = ["greeting", "light"]\n'
        'easter-lamb = ["invitation", "kids"]\nreceipt = ["receipt"]\n')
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


class TestTheApi:
    def test_the_page_gets_the_vocabulary_with_the_presets(self, ask):
        answer = ask("/api/presets")
        assert [f["label"] for f in answer["facets"]] == [
            "Type", "For", "Picture", "Style", "Background", "Color"]
        assert answer["facets"][0]["tags"][3] == {
            "tag": "thank-you", "label": "Thank you"}
        assert answer["notice"] is None

    def test_a_damaged_file_is_mentioned(self, ask):
        config.preset_marks_path().write_bytes(b"{{{")
        assert ask("/api/presets")["notice"].startswith(
            "Some of your favorites and tags could not be read from ")

    def test_starring_and_not(self, ask):
        assert ask("/api/presets/builtin:receipt/favorite",
                   {"favorite": True}) == {
            "id": "builtin:receipt", "favorite": True}
        assert listed("builtin:receipt")["favorite"] is True
        ask("/api/presets/builtin:receipt/favorite", {"favorite": False})
        assert listed("builtin:receipt")["favorite"] is False

    @pytest.mark.parametrize("body", [
        {}, {"favorite": "true"}, {"favorite": 1}, {"favorite": None}])
    def test_a_favorite_is_true_or_false(self, ask, body):
        assert ask("/api/presets/builtin:receipt/favorite", body, 400) == {
            "error": "favorite must be true or false", "path": None}

    @pytest.mark.parametrize("preset_id, status", [
        ("remote:nowhere", 404), ("user:nowhere", 404), ("nowhere", 400),
        ("builtin:../accounts", 400)])
    def test_only_a_preset_there_is_can_be_starred(self, ask, preset_id,
                                                   status):
        ask(f"/api/presets/{preset_id}/favorite", {"favorite": True}, status)
        ask(f"/api/presets/{preset_id}/tags", {"add": ["Q1"]}, status)
        assert not config.preset_marks_path().exists()

    def test_changing_requires_the_token(self, client, token):
        for path, body in (("favorite", {"favorite": True}),
                           ("tags", {"add": ["Q1"]})):
            url = f"/api/presets/builtin:receipt/{path}"
            assert client.post(url, json=body).status_code == 403
            assert client.post(url, json=body, headers={
                **token, "Origin": "https://evil.test"}).status_code == 403

    def test_own_tags(self, ask):
        url = "/api/presets/builtin:receipt/tags"
        assert ask(url, {"add": [" Q1 ", "Clients"]}) == {
            "id": "builtin:receipt", "own_tags": ["Q1", "Clients"]}
        assert ask(url, {"add": ["Novruz"], "remove": ["q1"]})[
            "own_tags"] == ["Clients", "Novruz"]
        assert listed("builtin:receipt")["own_tags"] == ["Clients", "Novruz"]

    @pytest.mark.parametrize("body, why", [
        ({"add": "Q1"}, "tags must be a list"),
        ({"add": [5]}, "a tag must be text"),
        ({"add": [""]}, "a tag cannot be empty"),
        ({"add": ["x" * 41]}, "a tag can have at most 40 characters"),
        ({"add": [f"t{n}" for n in range(21)]},
         "a preset can have at most 20 tags of your own")])
    def test_own_tags_that_are_refused(self, ask, body, why):
        assert ask("/api/presets/builtin:receipt/tags", body,
                   400)["error"] == why

    def test_two_windows_adding_at_once_both_count(self, token):
        def add(tag):
            with app_module.create_app().test_client() as c:
                c.post("/api/presets/builtin:receipt/tags", headers=token,
                       json={"add": [tag]})
        threads = [threading.Thread(target=add, args=(f"t{n}",))
                   for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(listed("builtin:receipt")["own_tags"]) == [
            f"t{n}" for n in range(8)]


@pytest.mark.usefixtures("pack")
class TestTheFeed:
    def offered(self, ask, path="/api/feed"):
        return {e["id"]: e for e in ask(path)["available"]}

    def test_an_offer_has_its_tags(self, ask):
        ask("/api/feed/check", {})
        entry = self.offered(ask)["easter-lamb"]
        assert (entry["tags"], entry["own_tags"], entry["favorite"]) == (
            ["invitation", "kids"], [], False)

    def test_an_offer_can_be_starred_and_arrives_starred(self, ask):
        ask("/api/feed/check", {})
        ask("/api/presets/remote:easter-lamb/favorite", {"favorite": True})
        assert self.offered(ask)["easter-lamb"]["favorite"] is True
        checked = ask("/api/feed/check", {})["available"]
        assert [e["id"] for e in checked if e["favorite"]] == ["easter-lamb"]
        ask("/api/feed/install", {"ids": ["easter-lamb"]})
        entry = listed("remote:easter-lamb")
        assert (entry["favorite"], entry["tags"]) == (
            True, ["invitation", "kids"])

    def test_an_offer_cannot_be_tagged_before_it_is_installed(self, ask):
        ask("/api/feed/check", {})
        ask("/api/presets/remote:easter-lamb/tags", {"add": ["Q1"]}, 404)

    def test_installing_replaces_the_tags_of_an_older_revision(self, ask):
        marks.record_tags({"easter-nest": ["kids", "dark"]})
        ask("/api/feed/install", {"ids": ["easter-nest"]})
        assert listed("remote:easter-nest")["tags"] == ["greeting", "light"]

    def test_an_install_stands_when_the_tags_cannot_be_recorded(
            self, ask, monkeypatch):
        def busy(*_):
            raise marks.MarksError("busy")
        monkeypatch.setattr(marks, "record_tags", busy)
        answer = ask("/api/feed/install", {"ids": ["easter-nest"]})
        assert [p["id"] for p in answer["installed"]] == [
            "remote:easter-nest"]

    def test_a_check_brings_new_tags_to_what_is_installed(self, ask):
        """As when htmail 0.1.0 installed it, or the feed was re-tagged."""
        install("easter-nest")
        install("easter-lamb", revision=2)
        assert listed("remote:easter-nest")["tags"] == []
        ask("/api/feed/check", {})
        assert listed("remote:easter-nest")["tags"] == ["greeting", "light"]
        assert listed("remote:easter-lamb")["tags"] == []

    def test_a_check_records_nothing_for_what_is_not_downloaded(self, ask):
        ask("/api/feed/check", {})
        assert not config.preset_marks_path().exists()

    def test_the_cached_manifest_keeps_the_tags(self, ask):
        ask("/api/feed/check", {})
        cached = feed.read_cache()["manifest"]["presets"]
        assert [e["tags"] for e in cached] == [
            ["invitation", "kids"], ["greeting", "light"], ["receipt"]]
