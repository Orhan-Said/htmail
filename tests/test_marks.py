"""Favorites and tags, kept in one file beside the presets.

A preset file cannot hold them: htmail 0.1.0 refuses one with a field it
does not know, and may share the data directory.
"""
import json
import os
import subprocess
import sys

import pytest

from htmail import config, marks
from htmail.mail import data_lock
from tests.paths import REPO_ROOT

CARD = ("remote", "easter-nest")


def on_disk():
    return json.loads(config.preset_marks_path().read_text("utf-8"))


def shown(source, slug):
    return marks.of(marks.read(), source, slug)


def copies():
    return sorted(p.name for p in config.data_dir().glob("*damaged*"))


class TestWhatIsKept:
    def test_nothing_until_something_is_marked(self):
        assert marks.read() == {}
        assert shown(*CARD) == {"favorite": False, "own_tags": [],
                                "tags": None}
        assert not config.preset_marks_path().exists()

    def test_a_favorite(self):
        marks.set_favorite(*CARD, True)
        assert shown(*CARD)["favorite"] is True
        marks.set_favorite(*CARD, False)
        assert shown(*CARD)["favorite"] is False
        assert on_disk() == {"presets": {}}

    def test_the_persons_own_tags(self):
        assert marks.change_own_tags(*CARD, add=["Clients", "Q1"]) == [
            "Clients", "Q1"]
        assert marks.change_own_tags(*CARD, add=["q1", "Ailə"],
                                     remove=["clients"]) == ["Q1", "Ailə"]
        assert shown(*CARD)["own_tags"] == ["Q1", "Ailə"]

    def test_tags_from_the_feed(self):
        marks.record_tags({"easter-nest": ["greeting", "light"],
                           "easter-lamb": ["kids"]})
        assert shown(*CARD)["tags"] == ["greeting", "light"]
        assert shown("remote", "easter-lamb")["tags"] == ["kids"]

    def test_each_change_leaves_the_others(self):
        marks.set_favorite(*CARD, True)
        marks.change_own_tags(*CARD, add=["Clients"])
        marks.record_tags({"easter-nest": ["kids"]})
        assert on_disk() == {"presets": {"catalogue:easter-nest": {
            "favorite": True, "own_tags": ["Clients"], "tags": ["kids"]}}}

    def test_built_in_and_downloaded_are_one_preset(self):
        marks.set_favorite("builtin", "newsletter", True)
        assert shown("remote", "newsletter")["favorite"] is True

    def test_the_persons_own_preset_is_another(self):
        marks.set_favorite("builtin", "newsletter", True)
        assert shown("user", "newsletter")["favorite"] is False
        marks.change_own_tags("user", "newsletter", add=["Mine"])
        assert shown("builtin", "newsletter")["own_tags"] == []

    def test_forgetting_one(self):
        marks.set_favorite("user", "note", True)
        marks.set_favorite("remote", "note", True)
        marks.forget("user", "note")
        assert on_disk() == {
            "presets": {"catalogue:note": {"favorite": True}}}

    def test_a_refused_tag_changes_nothing(self):
        marks.change_own_tags(*CARD, add=["Q1"])
        with pytest.raises(ValueError, match="at most 40 characters"):
            marks.change_own_tags(*CARD, add=["x" * 41], remove=["Q1"])
        assert shown(*CARD)["own_tags"] == ["Q1"]


class TestTheFile:
    @pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
    def test_only_its_owner_can_read_it(self):
        marks.set_favorite(*CARD, True)
        assert config.preset_marks_path().stat().st_mode & 0o777 == 0o600

    def test_any_language_is_stored_as_written(self):
        marks.change_own_tags(*CARD, add=["Novruz şənliyi"])
        assert "Novruz şənliyi" in \
            config.preset_marks_path().read_text("utf-8")

    def test_changing_nothing_writes_nothing(self):
        marks.set_favorite(*CARD, True)
        before = config.preset_marks_path().stat().st_ino
        marks.set_favorite(*CARD, True)
        marks.forget("user", "nobody")
        marks.record_tags({})
        assert config.preset_marks_path().stat().st_ino == before

    def test_what_a_newer_htmail_added_survives(self):
        config.preset_marks_path().write_text(json.dumps({
            "colors": 2, "presets": {
                "catalogue:easter-nest": {"favorite": True, "note": "ask Ana"},
                "shared:x": {"favorite": True}}}))
        marks.set_favorite(*CARD, False)
        assert on_disk() == {"colors": 2, "presets": {
            "catalogue:easter-nest": {"note": "ask Ana"},
            "shared:x": {"favorite": True}}}
        assert copies() == []

    def test_two_processes_writing_at_once_lose_nothing(self):
        script = ("import sys\nfrom htmail import marks\n"
                  "for n in range(15):\n"
                  "    marks.set_favorite('remote', f'{sys.argv[1]}-{n}', "
                  "True)\n")
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        running = [subprocess.Popen([sys.executable, "-c", script, name],
                                    env=env) for name in ("a", "b", "c")]
        assert [p.wait(timeout=60) for p in running] == [0, 0, 0]
        assert len(on_disk()["presets"]) == 45

    def test_a_busy_directory_is_said_plainly(self, monkeypatch):
        def held(timeout):
            raise data_lock.LockTimeout("busy")
        monkeypatch.setattr(data_lock.DATA_LOCK, "held", held)
        with pytest.raises(data_lock.DataBusy, match="is busy in another"):
            marks.set_favorite(*CARD, True)


