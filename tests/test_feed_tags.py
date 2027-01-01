"""Tags in a feed: tags.toml, the manifest built from it, and a client's
reading of a manifest it cannot trust."""
import json
import re

import pytest

from htmail import feed, tags
from htmail.render.document import DocumentError
from tests.feed_packs import write_preset
from tests.paths import REPO_ROOT
from tests.test_build_feed import manifest_of, run
from tests.test_publish_feed import publish


@pytest.fixture
def pack(tmp_path):
    """Two presets, tagged, with a current manifest."""
    directory = tmp_path / "pack"
    directory.mkdir()
    write_preset(directory, "easter-nest", "Easter: Nest")
    write_preset(directory, "plain", "Plain")
    write_tags(directory, 'easter-nest = ["greeting", "light"]',
               'plain = ["letter"]')
    assert run(directory).returncode == 0
    return directory


def write_tags(directory, *lines):
    (directory / "tags.toml").write_text("\n".join(lines) + "\n", "utf-8")


class TestBuilding:
    def test_the_manifest_has_each_presets_tags(self, pack):
        assert {e["id"]: e["tags"] for e in manifest_of(pack)["presets"]} == {
            "easter-nest": ["greeting", "light"], "plain": ["letter"]}

    def test_the_preset_files_do_not(self, pack):
        assert "tags" not in json.loads((pack / "plain.json").read_text())

    def test_without_the_file_there_are_none(self, pack):
        (pack / "tags.toml").unlink()
        assert run(pack).returncode == 0
        assert all("tags" not in e for e in manifest_of(pack)["presets"])

    def test_a_pack_without_tags_is_still_current(self, tmp_path):
        write_preset(tmp_path, "plain", "Plain")
        assert run(tmp_path).returncode == 0
        assert run(tmp_path, "--check").returncode == 0

    @pytest.mark.parametrize("lines, why", [
        (['easter-nest = ["kids"]', 'plain = ["kids"]', 'gone = ["kids"]'],
         "error: tags.toml: 'gone' has no preset file"),
        (['easter-nest = ["kids"]'],
         "error: tags.toml: 'plain' has no line"),
        (['easter-nest = []', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest' has no tags"),
        (['easter-nest = ["kids", "dark", "kids"]', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest' has 'kids' twice"),
        (['easter-nest = ["Two Words"]', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest': 'Two Words' is not a tag"),
        (['easter-nest = [7]', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest': 7 is not a tag"),
        (['easter-nest = ["chrismas"]', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest': 'chrismas' is not one of the tags"),
        (['easter-nest = "kids"', 'plain = ["kids"]'],
         "error: tags.toml: 'easter-nest' must be a list of tags"),
        (['easter-nest = ["kids"', 'plain = ["kids"]'],
         "error: tags.toml is not valid TOML: "),
        (['plain = ["kids"]', 'plain = ["dark"]', 'easter-nest = ["kids"]'],
         "error: tags.toml is not valid TOML: "),
    ])
    def test_what_is_refused(self, pack, lines, why):
        before = (pack / "index.json").read_bytes()
        write_tags(pack, *lines)
        for arguments in ([], ["--check"]):
            result = run(pack, *arguments)
            assert result.returncode == 1
            assert [line for line in result.stderr.splitlines()
                    if line.startswith(why)], result.stderr
        assert (pack / "index.json").read_bytes() == before

    def test_too_many_tags(self, pack):
        every = ["invitation", "greeting", "congratulations", "thank-you",
                 "announcement", "offer", "newsletter", "guide", "reminder",
                 "notice", "confirmation", "letter", "outreach", "receipt",
                 "personal", "business", "team"]
        write_tags(pack, f"easter-nest = {json.dumps(every)}",
                   'plain = ["kids"]')
        assert "'easter-nest' has 17 tags, over the 16 a client shows" in \
            run(pack).stderr

    def test_every_mistake_is_named_at_once(self, pack):
        write_tags(pack, 'gone = ["kids"]', 'plain = ["nope"]')
        assert len(run(pack).stderr.splitlines()) == 3


class TestATagEdit:
    @pytest.fixture
    def edited(self, pack):
        write_tags(pack, 'easter-nest = ["greeting", "dark"]',
                   'plain = ["letter"]')
        return pack

    def test_it_is_drift(self, edited):
        result = run(edited, "--check")
        assert result.returncode == 1
        assert "easter-nest" in result.stdout
        assert "plain" not in result.stdout

    @pytest.mark.parametrize("arguments", [[], ["--bump"]])
    def test_it_needs_no_new_revision(self, edited, arguments):
        result = run(edited, *arguments)
        assert result.returncode == 0
        assert "--bump" not in result.stdout
        entry = manifest_of(edited)["presets"][0]
        assert (entry["revision"], entry["tags"]) == (1, ["greeting", "dark"])
        assert run(edited, "--check").returncode == 0

    def test_removing_the_file_is_drift(self, pack):
        (pack / "tags.toml").unlink()
        assert run(pack, "--check").returncode == 1

    def test_it_can_be_published_over_the_old_tags(self, pack, tmp_path):
        site = tmp_path / "site"
        site.mkdir()
        assert publish(site, pack, "--skip-previews").returncode == 0
        write_tags(pack, 'easter-nest = ["greeting", "dark"]',
                   'plain = ["letter"]')
        refused = publish(site, pack, "--skip-previews")
        assert refused.returncode == 1
        assert "easter-nest" in refused.stderr
        assert run(pack).returncode == 0
        result = publish(site, pack, "--skip-previews")
        assert result.returncode == 0, result.stderr
        assert manifest_of(site)["presets"][0]["tags"] == ["greeting", "dark"]
        assert sorted(p.name for p in site.iterdir()) == [
            "easter-nest.json", "index.json", "plain.json"]


def manifest(**fields):
    return {"schema": 1, "presets": [
        {"id": "one", "name": "One", "revision": 1, "file": "one.json",
         "sha256": "0" * 64, **fields}]}


class TestReadingAManifest:
    @pytest.mark.parametrize("fields, kept", [
        ({"tags": ["kids", "new-in-2028"]}, ["kids", "new-in-2028"]),
        ({"tags": None}, []), ({"tags": "kids"}, []),
        ({"tags": {"a": "b"}}, []),
        ({"tags": ["<img src=x>", "ok", 5, ["kids"], "ok"]}, ["ok"]),
        ({"tags": ["x" * 33, "x" * 32]}, ["x" * 32]),
        ({"tags": [f"t{n}" for n in range(9000)]},
         [f"t{n}" for n in range(16)]),
    ])
    def test_tags_never_make_it_unreadable(self, fields, kept):
        entry = feed.validate_manifest(manifest(**fields))["presets"][0]
        assert entry["tags"] == kept

    def test_a_list_without_any_is_not_one_that_says_there_are_none(self):
        """htmail 0.1.0 leaves them out of the list it keeps."""
        entry = feed.validate_manifest(manifest())["presets"][0]
        assert "tags" not in entry

    def test_a_preset_file_with_tags_is_still_refused(self):
        raw = {"name": "N", "version": 1, "subject": "", "theme": {},
               "header": {"blocks": []}, "body": {"blocks": []},
               "footer": {"blocks": []}}
        assert feed.preset_document(raw)["version"] == 1
        with pytest.raises(DocumentError, match="tags"):
            feed.preset_document({**raw, "tags": ["kids"]})


def test_the_docs_list_the_tags_there_are():
    text = (REPO_ROOT / "docs" / "feed.md").read_text("utf-8")
    table = text.split("| Group | Tags |", 1)[1].split("\n\n", 1)[0]
    documented = [(row.split("|")[1].strip(), re.findall(r"`([^`]+)`", row))
                  for row in table.splitlines()[2:]]
    assert documented[4:] == [
        ("Background", ["dark", "light"]),
        ("Color", ["red", "orange", "yellow", "green", "blue", "purple",
                   "pink", "brown", "gray", "white"])]
    assert documented == [
        (facet["label"], [t["tag"] for t in facet["tags"]])
        for facet in tags.vocabulary()]
