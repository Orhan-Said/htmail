"""The preset pack in feed/, which is what orhansaid.com serves.

Every htmail install that presses Get more reads these files, and a broken
one fails for all of them at once. So they are checked here exactly as a
client checks them: the manifest, every digest, every size cap, and every
preset as a document, links included. A pack that would fail on a client
fails CI first.
"""
import hashlib
import json
import subprocess
import sys

import pytest

from htmail import app as app_module
from htmail import feed
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.paths import REPO_ROOT

PACK = REPO_ROOT / "feed"


def manifest():
    raw = (PACK / "index.json").read_bytes()
    return feed.validate_manifest(json.loads(raw.decode("utf-8")))


def entries():
    return manifest()["presets"]


def preset(entry):
    return json.loads((PACK / entry["file"]).read_bytes().decode("utf-8"))


class TestThePack:
    def test_the_first_pack_offers_black_friday(self):
        assert [e["id"] for e in entries()] == ["black-friday"]

    def test_every_preset_file_is_in_the_manifest(self):
        on_disk = sorted(p.name for p in PACK.glob("*.json")
                         if p.name != "index.json")
        assert on_disk == sorted(e["file"] for e in entries())

    def test_every_file_is_named_for_its_id(self):
        for entry in entries():
            assert entry["file"] == f"{entry['id']}.json"

    def test_every_digest_matches_its_file(self):
        for entry in entries():
            body = (PACK / entry["file"]).read_bytes()
            assert hashlib.sha256(body).hexdigest() == entry["sha256"], \
                entry["id"]

    def test_everything_fits_the_client_limits(self):
        assert (PACK / "index.json").stat().st_size <= feed.MANIFEST_MAX
        sizes = [(PACK / e["file"]).stat().st_size for e in entries()]
        assert all(size <= feed.PRESET_MAX for size in sizes)
        assert sum(sizes) <= feed.INSTALL_MAX

    def test_every_preset_is_a_valid_document(self):
        for entry in entries():
            raw = preset(entry)
            document = feed.preset_document(raw)
            assert document["subject"] == raw["subject"]

    def test_names_and_descriptions_match_the_manifest(self):
        for entry in entries():
            raw = preset(entry)
            assert (raw["name"], raw.get("description", "")) == \
                (entry["name"], entry["description"])

    def test_the_manifest_is_what_the_builder_would_write(self):
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "build_feed.py"),
             str(PACK), "--check"],
            capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stdout + result.stderr


class TestServedToAClient:
    """The pack as a client reads it, through feed.py's own fetch path."""

    def test_the_client_reads_the_manifest(self):
        opener = directory_opener(PACK)
        assert feed.fetch_manifest(MANIFEST_URL, opener=opener) == manifest()

    def test_the_client_reads_every_preset(self):
        opener = directory_opener(PACK)
        for entry in entries():
            fetched = feed.fetch_preset(entry, MANIFEST_URL, opener=opener)
            assert fetched == preset(entry)

    @pytest.fixture
    def from_the_pack(self, monkeypatch, token):
        monkeypatch.setenv("HTMAIL_PRESET_FEED", MANIFEST_URL)
        monkeypatch.setattr(app_module, "FEED_OPENER",
                            directory_opener(PACK))
        return token                # the headers every /api/ call needs

    def test_the_app_installs_the_whole_pack(self, client, from_the_pack):
        wanted = [e["id"] for e in entries()]
        r = client.post("/api/feed/install", headers=from_the_pack,
                        json={"ids": wanted})
        assert r.status_code == 200, r.get_json()
        listed = client.get("/api/presets",
                            headers=from_the_pack).get_json()["presets"]
        assert {f"remote:{i}" for i in wanted} <= {p["id"] for p in listed}
