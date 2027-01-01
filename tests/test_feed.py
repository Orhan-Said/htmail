"""The preset feed, treated as hostile input throughout.

No test opens a socket: a fake opener stands in for urllib.
"""
import hashlib
import io
import json
import os
import threading

import pytest

from htmail import feed


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_for(body, headers=None, error=None):
    """Returns a callable shaped like urllib's opener.open."""
    calls = []

    def open_it(request, timeout=None):
        calls.append((request.full_url, dict(request.headers), timeout))
        if error:
            raise error
        payload = body(request.full_url) if callable(body) else body
        return FakeResponse(payload, headers)

    open_it.calls = calls
    return open_it


ANY_DIGEST = "0" * 64


def manifest(**over):
    base = {
        "schema": 1,
        "updated": "2026-08-20",
        "presets": [
            {"id": "newsletter", "name": "Newsletter", "revision": 2,
             "description": "Sections split by dividers.",
             "file": "newsletter.json", "sha256": ANY_DIGEST},
        ],
    }
    return {**base, **over}


def as_bytes(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


class TestTransport:
    def test_fetches_the_manifest(self):
        opener = opener_for(as_bytes(manifest()))
        result = feed.fetch_manifest("https://example.com/p/index.json",
                                     opener=opener)
        assert result["presets"][0]["id"] == "newsletter"

    def test_sends_a_versioned_user_agent(self):
        opener = opener_for(as_bytes(manifest()))
        feed.fetch_manifest("https://example.com/p/index.json", opener=opener)
        headers = opener.calls[0][1]
        agent = headers.get("User-agent") or headers.get("User-Agent")
        assert agent.startswith("htmail/")

    def test_applies_a_timeout(self):
        opener = opener_for(as_bytes(manifest()))
        feed.fetch_manifest("https://example.com/p/index.json", opener=opener)
        assert opener.calls[0][2] == feed.TIMEOUT

    def test_refuses_plain_http(self):
        with pytest.raises(feed.FeedError, match="https"):
            feed.fetch_manifest("http://example.com/p/index.json",
                                opener=opener_for(b"{}"))

    def test_refuses_a_non_https_scheme(self):
        with pytest.raises(feed.FeedError, match="https"):
            feed.fetch_manifest("file:///etc/passwd", opener=opener_for(b"{}"))

    def test_network_failure_is_reported_readably(self):
        import urllib.error
        opener = opener_for(b"", error=urllib.error.URLError("offline"))
        with pytest.raises(feed.FeedError, match="could not reach"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener)

    def test_http_error_names_the_status(self):
        import urllib.error
        err = urllib.error.HTTPError("https://e.com", 404, "Not Found", {},
                                     None)
        with pytest.raises(feed.FeedError, match="404"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener_for(b"", error=err))

    def test_oversized_body_is_refused_even_without_content_length(self):
        opener = opener_for(b"x" * (feed.MANIFEST_MAX + 10))
        with pytest.raises(feed.FeedError, match="larger than"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener)

    def test_a_lying_content_length_does_not_get_a_free_pass(self):
        """Declared size is checked, but so is what actually arrives."""
        opener = opener_for(b"x" * (feed.MANIFEST_MAX + 10),
                            headers={"Content-Length": "10"})
        with pytest.raises(feed.FeedError, match="larger than"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener)

    def test_declared_oversize_is_refused_before_reading(self):
        opener = opener_for(b"{}",
                            headers={"Content-Length": str(feed.MANIFEST_MAX + 1)})
        with pytest.raises(feed.FeedError, match="over the"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener)

    def test_deeply_nested_json_is_reported_not_raised(self):
        """A feed controls the bytes; 256 KiB of brackets is 128,000 levels,
        which crashed json.loads with RecursionError."""
        depth = feed.MANIFEST_MAX // 2 - 1
        body = b"[" * depth + b"]" * depth
        with pytest.raises(feed.FeedError, match="nested"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener_for(body))

    def test_malformed_json_is_reported(self):
        with pytest.raises(feed.FeedError, match="not valid JSON"):
            feed.fetch_manifest("https://example.com/p/index.json",
                                opener=opener_for(b"{not json"))


class TestManifestValidation:
    def test_unknown_schema_rejected(self):
        with pytest.raises(feed.FeedError, match="schema"):
            feed.validate_manifest(manifest(schema=99))

    def test_missing_presets_list_rejected(self):
        with pytest.raises(feed.FeedError, match="presets"):
            feed.validate_manifest({"schema": 1})

    @pytest.mark.parametrize("bad_id", [
        "../../etc/passwd", "a/b", "UPPER", "has space", "", "..",
        "with.dot", "trailing-",
    ])
    def test_ids_that_could_traverse_are_rejected(self, bad_id):
        m = manifest()
        m["presets"][0]["id"] = bad_id
        with pytest.raises(feed.FeedError, match="valid preset id"):
            feed.validate_manifest(m)

    @pytest.mark.parametrize("bad_file", [
        "../escape.json", "sub/dir.json", ".hidden", "a\\b.json",
    ])
    def test_filenames_that_could_traverse_are_rejected(self, bad_file):
        m = manifest()
        m["presets"][0]["file"] = bad_file
        with pytest.raises(feed.FeedError, match="plain filename"):
            feed.validate_manifest(m)

    def test_duplicate_ids_rejected(self):
        m = manifest()
        m["presets"].append(dict(m["presets"][0]))
        with pytest.raises(feed.FeedError, match="twice"):
            feed.validate_manifest(m)

    @pytest.mark.parametrize("bad", [0, -1, "2", 2.5, True, None])
    def test_revision_must_be_a_positive_integer(self, bad):
        m = manifest()
        m["presets"][0]["revision"] = bad
        with pytest.raises(feed.FeedError, match="revision"):
            feed.validate_manifest(m)

    def test_name_is_required(self):
        m = manifest()
        m["presets"][0]["name"] = "  "
        with pytest.raises(feed.FeedError, match="name"):
            feed.validate_manifest(m)

    def test_bad_digest_rejected(self):
        m = manifest()
        m["presets"][0]["sha256"] = "nothex"
        with pytest.raises(feed.FeedError, match="sha-256"):
            feed.validate_manifest(m)

    def test_a_missing_digest_is_rejected(self):
        """Mandatory: an entry with no digest is a file nothing can be
        checked against, and the failure would be silent."""
        m = manifest()
        del m["presets"][0]["sha256"]
        with pytest.raises(feed.FeedError, match="required"):
            feed.validate_manifest(m)

    @pytest.mark.parametrize("empty", [None, "", "   "])
    def test_an_empty_digest_is_rejected(self, empty):
        m = manifest()
        m["presets"][0]["sha256"] = empty
        with pytest.raises(feed.FeedError, match="required"):
            feed.validate_manifest(m)

    def test_a_digest_of_the_wrong_length_is_rejected(self):
        m = manifest()
        m["presets"][0]["sha256"] = "abc123"
        with pytest.raises(feed.FeedError, match="sha-256"):
            feed.validate_manifest(m)

    def test_digests_are_normalised_to_lowercase(self):
        m = manifest()
        m["presets"][0]["sha256"] = "A" * 64
        assert feed.validate_manifest(m)["presets"][0]["sha256"] == "a" * 64

    def test_a_very_long_name_or_description_is_cut(self):
        """The whole manifest may be 256 KB, and one entry could be most of
        it. The page searches and draws this text at every start."""
        m = manifest()
        m["presets"][0] |= {"name": "Easter: " + "n" * 90_000,
                            "description": "d" * 90_000}
        entry = feed.validate_manifest(m)["presets"][0]
        assert entry["name"] == "Easter: " + "n" * 192
        assert entry["description"] == "d" * 1000

    def test_file_defaults_to_the_id(self):
        m = manifest()
        del m["presets"][0]["file"]
        assert feed.validate_manifest(m)["presets"][0]["file"] == \
            "newsletter.json"


class TestPresetDownload:
    def entry(self, body=b"{}", **over):
        """The digest matches `body` unless a test overrides it."""
        return {"id": "newsletter", "name": "Newsletter", "revision": 2,
                "description": "", "file": "newsletter.json",
                "sha256": hashlib.sha256(body).hexdigest(), **over}

    def test_resolves_the_file_relative_to_the_manifest(self):
        opener = opener_for(b"{}")
        feed.fetch_preset(self.entry(),
                          "https://example.com/htmail/presets/index.json",
                          opener=opener)
        assert opener.calls[0][0] == \
            "https://example.com/htmail/presets/newsletter.json"

    def test_returns_the_parsed_document(self):
        body = as_bytes({"version": 1, "subject": "Hi"})
        result = feed.fetch_preset(self.entry(body),
                                   "https://e.com/p/index.json",
                                   opener=opener_for(body))
        assert result["subject"] == "Hi"

    def test_verification_is_not_optional(self):
        """Every download is checked, with no path that skips it."""
        body = as_bytes({"version": 1})
        entry = self.entry(body)
        entry["sha256"] = "f" * 64
        with pytest.raises(feed.FeedError, match="integrity"):
            feed.fetch_preset(entry, "https://e.com/p/index.json",
                              opener=opener_for(body))

    def test_integrity_check_passes_for_a_matching_digest(self):
        body = as_bytes({"version": 1})
        result = feed.fetch_preset(self.entry(body),
                                   "https://e.com/p/index.json",
                                   opener=opener_for(body))
        assert result == {"version": 1}

    def test_a_single_flipped_byte_is_caught(self):
        body = as_bytes({"version": 1, "subject": "Hello"})
        tampered = body.replace(b"Hello", b"Hellp")
        with pytest.raises(feed.FeedError, match="integrity"):
            feed.fetch_preset(self.entry(body), "https://e.com/p/index.json",
                              opener=opener_for(tampered))

    def test_integrity_check_fails_for_a_tampered_file(self):
        with pytest.raises(feed.FeedError, match="integrity"):
            feed.fetch_preset(self.entry(b"original"),
                              "https://e.com/p/index.json",
                              opener=opener_for(b"tampered"))

    def test_oversized_preset_is_refused_before_the_digest_is_checked(self):
        opener = opener_for(b"x" * (feed.PRESET_MAX + 1))
        with pytest.raises(feed.FeedError, match="larger than"):
            feed.fetch_preset(self.entry(), "https://e.com/p/index.json",
                              opener=opener)


class TestPending:
    def m(self, *entries):
        return {"schema": 1, "updated": "", "presets": list(entries)}

    def e(self, slug, revision):
        return {"id": slug, "name": slug.title(), "description": "",
                "revision": revision, "file": f"{slug}.json", "sha256": None}

    def test_nothing_pending_when_revisions_match(self):
        assert feed.pending(self.m(self.e("newsletter", 1)),
                            {"newsletter": 1}) == []

    def test_a_higher_revision_is_an_update(self):
        result = feed.pending(self.m(self.e("newsletter", 3)),
                              {"newsletter": 1})
        assert len(result) == 1
        assert result[0]["kind"] == "update"
        assert result[0]["installed_revision"] == 1

    def test_an_unknown_preset_is_new(self):
        result = feed.pending(self.m(self.e("black-friday", 1)), {})
        assert result[0]["kind"] == "new"
        assert result[0]["installed_revision"] is None

    def test_a_lower_revision_is_ignored(self):
        """A rolled-back feed must not downgrade what is installed."""
        assert feed.pending(self.m(self.e("newsletter", 1)),
                            {"newsletter": 5}) == []

    def test_mixed_manifest_splits_correctly(self):
        result = feed.pending(
            self.m(self.e("newsletter", 2), self.e("black-friday", 1),
                   self.e("intro", 1)),
            {"newsletter": 1, "intro": 1})
        kinds = {r["id"]: r["kind"] for r in result}
        assert kinds == {"newsletter": "update", "black-friday": "new"}


class TestCache:
    def test_defaults_when_absent(self):
        cache = feed.read_cache()
        assert cache["last_checked"] == 0
        assert cache["ever_installed"] is False
        assert cache["auto_check"] is True

    def test_round_trips(self):
        feed.write_cache(last_checked=123, ever_installed=True)
        cache = feed.read_cache()
        assert cache["last_checked"] == 123
        assert cache["ever_installed"] is True

    def test_a_write_that_fails_leaves_the_old_one_whole(self, monkeypatch):
        """Read half-written it is taken for a missing one, and that has the
        automatic check on."""
        feed.write_cache(auto_check=False, last_checked=5)

        def full(*_):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(os, "replace", full)
        with pytest.raises(OSError, match="No space left"):
            feed.write_cache(last_checked=6)
        cache = feed.read_cache()
        assert (cache["auto_check"], cache["last_checked"]) == (False, 5)

    def test_a_check_in_progress_does_not_undo_the_switch(self, monkeypatch):
        read, reading, go_on = (feed.read_cache, threading.Event(),
                                threading.Event())

        def slow():
            cache = read()
            if threading.current_thread().name == "check":
                reading.set()
                go_on.wait(5)
            return cache
        monkeypatch.setattr(feed, "read_cache", slow)
        check = threading.Thread(
            name="check", target=lambda: feed.write_cache(last_checked=5))
        switch = threading.Thread(
            target=lambda: feed.write_cache(auto_check=False))
        check.start()
        assert reading.wait(5)
        switch.start()
        switch.join(0.3)
        go_on.set()
        check.join(5)
        switch.join(5)
        cache = read()
        assert (cache["auto_check"], cache["last_checked"]) == (False, 5)

    def test_corrupt_cache_falls_back_to_defaults(self):
        from htmail import config
        config.feed_cache_path().write_text("{not json", encoding="utf-8")
        assert feed.read_cache()["last_checked"] == 0


class TestAutoCheck:
    def test_never_checks_before_the_user_has_installed_anything(self):
        """A fresh install makes no network request at all."""
        cache = feed.read_cache()
        assert feed.should_auto_check(cache, now=10 ** 9) is False

    def test_checks_once_the_user_has_opted_in_and_the_interval_passed(self):
        feed.write_cache(ever_installed=True, last_checked=0)
        assert feed.should_auto_check(feed.read_cache(),
                                      now=feed.CHECK_INTERVAL + 1) is True

    def test_does_not_check_again_inside_the_interval(self):
        feed.write_cache(ever_installed=True, last_checked=1000)
        assert feed.should_auto_check(feed.read_cache(), now=1001) is False

    def test_respects_the_off_switch(self):
        feed.write_cache(ever_installed=True, last_checked=0,
                         auto_check=False)
        assert feed.should_auto_check(feed.read_cache(),
                                      now=10 ** 9) is False


class TestPresetDocument:
    """The gate between a downloaded preset and the disk. The pack itself is
    checked in test_feed_pack.py."""

    @staticmethod
    def raw(**body_block):
        block = {"id": "b1", **(body_block
                                or {"type": "paragraph", "text": "Hi"})}
        return {"name": "N", "description": "D", "revision": 3,
                "version": 1, "subject": "S", "theme": {},
                "header": {"blocks": []}, "body": {"blocks": [block]},
                "footer": {"blocks": []}}

    def test_drops_the_feed_fields(self):
        document = feed.preset_document(self.raw())
        assert not {"name", "description", "revision"} & set(document)
        assert document["subject"] == "S"

    def test_leaves_the_input_alone(self):
        raw = self.raw()
        feed.preset_document(raw)
        assert (raw["name"], raw["revision"]) == ("N", 3)

    def test_refuses_a_javascript_link(self):
        from htmail.render.document import DocumentError
        with pytest.raises(DocumentError, match="javascript"):
            feed.preset_document(self.raw(type="button", label="Go",
                                          href="javascript:alert(1)"))

    def test_refuses_a_document_that_is_not_one(self):
        from htmail.render.document import DocumentError
        with pytest.raises(DocumentError):
            feed.preset_document({"name": "N", "revision": 1})
