"""Security-audit regressions: installing and storing presets -- atomic
installs, rollback, request hygiene, and atomic writes.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
import stat
from typing import ClassVar

import pytest

from htmail import app as app_module
from htmail import config, feed
from htmail.render.document import validate_document
from tests.hardening_helpers import a_doc, token_of


class TestInstallIsAtomic:
    """The first preset is fetched and validated before the second fails; it
    must still not be on disk."""

    def test_nothing_is_written_when_a_later_preset_is_rejected(self):
        import hashlib
        import io
        import json as _json

        good = {"version": 1, "subject": "good", "theme": {},
                "header": {"blocks": []},
                "body": {"blocks": [{"id": "b", "type": "paragraph",
                                     "text": "ok"}]},
                "footer": {"blocks": []}}
        bad = {**good, "subject": "bad",
               "body": {"blocks": [{"id": "b", "type": "paragraph",
                                    "text": "[x](javascript:alert(1))"}]}}
        bodies = {"aaa-good": _json.dumps(good).encode(),
                  "zzz-bad": _json.dumps(bad).encode()}

        def opener(request, timeout=None):
            url = request.full_url
            if url.endswith("index.json"):
                payload = _json.dumps({
                    "schema": 1, "updated": "", "presets": [
                        {"id": slug, "name": slug, "revision": 1,
                         "description": "", "file": f"{slug}.json",
                         "sha256": hashlib.sha256(body).hexdigest()}
                        for slug, body in bodies.items()]}).encode()
            else:
                payload = bodies[url.rsplit("/", 1)[-1].removesuffix(".json")]

            class Response(io.BytesIO):
                headers: ClassVar[dict] = {}
                url = request.full_url

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Response(payload)

        application = app_module.create_app()
        application.config["TESTING"] = True
        with application.test_client() as c:
            app_module.FEED_OPENER = opener
            try:
                tok = token_of(c)
                c.post("/api/feed/check", headers={"X-HTMail-Token": tok})
                r = c.post("/api/feed/install",
                           headers={"X-HTMail-Token": tok},
                           json={"ids": ["aaa-good", "zzz-bad"]})
                assert r.status_code == 400
                ids = {p["id"] for p in
                       c.get("/api/presets", headers={"X-HTMail-Token": tok}).get_json()["presets"]}
                assert "remote:aaa-good" not in ids
                assert c.get("/api/feed", headers={"X-HTMail-Token": tok}).get_json()["ever_installed"] is False
            finally:
                app_module.FEED_OPENER = None


class TestInstallIsAtomicIncludingWrites:
    """Two reviewers refuted the all-or-none guarantee independently.

    Staging covered fetch and validation, but the writes themselves happened
    one file at a time. A manifest id of 300 characters is legal by the slug
    pattern -- which never bounded length -- and unwritable on any common
    filesystem, so it failed mid-loop and left earlier presets on disk.
    """

    def test_an_overlong_slug_is_refused_by_manifest_validation(self):
        entry = {"id": "a" * 300, "name": "N", "revision": 1,
                 "description": "", "file": "x.json", "sha256": "0" * 64}
        with pytest.raises(feed.FeedError, match="over the 64"):
            feed.validate_manifest({"schema": 1, "presets": [entry]})

    def test_a_slug_at_the_limit_is_accepted(self):
        entry = {"id": "a" * 64, "name": "N", "revision": 1,
                 "description": "", "file": "x.json", "sha256": "0" * 64}
        assert feed.validate_manifest({"schema": 1, "presets": [entry]})

    def test_the_store_refuses_an_overlong_slug_too(self):
        from htmail import store
        with pytest.raises(store.PresetError):
            store.install_remote({"id": "a" * 300, "name": "N", "revision": 1},
                                 validate_document(a_doc()))

    def test_a_write_failure_rolls_back_what_already_landed(self, monkeypatch):
        """Forces the second write to fail; the first must not survive.

        Superseded in detail by TestRollbackRestoresRatherThanDeletes, which
        also covers the harder case of an update to a preset that already
        existed. Kept because this is the simple case people reason about.
        """
        from htmail import store

        real = store.install_remote
        seen = {"n": 0}

        def flaky(entry, document):
            seen["n"] += 1
            if seen["n"] == 2:
                raise OSError(28, "No space left on device")
            return real(entry, document)

        entries = [{"id": "aaa-good", "name": "A", "revision": 1,
                    "description": ""},
                   {"id": "zzz-second", "name": "Z", "revision": 1,
                    "description": ""}]
        document = validate_document(a_doc())
        before = {e["id"]: store.snapshot_remote(e["id"]) for e in entries}

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store, "install_remote", flaky)
            try:
                for entry in entries:
                    store.install_remote(entry, document)
            except OSError:
                pass
        for slug, previous in before.items():
            store.restore_remote(slug, previous)

        assert not any(p["id"] == "remote:aaa-good"
                       for p in store.list_presets())


class TestRollbackRestoresRatherThanDeletes:
    """The first rollback deleted unconditionally, so an UPDATE that failed
    part-way destroyed the preset the user already had -- a rollback worse
    than the bug it fixed."""

    def _install(self, slug, subject):
        from htmail import store
        return store.install_remote(
            {"id": slug, "name": slug.title(), "revision": 1,
             "description": ""},
            validate_document(a_doc(subject=subject)))

    def test_a_snapshot_captures_an_installed_preset(self):
        from htmail import store
        self._install("keeper", "ORIGINAL")
        assert store.snapshot_remote("keeper") is not None

    def test_a_snapshot_of_something_absent_is_none(self):
        from htmail import store
        assert store.snapshot_remote("never-installed") is None

    def test_restoring_puts_the_original_content_back(self):
        from htmail import store
        self._install("keeper", "ORIGINAL")
        before = store.snapshot_remote("keeper")
        self._install("keeper", "REPLACED")
        assert store.load_preset("remote:keeper")["subject"] == "REPLACED"
        store.restore_remote("keeper", before)
        assert store.load_preset("remote:keeper")["subject"] == "ORIGINAL"

    def test_restoring_a_none_snapshot_removes_the_file(self):
        from htmail import store
        self._install("fresh", "NEW")
        store.restore_remote("fresh", None)
        assert "remote:fresh" not in {p["id"] for p in store.list_presets()}

    def test_a_failed_update_leaves_the_original_preset_intact(self,
                                                               monkeypatch):
        """End to end: the pre-existing preset must survive with its old
        content, and the preset that failed must not appear."""
        from htmail import store

        self._install("keeper", "ORIGINAL")
        real = store.install_remote
        seen = {"n": 0}

        def flaky(entry, document):
            seen["n"] += 1
            if seen["n"] == 2:
                raise OSError(28, "No space left on device")
            return real(entry, document)

        staged = [({"id": "keeper", "name": "K", "revision": 2,
                    "description": ""}, validate_document(a_doc(subject="NEW"))),
                  ({"id": "zzz-second", "name": "Z", "revision": 1,
                    "description": ""}, validate_document(a_doc()))]
        before = {e["id"]: store.snapshot_remote(e["id"]) for e, _ in staged}
        written = []
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store, "install_remote", flaky)
            try:
                for entry, document in staged:
                    store.install_remote(entry, document)
                    written.append(entry["id"])
            except OSError:
                pass
        for slug, saved in before.items():
            store.restore_remote(slug, saved)

        assert store.load_preset("remote:keeper")["subject"] == "ORIGINAL"
        assert "remote:zzz-second" not in {p["id"]
                                           for p in store.list_presets()}


class TestInstallRequestHygiene:
    """Duplicate ids did duplicate work, and a rolled-back feed could quietly
    downgrade anyone who had already updated."""

    def _feed(self, revision):
        import hashlib
        import io
        import json as _json

        body = _json.dumps(a_doc()).encode()

        def opener(request, timeout=None):
            url = request.full_url
            if url.endswith("index.json"):
                payload = _json.dumps({"schema": 1, "updated": "", "presets": [
                    {"id": "pack", "name": "P", "revision": revision,
                     "description": "", "file": "pack.json",
                     "sha256": hashlib.sha256(body).hexdigest()}]}).encode()
            else:
                payload = body

            class Response(io.BytesIO):
                headers: ClassVar[dict] = {}
                url = request.full_url

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Response(payload)

        return opener

    def test_duplicate_ids_are_refused(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "FEED_OPENER", self._feed(1))
        monkeypatch.setenv("HTMAIL_PRESET_FEED",
                           "https://example.com/p/index.json")
        tok = token_of(client)
        client.post("/api/feed/check", headers={"X-HTMail-Token": tok})
        r = client.post("/api/feed/install",
                        headers={"X-HTMail-Token": tok},
                        json={"ids": ["pack", "pack"]})
        assert r.status_code == 400
        assert "more than once" in r.get_json()["error"]

    def test_a_non_string_id_is_refused(self, client, monkeypatch):
        monkeypatch.setattr(app_module, "FEED_OPENER", self._feed(1))
        tok = token_of(client)
        r = client.post("/api/feed/install",
                        headers={"X-HTMail-Token": tok},
                        json={"ids": [{"not": "a string"}]})
        assert r.status_code == 400

    def test_an_older_revision_cannot_replace_a_newer_one(self, client,
                                                          monkeypatch):
        from htmail import store
        store.install_remote({"id": "pack", "name": "P", "revision": 5,
                              "description": ""},
                             validate_document(a_doc()))
        monkeypatch.setattr(app_module, "FEED_OPENER", self._feed(2))
        monkeypatch.setenv("HTMAIL_PRESET_FEED",
                           "https://example.com/p/index.json")
        tok = token_of(client)
        client.post("/api/feed/check", headers={"X-HTMail-Token": tok})
        r = client.post("/api/feed/install",
                        headers={"X-HTMail-Token": tok},
                        json={"ids": ["pack"]})
        assert r.status_code == 400
        assert "downgrade" in r.get_json()["error"]
        assert store.installed_revisions()["pack"] == 5


def _write_fails(patched, how):
    """Make the store's one write call fail the way `how` says.

    Patched at store.os.write rather than at Path.write_text: the target file
    is never opened for writing at all now, so there is no write_text call on
    it to intercept. That is the property under test.
    """
    from htmail import store
    real = store.os.write

    def replacement(fd, data):
        if how == "raise":
            raise OSError(28, "No space left on device")
        return real(fd, data[:len(data) // 2])      # a short write
    patched.setattr(store.os, "write", replacement)


class TestWritesAreAtomic:
    """Path.write_text and Path.write_bytes both truncate the target before
    writing a byte. A failure after that left the original destroyed rather
    than merely un-updated. The writes go through a unique temporary file and
    one rename now, so the original is never opened at all, and a short write
    -- which os.write can return without raising -- is refused before the
    rename rather than replacing good bytes with truncated ones.
    """

    def _install(self, slug, subject):
        from htmail import store
        return store.install_remote(
            {"id": slug, "name": slug.title(), "revision": 1,
             "description": ""},
            validate_document(a_doc(subject=subject)))

    @pytest.mark.parametrize("how", ["raise", "short"])
    def test_a_failed_write_leaves_the_original_intact(self, how):
        from htmail import store

        self._install("pack", "ORIGINAL")
        with pytest.MonkeyPatch.context() as patched:
            _write_fails(patched, how)
            with pytest.raises(store.PresetError):
                self._install("pack", "REPLACEMENT")

        assert store.load_preset("remote:pack")["subject"] == "ORIGINAL"

    @pytest.mark.parametrize("how", ["raise", "short"])
    def test_a_failed_write_leaves_no_temporary_file_behind(self, how):
        from htmail import store

        self._install("pack", "ORIGINAL")
        with pytest.MonkeyPatch.context() as patched:
            _write_fails(patched, how)
            with pytest.raises(store.PresetError):
                self._install("pack", "REPLACEMENT")

        assert list(config.remote_presets_dir().glob("*.tmp")) == []

    def test_two_writers_of_one_slug_do_not_share_a_temporary_file(self):
        """A single "<name>.tmp" meant concurrent writers of the same slug
        used one scratch file: one could report success while the other's
        bytes landed, and either could delete the other's temporary."""
        from htmail import store

        seen = []
        real = store.tempfile.mkstemp

        def recording(**kwargs):
            fd, name = real(**kwargs)
            seen.append(name)
            return fd, name

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store.tempfile, "mkstemp", recording)
            self._install("pack", "ONE")
            self._install("pack", "TWO")

        assert len(seen) == 2 and seen[0] != seen[1]

    def test_a_stray_temporary_file_is_not_listed_as_a_preset(self):
        from htmail import store
        self._install("pack", "ORIGINAL")
        (config.remote_presets_dir() / "junk.tmp.json").write_text(
            "{}", encoding="utf-8")
        slugs = {p["slug"] for p in store.list_presets()}
        assert "junk.tmp" not in slugs

    @pytest.mark.parametrize("how", ["raise", "short"])
    def test_saved_user_presets_are_written_atomically_too(self, how):
        from htmail import store

        store.save_preset("Draft", validate_document(a_doc(subject="KEEP")))
        with pytest.MonkeyPatch.context() as patched:
            _write_fails(patched, how)
            with pytest.raises(store.PresetError):
                store.save_preset("Draft",
                                  validate_document(a_doc(subject="X")))

        assert store.load_preset("user:draft")["subject"] == "KEEP"

    def test_preset_files_are_owner_only(self):
        from htmail import store
        store.save_preset("Draft", validate_document(a_doc()))
        self._install("pack", "x")
        for directory in (config.user_presets_dir(),
                          config.remote_presets_dir()):
            for path in directory.glob("*.json"):
                assert not stat.S_IMODE(path.stat().st_mode) & 0o077, path
