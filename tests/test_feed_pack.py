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
from collections import Counter

import pytest

from htmail import app as app_module
from htmail import feed
from htmail.render.document import iter_blocks
from tests.feed_packs import ART_URL
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.paths import REPO_ROOT

PACK = REPO_ROOT / "feed"
BUILT_IN = REPO_ROOT / "htmail" / "presets"

OCCASIONS = {
    "Anniversary": 12, "Birthday": 12, "Chinese New Year": 12,
    "Christmas": 12, "Easter": 12, "Fourth of July": 12, "Halloween": 12,
    "Mother's Day": 6, "New Year": 12, "New baby": 6, "Nowruz": 12,
    "Real estate": 12, "School": 12, "Thanksgiving": 6, "Valentine's Day": 12, "Wedding": 12,
}


def manifest():
    raw = (PACK / "index.json").read_bytes()
    return feed.validate_manifest(json.loads(raw.decode("utf-8")))


def entries():
    return manifest()["presets"]


def preset(entry):
    return json.loads((PACK / entry["file"]).read_bytes().decode("utf-8"))


class TestThePack:
    def test_it_offers_every_occasion_and_black_friday(self):
        names = [e["name"] for e in entries()]
        grouped = Counter(n.split(": ")[0] for n in names if ": " in n)
        assert grouped == OCCASIONS
        assert [n for n in names if ": " not in n] == ["Black Friday"]

    def test_no_two_presets_share_a_name(self):
        repeated = [name for name, count in
                    Counter(e["name"] for e in entries()).items() if count > 1]
        assert repeated == []

    def test_an_occasion_is_one_run_in_the_list(self):
        """Clients without groups (0.1.0) show the manifest's order, so an
        occasion split in two would be two places to look."""
        order = [e["name"].split(": ")[0] for e in entries()]
        runs = [name for i, name in enumerate(order)
                if i == 0 or order[i - 1] != name]
        assert len(runs) == len(OCCASIONS) + 1

    def test_some_presets_and_their_tags(self):
        tags = {e["id"]: e["tags"] for e in entries()}
        assert tags["real-estate-cold-outreach"] == [
            "letter", "outreach", "business", "objects", "illustrated",
            "elegant", "light", "orange"]
        assert tags["halloween-pumpkins"] == [
            "invitation", "personal", "kids", "lights", "objects",
            "illustrated", "playful", "light", "orange"]
        assert tags["black-friday"] == [
            "offer", "business", "shop", "plain", "light", "gray"]

    def test_every_preset_can_be_found_by_each_kind_of_filter(self):
        """One without a colour, say, would vanish for good as soon as
        somebody filtered by colour. Plain presets show no picture."""
        kinds = {
            "type": "invitation greeting congratulations thank-you "
                    "announcement offer newsletter guide reminder notice "
                    "confirmation letter outreach follow-up receipt",
            "for": "personal business team shop restaurant charity "
                   "community school kids grown-ups",
            "style": "elegant playful plain",
            "background": "dark light",
            "color": "red orange yellow green blue purple pink brown gray "
                     "white"}
        missing = [(e["id"], kind) for e in entries()
                   for kind, words in kinds.items()
                   if not set(words.split()) & set(e["tags"])]
        assert missing == []

    def test_every_picture_is_one_the_website_hosts(self):
        elsewhere = [
            (entry["id"], block["src"]) for entry in entries()
            for _, block in iter_blocks(feed.preset_document(preset(entry)))
            if block["type"] == "image"
            and not block["src"].startswith(ART_URL)]
        assert elsewhere == []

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


class TestTheSampler:
    """The few illustrated presets that ship inside the app. The rest are
    downloads, so the preset list stays short until somebody wants more."""

    def samples(self):
        return {path.stem: json.loads(path.read_text(encoding="utf-8"))
                for path in BUILT_IN.glob("*.json")
                if (PACK / path.name).exists()}

    def test_which_presets_ship(self):
        assert sorted(self.samples()) == [
            "birthday-cake", "chinese-new-year-lanterns",
            "christmas-garland", "halloween-pumpkins", "new-year-midnight",
            "nowruz-haft-sin", "real-estate-open-house",
            "school-graduation", "wedding-arch"]

    def test_each_is_the_one_in_the_feed(self):
        """Same id, revision and contents, so Get more does not offer it."""
        revisions = {e["id"]: e["revision"] for e in entries()}
        tags = {e["id"]: e["tags"] for e in entries()}
        for slug, shipped in self.samples().items():
            assert shipped.pop("revision") == revisions[slug] == 1
            assert shipped.pop("tags") == tags[slug]
            assert shipped == json.loads(
                (PACK / f"{slug}.json").read_text(encoding="utf-8"))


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
