"""Presets that are both built in and in the feed.

A few holiday presets ship with the app under the id, name and revision they
have in the feed. Get more must not offer those again, and must offer a
newer revision as an update, never as a second copy.
"""
import pytest

from htmail import app as app_module
from htmail import config
from tests.feed_packs import build, write_preset
from tests.feed_server import MANIFEST_URL, directory_opener


@pytest.fixture
def garland_built_in(monkeypatch, tmp_path):
    """An app that ships Christmas: Garland, at revision 1. The presets it
    really ships are left out, so adding one there cannot change this."""
    directory = tmp_path / "builtin"
    directory.mkdir()
    write_preset(directory, "christmas-garland", "Christmas: Garland")
    monkeypatch.setattr(config, "presets_dir", lambda: directory)


@pytest.fixture
def pack(monkeypatch, tmp_path):
    """A feed offering the same garland, and a wreath that is not built in."""
    directory = tmp_path / "pack"
    directory.mkdir()
    write_preset(directory, "christmas-garland", "Christmas: Garland")
    write_preset(directory, "christmas-wreath", "Christmas: Wreath")
    build(directory)
    monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
    monkeypatch.setattr(app_module, "FEED_OPENER", directory_opener(directory))
    return directory


def offered(client, token):
    reply = client.post("/api/feed/check", headers=token)
    return [(e["id"], e["kind"], e["installed_revision"])
            for e in reply.get_json()["available"]]


def catalogue(client, token):
    listed = client.get("/api/presets", headers=token).get_json()["presets"]
    return [(p["id"], p["name"], p["revision"]) for p in listed
            if p["name"].startswith("Christmas")]


@pytest.mark.usefixtures("garland_built_in")
class TestAPresetThatIsAlsoBuiltIn:
    def test_the_same_revision_is_not_offered(self, client, token, pack):
        assert offered(client, token) == [("christmas-wreath", "new", None)]

    def test_a_higher_revision_is_offered_as_an_update(self, client, token,
                                                       pack):
        write_preset(pack, "christmas-garland", "Christmas: Garland",
                     subject="Redrawn")
        build(pack, "--bump")
        assert offered(client, token) == [
            ("christmas-garland", "update", 1),
            ("christmas-wreath", "new", None)]

    def test_installing_the_update_leaves_one_garland(self, client, token,
                                                      pack):
        assert catalogue(client, token) == [
            ("builtin:christmas-garland", "Christmas: Garland", 1)]
        write_preset(pack, "christmas-garland", "Christmas: Garland",
                     subject="Redrawn")
        build(pack, "--bump")
        offered(client, token)
        reply = client.post("/api/feed/install", headers=token,
                            json={"ids": ["christmas-garland"]})
        assert reply.status_code == 200, reply.get_json()
        assert catalogue(client, token) == [
            ("remote:christmas-garland", "Christmas: Garland", 2)]
        assert offered(client, token) == [("christmas-wreath", "new", None)]
