"""The checks release.yml runs before anything is uploaded: the tag names the
version that was built, dist/ holds that build and nothing older, and the
changelog has a dated section for it, which becomes the release notes."""
import importlib.util
import zipfile

import pytest

from tests.paths import REPO_ROOT

_spec = importlib.util.spec_from_file_location(
    "release_check", REPO_ROOT / "tools" / "release_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

CHANGELOG = """\
# Changelog

## [Unreleased]

## [0.2.0] - 2027-01-10

### Fixed
- A fix.

## [0.1.0] - 2026-12-01

### Added
- The composer.

[Unreleased]: https://github.com/Orhan-Said/htmail/compare/v0.2.0...HEAD
[0.1.0]: https://github.com/Orhan-Said/htmail/releases/tag/v0.1.0
"""


def make_wheel(dist, version):
    path = dist / f"htmail-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"htmail-{version}.dist-info/METADATA",
                       f"Metadata-Version: 2.4\nName: htmail\n"
                       f"Version: {version}\n")
    return path


@pytest.fixture
def dist(tmp_path):
    folder = tmp_path / "dist"
    folder.mkdir()
    make_wheel(folder, "0.1.0")
    (folder / "htmail-0.1.0.tar.gz").write_bytes(b"")
    return folder


class TestChangelogNotes:
    def test_notes_are_that_versions_section(self):
        assert rc.changelog_notes(CHANGELOG, "0.1.0") == (
            "### Added\n- The composer.")

    def test_notes_stop_at_the_next_section(self):
        assert rc.changelog_notes(CHANGELOG, "0.2.0") == (
            "### Fixed\n- A fix.")

    def test_a_longer_version_is_not_a_match(self):
        text = ("## [0.1.0rc1] - 2026-11-30\n\n- a\n\n"
                "## [0.1.01] - 2026-11-30\n\n- b\n")
        with pytest.raises(rc.ReleaseCheckError,
                           match="no section for 0.1.0"):
            rc.changelog_notes(text, "0.1.0")

    def test_an_undated_section_is_refused(self):
        with pytest.raises(rc.ReleaseCheckError,
                           match="0.1.0 has no release date"):
            rc.changelog_notes("## [0.1.0]\n\n- x\n", "0.1.0")

    def test_an_empty_section_is_refused(self):
        text = "## [0.1.0] - 2026-12-01\n\n## [0.0.9] - 2026-11-01\n- y\n"
        with pytest.raises(rc.ReleaseCheckError,
                           match="section for 0.1.0 is empty"):
            rc.changelog_notes(text, "0.1.0")


class TestTag:
    def test_tag_must_be_v_plus_version(self):
        assert rc.check_tag("v0.1.0", "0.1.0") is None
        with pytest.raises(rc.ReleaseCheckError,
                           match="tag v0.1.1 does not match version 0.1.0"):
            rc.check_tag("v0.1.1", "0.1.0")
        with pytest.raises(rc.ReleaseCheckError):
            rc.check_tag("0.1.0", "0.1.0")


class TestBuiltVersion:
    def test_built_version_reads_the_wheel(self, dist):
        assert rc.built_version(dist) == "0.1.0"

    def test_a_stale_second_wheel_is_refused(self, dist):
        make_wheel(dist, "0.0.9")
        with pytest.raises(rc.ReleaseCheckError, match="expected one wheel"):
            rc.built_version(dist)

    def test_any_other_file_in_dist_is_refused(self, dist):
        """The upload sends everything in dist/, not only the two builds."""
        (dist / "htmail-0.0.9-py3-none-any.whl.metadata").write_text("x")
        with pytest.raises(rc.ReleaseCheckError, match="unexpected files"):
            rc.built_version(dist)

    def test_hidden_files_in_dist_are_ignored(self, dist):
        """uv build writes a .gitignore there, and the uploads' dist/* glob
        skips dot-files, so they are not part of the release."""
        (dist / ".gitignore").write_text("*\n")
        assert rc.built_version(dist) == "0.1.0"

    def test_a_mismatched_sdist_is_refused(self, dist):
        (dist / "htmail-0.1.0.tar.gz").rename(dist / "htmail-0.0.9.tar.gz")
        with pytest.raises(rc.ReleaseCheckError, match="sdist"):
            rc.built_version(dist)


class TestStampDev:
    def test_stamp_dev_appends_the_run_number(self):
        assert rc.stamp_dev('"""doc"""\nVERSION = "0.1.0"\nX = 1\n', 42) == (
            '"""doc"""\nVERSION = "0.1.0.dev42"\nX = 1\n')

    def test_stamp_dev_refuses_a_suffixed_version(self):
        with pytest.raises(rc.ReleaseCheckError):
            rc.stamp_dev('VERSION = "0.1.0rc1"\n', 42)

    def test_stamp_dev_refuses_text_without_a_version(self):
        with pytest.raises(rc.ReleaseCheckError):
            rc.stamp_dev("X = 1\n", 42)


class TestCommand:
    def test_check_command_writes_the_notes(self, dist, tmp_path):
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text(CHANGELOG)
        notes = tmp_path / "notes.md"
        assert rc.main(["check", "--tag", "v0.1.0", "--dist", str(dist),
                        "--changelog", str(changelog),
                        "--notes", str(notes)]) == 0
        assert notes.read_text() == "### Added\n- The composer.\n"

    def test_check_command_reports_a_mismatch(self, dist, tmp_path, capsys):
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text(CHANGELOG)
        notes = tmp_path / "notes.md"
        assert rc.main(["check", "--tag", "v9.9.9", "--dist", str(dist),
                        "--changelog", str(changelog),
                        "--notes", str(notes)]) == 1
        assert capsys.readouterr().err.startswith("release check: tag v9.9.9")
        assert not notes.exists()

    def test_stamp_dev_command_rewrites_the_config(self, tmp_path, capsys):
        config = tmp_path / "config.py"
        config.write_text('"""doc"""\nVERSION = "0.1.0"\n')
        assert rc.main(["stamp-dev", "--run", "7",
                        "--config", str(config)]) == 0
        assert config.read_text() == '"""doc"""\nVERSION = "0.1.0.dev7"\n'
        assert capsys.readouterr().out == "0.1.0.dev7\n"
