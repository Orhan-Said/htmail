"""The publish script: feed/ in, the files orhansaid.com serves out.

It is the only way a preset reaches every client, so it refuses anything a
client would refuse, and anything that would strand people who already
installed: a manifest that does not describe its files, a preset that fails
validation, a revision that goes down, or a preset edited without a new
revision. It writes nothing until all of that has passed, and it never
deletes or runs git.
"""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys

import pytest

from htmail import feed
from htmail.render.document import iter_blocks
from tests.feed_packs import ART_URL, png
from tests.feed_server import MANIFEST_URL, directory_opener
from tests.paths import REPO_ROOT

SCRIPT = REPO_ROOT / "tools" / "publish_feed.py"
BUILDER = REPO_ROOT / "tools" / "build_feed.py"


def publish(target, source, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(target), "--source", str(source),
         *args],
        capture_output=True, text=True, check=False)


def rebuild(source, *args):
    result = subprocess.run([sys.executable, str(BUILDER), str(source), *args],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def edit(source, slug, **changes):
    path = source / f"{slug}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(changes)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def manifest_of(directory):
    return json.loads((directory / "index.json").read_text(encoding="utf-8"))


def listing(directory):
    return sorted(str(p.relative_to(directory))
                  for p in directory.rglob("*") if p.is_file())


@pytest.fixture
def source(tmp_path):
    """A pack of one preset, whatever else feed/ offers by now."""
    pack = tmp_path / "source"
    pack.mkdir()
    shutil.copy(REPO_ROOT / "feed" / "black-friday.json", pack)
    rebuild(pack)
    return pack


@pytest.fixture
def target(tmp_path):
    out = tmp_path / "site" / "public" / "htmail" / "presets"
    out.mkdir(parents=True)
    return out


class TestPublishing:
    def test_copies_the_pack_byte_for_byte(self, source, target):
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 0, result.stderr
        assert listing(target) == ["black-friday.json", "index.json"]
        for name in listing(target):
            assert (target / name).read_bytes() == \
                (source / name).read_bytes()

    def test_the_output_is_a_feed_the_client_reads(self, source, target):
        assert publish(target, source, "--skip-previews").returncode == 0
        opener = directory_opener(target)
        manifest = feed.fetch_manifest(MANIFEST_URL, opener=opener)
        for entry in manifest["presets"]:
            fetched = feed.fetch_preset(entry, MANIFEST_URL, opener=opener)
            assert feed.preset_document(fetched)["subject"] == "24 hours only"

    def test_says_what_to_commit_and_runs_no_git(self, source, target):
        result = publish(target, source, "--skip-previews")
        assert "git add" in result.stdout
        assert not (target.parent / ".git").exists()

    def test_publishing_again_is_allowed(self, source, target):
        assert publish(target, source, "--skip-previews").returncode == 0
        assert publish(target, source, "--skip-previews").returncode == 0


class TestTheRealPack:
    def test_all_of_feed_goes_out_once_its_pictures_are_there(self, target,
                                                              tmp_path):
        """The pictures are on the website, not here, so stand-ins take
        their names."""
        pack, art = REPO_ROOT / "feed", tmp_path / "art"
        art.mkdir()
        used = {block["src"].removeprefix(ART_URL)
                for entry in manifest_of(pack)["presets"]
                for _, block in iter_blocks(feed.preset_document(
                    json.loads((pack / entry["file"]).read_text("utf-8"))))
                if block["type"] == "image"}
        for name in used:
            (art / name).write_bytes(png())

        result = publish(target, pack, "--skip-previews", "--art", str(art))
        assert result.returncode == 0, result.stderr
        assert (target / "index.json").read_bytes() == \
            (pack / "index.json").read_bytes()
        assert {path.name for path in (target / "art").iterdir()} == used
        assert len(used) > 100


class TestRefusals:
    def test_a_missing_target(self, source, tmp_path):
        missing = tmp_path / "nope"
        result = publish(missing, source, "--skip-previews")
        assert result.returncode == 1
        assert "does not exist" in result.stderr
        assert not missing.exists()

    def test_a_target_inside_this_repository(self, source):
        result = publish(REPO_ROOT / "docs", source, "--skip-previews")
        assert result.returncode == 1
        assert "inside the htmail repository" in result.stderr

    def test_a_manifest_that_no_longer_describes_its_files(self, source,
                                                            target):
        edit(source, "black-friday", subject="Edited after the build")
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 1
        assert "black-friday" in result.stderr
        assert "build_feed.py" in result.stderr
        assert listing(target) == []

    def test_a_preset_a_client_would_refuse(self, source, target):
        document = json.loads((source / "black-friday.json").read_text())
        for block in document["body"]["blocks"]:
            if block["type"] == "button":
                block["href"] = "javascript:alert(1)"
        (source / "black-friday.json").write_text(json.dumps(document))
        rebuild(source)
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 1
        assert "javascript" in result.stderr
        assert listing(target) == []

    def test_a_revision_lower_than_the_published_one(self, source, target):
        assert publish(target, source, "--skip-previews").returncode == 0
        published = manifest_of(target)
        published["presets"][0]["revision"] = 5
        (target / "index.json").write_text(json.dumps(published))
        before = (target / "index.json").read_bytes()

        result = publish(target, source, "--skip-previews")
        assert result.returncode == 1
        assert "black-friday" in result.stderr
        assert "revision 1" in result.stderr and "5" in result.stderr
        assert (target / "index.json").read_bytes() == before

    def test_an_edit_that_keeps_the_published_revision(self, source, target):
        """Clients only download a higher revision, so this edit would reach
        new installs and never the people who already have the preset."""
        assert publish(target, source, "--skip-previews").returncode == 0
        edit(source, "black-friday", subject="A different subject")
        rebuild(source)                       # digest updated, revision not
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 1
        assert "--bump" in result.stderr
        assert json.loads((target / "black-friday.json").read_text())[
            "subject"] == "24 hours only"

    def test_the_same_edit_with_a_new_revision_goes_out(self, source, target):
        assert publish(target, source, "--skip-previews").returncode == 0
        edit(source, "black-friday", subject="A different subject")
        rebuild(source, "--bump")
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 0, result.stderr
        assert manifest_of(target)["presets"][0]["revision"] == 2


class TestLeftovers:
    def test_reports_files_the_new_feed_does_not_list(self, source, target):
        (target / "retired.json").write_text("{}")
        result = publish(target, source, "--skip-previews")
        assert result.returncode == 0, result.stderr
        assert "retired.json" in result.stdout
        assert (target / "retired.json").exists()


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.mark.e2e
@pytest.mark.skipif(importlib.util.find_spec("playwright") is None,
                    reason="previews need Playwright, which only the browser "
                           "job installs")
class TestPreviews:
    """Real screenshots, so they need Playwright's Chromium. The unit jobs
    run plain pytest without it, like the other browser tests."""

    def test_every_preset_gets_a_preview_of_its_published_bytes(self, source,
                                                                 target):
        result = publish(target, source)
        assert result.returncode == 0, result.stderr
        index = json.loads(
            (target / "previews" / "previews.json").read_text())
        assert sorted(index) == ["black-friday"]

        entry = index["black-friday"]
        published = (target / "black-friday.json").read_bytes()
        assert entry["sha256"] == hashlib.sha256(published).hexdigest()

        png = (target / "previews" / "black-friday.png").read_bytes()
        assert png[:8] == PNG_SIGNATURE
        width = int.from_bytes(png[16:20], "big")
        height = int.from_bytes(png[20:24], "big")
        assert (entry["width"], entry["height"]) == (width, height)
        assert width == 1280
        assert height > 200

    def test_a_preview_is_as_tall_as_the_email_not_the_window(self, source,
                                                               target):
        """A short email used to come out padded to the browser window's
        height, half the image empty canvas."""
        document = json.loads((source / "black-friday.json").read_text())
        document["header"]["blocks"] = []
        document["footer"]["blocks"] = []
        document["body"]["blocks"] = [
            {"id": "b1", "type": "paragraph", "text": "Short."}]
        (source / "black-friday.json").write_text(json.dumps(document))
        rebuild(source)
        assert publish(target, source).returncode == 0
        index = json.loads(
            (target / "previews" / "previews.json").read_text())
        assert index["black-friday"]["height"] < 400