class TestADamagedFile:
    @pytest.mark.parametrize("contents", [
        b"", b"{", b"\xff\xfe\x00", b"[]", b"null", b'{"presets": []}',
        b'{"presets": 4}', b"[" * 100_000])
    def test_it_reads_as_empty_and_is_reported(self, contents):
        config.preset_marks_path().write_bytes(contents)
        assert marks.read() == {}
        assert "could not be read" in marks.problem()
        assert config.preset_marks_path().read_bytes() == contents
        assert copies() == []

    def test_the_next_change_keeps_a_copy_first(self):
        config.preset_marks_path().write_bytes(b'{"presets": {"cata')
        marks.set_favorite(*CARD, True)
        kept = config.data_dir() / "preset_marks.damaged-1.json"
        assert kept.read_bytes() == b'{"presets": {"cata'
        assert on_disk() == {
            "presets": {"catalogue:easter-nest": {"favorite": True}}}
        assert marks.problem() is None

    def test_a_second_copy_does_not_replace_the_first(self):
        for contents in (b"one", b"two"):
            config.preset_marks_path().write_bytes(contents)
            marks.set_favorite("remote", contents.decode(), True)
        assert [(config.data_dir() / name).read_bytes()
                for name in copies()] == [b"one", b"two"]

    def test_one_bad_entry_does_not_lose_the_rest(self):
        config.preset_marks_path().write_text(json.dumps({"presets": {
            "catalogue:a": {"favorite": True, "own_tags": "Q1"},
            "catalogue:b": ["favorite"],
            "catalogue:c": {"favorite": "yes", "own_tags": ["Q1", 5]}}}))
        assert shown("remote", "a")["favorite"] is True
        assert shown("remote", "b")["favorite"] is False
        assert shown("remote", "c") == {"favorite": False,
                                        "own_tags": ["Q1"], "tags": None}
        marks.set_favorite("remote", "d", True)
        assert copies() == ["preset_marks.damaged-1.json"]
        assert on_disk() == {"presets": {
            "catalogue:a": {"favorite": True},
            "catalogue:c": {"own_tags": ["Q1"]},
            "catalogue:d": {"favorite": True}}}

    def test_a_favorite_that_is_a_list_is_damage(self):
        config.preset_marks_path().write_text(json.dumps({"presets": {
            "catalogue:a": {"favorite": ["yes"], "own_tags": ["Q1"]}}}))
        assert shown("remote", "a")["favorite"] is False
        assert "could not be read" in marks.problem()
        marks.set_favorite("remote", "b", True)
        assert copies() == ["preset_marks.damaged-1.json"]
        assert on_disk()["presets"]["catalogue:a"] == {"own_tags": ["Q1"]}

    def test_half_a_character_does_not_block_every_change(self):
        """A lone surrogate is legal in JSON and cannot be saved as UTF-8."""
        config.preset_marks_path().write_bytes(
            b'{"presets": {"catalogue:a": {"own_tags": ["Q1", "x\\ud800"]}}}')
        assert shown("remote", "a")["own_tags"] == ["Q1", "x?"]
        assert "could not be read" in marks.problem()
        marks.set_favorite(*CARD, True)
        assert copies() == ["preset_marks.damaged-1.json"]
        assert on_disk() == {"presets": {
            "catalogue:a": {"own_tags": ["Q1", "x?"]},
            "catalogue:easter-nest": {"favorite": True}}}
        assert marks.problem() is None

    def test_no_copy_no_change(self, monkeypatch):
        config.preset_marks_path().write_bytes(b"precious")

        def full(*_):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(marks, "_keep_copy", full)
        with pytest.raises(marks.MarksError, match="No space left"):
            marks.set_favorite(*CARD, True)
        assert config.preset_marks_path().read_bytes() == b"precious"

    @pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0,
                        reason="needs a file its owner cannot read")
    def test_one_that_cannot_be_opened_is_never_replaced(self):
        marks.set_favorite(*CARD, True)
        path = config.preset_marks_path()
        path.chmod(0o000)
        try:
            assert marks.read() == {}
            assert "could not be read" in marks.problem()
            with pytest.raises(marks.MarksError):
                marks.set_favorite("remote", "other", True)
        finally:
            path.chmod(0o600)
        assert on_disk() == {
            "presets": {"catalogue:easter-nest": {"favorite": True}}}
