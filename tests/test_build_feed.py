"""The manifest generator.

Digests are mandatory, so this script is the supported way to produce a feed.
If it is wrong, every feed built with it is wrong.
"""
import hashlib
import json
import subprocess
import sys

import pytest

from tests.paths import REPO_ROOT

SCRIPT = REPO_ROOT / "tools" / "build_feed.py"


def run(directory, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(directory), *args],
        capture_output=True, text=True, check=False)


def write_preset(directory, slug, subject="Hello", name=None):
    document = {
        "name": name or slug.replace("-", " ").title(),
        "description": f"A preset called {slug}.",
        "version": 1, "subject": subject, "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": [{"id": "b1", "type": "paragraph", "text": "Hi"}]},
        "footer": {"blocks": []},
    }
    path = directory / f"{slug}.json"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def feed_dir(tmp_path):
    d = tmp_path / "presets"
    d.mkdir()
    return d


def manifest_of(directory):
    return json.loads((directory / "index.json").read_text())


class TestGeneration:
    def test_writes_a_manifest_with_a_digest_per_preset(self, feed_dir):
        path = write_preset(feed_dir, "black-friday")
        assert run(feed_dir).returncode == 0

        entry = manifest_of(feed_dir)["presets"][0]
        assert entry["id"] == "black-friday"
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_the_generated_manifest_passes_the_client_validator(self,
                                                                feed_dir):
        from htmail import feed as feed_module
        write_preset(feed_dir, "black-friday")
        write_preset(feed_dir, "spring-sale")
        run(feed_dir)
        assert len(feed_module.validate_manifest(
            manifest_of(feed_dir))["presets"]) == 2

    def test_name_and_description_come_from_the_preset_file(self, feed_dir):
        write_preset(feed_dir, "black-friday", name="Black Friday")
        run(feed_dir)
        entry = manifest_of(feed_dir)["presets"][0]
        assert entry["name"] == "Black Friday"
        assert "black-friday" in entry["description"]

    def test_index_json_is_not_treated_as_a_preset(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        run(feed_dir)  # second pass sees the index it just wrote
        assert [e["id"] for e in manifest_of(feed_dir)["presets"]] == ["one"]

    def test_revisions_start_at_one(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        assert manifest_of(feed_dir)["presets"][0]["revision"] == 1

    def test_an_unchanged_preset_keeps_its_revision(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        run(feed_dir, "--bump")
        assert manifest_of(feed_dir)["presets"][0]["revision"] == 1


class TestBump:
    def test_editing_without_bump_leaves_the_revision_alone(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        write_preset(feed_dir, "one", subject="Edited")
        run(feed_dir)
        assert manifest_of(feed_dir)["presets"][0]["revision"] == 1

    def test_editing_with_bump_raises_the_revision(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        write_preset(feed_dir, "one", subject="Edited")
        run(feed_dir, "--bump")
        assert manifest_of(feed_dir)["presets"][0]["revision"] == 2

    def test_bump_only_touches_what_changed(self, feed_dir):
        write_preset(feed_dir, "one")
        write_preset(feed_dir, "two")
        run(feed_dir)
        write_preset(feed_dir, "one", subject="Edited")
        run(feed_dir, "--bump")
        revisions = {e["id"]: e["revision"]
                     for e in manifest_of(feed_dir)["presets"]}
        assert revisions == {"one": 2, "two": 1}

    def test_the_digest_updates_whether_or_not_the_revision_does(self,
                                                                 feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        before = manifest_of(feed_dir)["presets"][0]["sha256"]
        path = write_preset(feed_dir, "one", subject="Edited")
        run(feed_dir)
        after = manifest_of(feed_dir)["presets"][0]["sha256"]
        assert after != before
        assert after == hashlib.sha256(path.read_bytes()).hexdigest()


class TestCheck:
    def test_reports_up_to_date(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        result = run(feed_dir, "--check")
        assert result.returncode == 0
        assert "up to date" in result.stdout

    def test_detects_drift_and_exits_non_zero(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        write_preset(feed_dir, "one", subject="Edited")
        result = run(feed_dir, "--check")
        assert result.returncode == 1
        assert "added or edited" in result.stdout

    def test_check_writes_nothing(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        before = (feed_dir / "index.json").read_text()
        write_preset(feed_dir, "one", subject="Edited")
        run(feed_dir, "--check")
        assert (feed_dir / "index.json").read_text() == before


class TestRefusals:
    def test_an_invalid_slug_is_refused(self, feed_dir):
        (feed_dir / "Not A Slug.json").write_text("{}", encoding="utf-8")
        result = run(feed_dir)
        assert result.returncode == 1
        assert "not a valid id" in result.stderr

    def test_malformed_json_is_refused(self, feed_dir):
        (feed_dir / "broken.json").write_text("{not json", encoding="utf-8")
        result = run(feed_dir)
        assert result.returncode == 1
        assert "not valid JSON" in result.stderr

    def test_an_empty_directory_is_refused(self, feed_dir):
        result = run(feed_dir)
        assert result.returncode == 1
        assert "no preset files" in result.stderr

    def test_one_bad_file_stops_the_whole_manifest(self, feed_dir):
        write_preset(feed_dir, "good")
        (feed_dir / "broken.json").write_text("{not json", encoding="utf-8")
        assert run(feed_dir).returncode == 1
        assert not (feed_dir / "index.json").exists()


class TestDriftDetection:
    """--check has to notice files appearing and disappearing, not only edits."""

    def test_a_newly_added_preset_is_drift(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        write_preset(feed_dir, "two")          # added after the manifest
        result = run(feed_dir, "--check")
        assert result.returncode == 1
        assert "two" in result.stdout

    def test_a_deleted_preset_is_drift(self, feed_dir):
        write_preset(feed_dir, "one")
        write_preset(feed_dir, "two")
        run(feed_dir)
        (feed_dir / "two.json").unlink()
        result = run(feed_dir, "--check")
        assert result.returncode == 1
        assert "no longer on disk" in result.stdout
        assert "two" in result.stdout

    def test_regenerating_drops_a_deleted_preset_and_says_so(self, feed_dir):
        write_preset(feed_dir, "one")
        write_preset(feed_dir, "two")
        run(feed_dir)
        (feed_dir / "two.json").unlink()
        result = run(feed_dir)
        assert [e["id"] for e in manifest_of(feed_dir)["presets"]] == ["one"]
        assert "dropped from the manifest" in result.stdout

    def test_a_new_preset_is_never_bumped_past_one(self, feed_dir):
        write_preset(feed_dir, "one")
        run(feed_dir)
        write_preset(feed_dir, "two")
        run(feed_dir, "--bump")
        revisions = {e["id"]: e["revision"]
                     for e in manifest_of(feed_dir)["presets"]}
        assert revisions == {"one": 1, "two": 1}


class TestRevisionSafety:
    def test_an_unreadable_manifest_aborts_rather_than_resetting(self,
                                                                 feed_dir):
        """Silently starting over would reset every revision to 1, so nobody
        who already installed would ever be offered an update again."""
        write_preset(feed_dir, "one")
        run(feed_dir)
        run(feed_dir, "--bump")
        (feed_dir / "one.json").write_text('{"name":"One","description":"",'
                                           '"version":1,"subject":"edited"}')
        run(feed_dir, "--bump")
        before = manifest_of(feed_dir)["presets"][0]["revision"]

        (feed_dir / "index.json").write_text("{corrupt", encoding="utf-8")
        result = run(feed_dir)
        assert result.returncode == 1
        assert "reset every revision" in result.stderr
        # and the corrupt file is left alone rather than overwritten
        assert (feed_dir / "index.json").read_text() == "{corrupt"
        assert before >= 1

    def test_a_non_string_name_is_refused(self, feed_dir):
        import json as _json
        (feed_dir / "one.json").write_text(_json.dumps(
            {"name": 42, "description": "", "version": 1, "subject": "x"}))
        result = run(feed_dir)
        assert result.returncode == 1
        assert "non-empty string" in result.stderr
