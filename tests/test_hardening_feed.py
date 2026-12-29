"""Security-audit regressions: the preset feed -- transport, the privacy
gate, the cache, and the feed builder.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
import stat
from typing import ClassVar

import pytest

from htmail import app as app_module
from htmail import config, feed
from tests.hardening_helpers import a_doc, token_of
from tests.paths import REPO_ROOT


class TestFeedTransport:
    def test_the_opener_has_no_handler_for_anything_but_https(self):
        """build_opener installed HTTPHandler, FTPHandler, FileHandler and
        DataHandler on top of what it was given."""
        opener = feed._default_opener()
        director = opener.__self__
        names = {type(h).__name__ for h in director.handlers}
        assert "HTTPHandler" not in names
        assert "FTPHandler" not in names
        assert "FileHandler" not in names
        assert "DataHandler" not in names
        assert "HTTPSHandler" in names

    def test_a_redirect_off_https_is_refused(self):
        import urllib.error

        def redirecting(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 302, "Found",
                {"Location": "http://evil.example/index.json"}, None)

        with pytest.raises(feed.FeedError):
            feed.fetch_manifest("https://good.example/index.json",
                                opener=redirecting)

    def test_a_response_that_ended_up_off_https_is_refused(self):
        import io

        class Downgraded(io.BytesIO):
            url = "http://downgraded.example/index.json"
            headers: ClassVar[dict] = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with pytest.raises(feed.FeedError, match="not https"):
            feed.fetch_manifest(
                "https://good.example/index.json",
                opener=lambda r, timeout=None: Downgraded(b'{"schema":1}'))

    def test_an_unparseable_content_length_does_not_crash(self):
        import io

        class Weird(io.BytesIO):
            headers: ClassVar[dict] = {"Content-Length": "banana"}
            url = "https://good.example/index.json"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        body = b'{"schema":1,"updated":"","presets":[]}'
        assert feed.fetch_manifest(
            "https://good.example/index.json",
            opener=lambda r, timeout=None: Weird(body))["schema"] == 1

    def test_a_corrupt_cached_manifest_is_discarded_not_trusted(self):
        config.feed_cache_path().write_text(
            '{"manifest": {"schema": 1, "presets": [{"nonsense": true}]}}',
            encoding="utf-8")
        assert feed.read_cache()["manifest"] is None


class TestPrivacyGate:
    """The rule lived in untested JavaScript while its tested Python twin was
    dead code. The server decides now."""

    def test_a_fresh_install_is_told_not_to_check(self, client):
        assert client.get("/api/feed", headers={"X-HTMail-Token": token_of(client)}).get_json()["should_check"] is False

    def test_after_installing_the_server_permits_a_check(self, client):
        feed.write_cache(ever_installed=True, last_checked=0)
        assert client.get("/api/feed", headers={"X-HTMail-Token": token_of(client)}).get_json()["should_check"] is True

    def test_the_off_switch_is_honoured(self, client):
        feed.write_cache(ever_installed=True, last_checked=0,
                         auto_check=False)
        assert client.get("/api/feed", headers={"X-HTMail-Token": token_of(client)}).get_json()["should_check"] is False

    def test_it_does_not_re_check_inside_the_interval(self, client):
        import time
        feed.write_cache(ever_installed=True, last_checked=time.time())
        assert client.get("/api/feed", headers={"X-HTMail-Token": token_of(client)}).get_json()["should_check"] is False


class TestNoNetworkBeforeOptIn:
    def test_a_full_session_on_a_fresh_install_makes_no_request(self):
        calls = []

        def counting_opener(request, timeout=None):
            calls.append(request.full_url)
            raise AssertionError("the app must not reach the network here")

        application = app_module.create_app()
        application.config["TESTING"] = True
        with application.test_client() as c:
            app_module.FEED_OPENER = counting_opener
            try:
                tok = token_of(c)
                c.get("/")
                c.get("/api/presets", headers={"X-HTMail-Token": tok})
                c.get("/api/accounts", headers={"X-HTMail-Token": tok})
                c.get("/api/feed", headers={"X-HTMail-Token": tok})
                c.get("/api/presets/builtin:newsletter", headers={"X-HTMail-Token": tok})
                c.post("/api/render", headers={"X-HTMail-Token": tok},
                       json={"document": a_doc()})
                assert calls == []
            finally:
                app_module.FEED_OPENER = None


class TestCacheValuesAreTyped:
    """bool("false") is True, so a corrupted or hand-edited cache could turn
    every gate on."""

    def _write_cache(self, payload):
        import json
        config.feed_cache_path().write_text(json.dumps(payload),
                                            encoding="utf-8")

    @pytest.mark.parametrize("value", ["false", "true", 0, 1, "", None, []])
    def test_only_a_real_boolean_sets_ever_installed(self, value):
        self._write_cache({"ever_installed": value})
        assert feed.read_cache()["ever_installed"] is False

    @pytest.mark.parametrize("value", ["false", "true", 0, 1, None, []])
    def test_a_present_non_boolean_auto_check_fails_closed(self, value):
        """Present but not a boolean means the file is damaged. A privacy
        switch that repairs itself to "on" is the wrong default."""
        self._write_cache({"auto_check": value})
        assert feed.read_cache()["auto_check"] is False

    def test_an_absent_auto_check_keeps_the_product_default(self):
        self._write_cache({})
        assert feed.read_cache()["auto_check"] is True

    def test_real_booleans_are_honoured(self):
        self._write_cache({"ever_installed": True, "auto_check": False})
        cache = feed.read_cache()
        assert cache["ever_installed"] is True
        assert cache["auto_check"] is False

    @pytest.mark.parametrize("value", ["nonsense", None, [], True])
    def test_a_non_numeric_last_checked_falls_back_to_zero(self, value):
        self._write_cache({"last_checked": value})
        assert feed.read_cache()["last_checked"] == 0

    def test_a_corrupt_cache_cannot_authorise_a_check(self):
        self._write_cache({"ever_installed": "true", "auto_check": "true"})
        import time
        assert feed.should_auto_check(feed.read_cache(), time.time()) is False


class TestBuilderAndClientAgree:
    """The shipped generator emitted manifests its own client refused."""

    def test_the_builder_refuses_an_overlong_slug(self, tmp_path):
        import json as _json
        import subprocess
        import sys

        directory = tmp_path / "presets"
        directory.mkdir()
        (directory / ("a" * 100 + ".json")).write_text(_json.dumps({
            "name": "Long", "description": "", "version": 1, "subject": "s",
            "theme": {}, "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}), encoding="utf-8")

        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "build_feed.py"),
             str(directory)], capture_output=True, text=True, check=False)
        assert result.returncode == 1
        assert "over the 64" in result.stderr
        assert not (directory / "index.json").exists()

    def test_the_two_limits_are_the_same_number(self):
        import re as _re
        source = (REPO_ROOT / "tools" / "build_feed.py").read_text()
        builder_limit = int(_re.search(r"MAX_SLUG = (\d+)", source).group(1))
        assert builder_limit == feed.MAX_SLUG


class TestAutoCheckIsNotCoercible:
    """The read path was fixed but the settings endpoint still called bool()
    on whatever arrived."""

    @pytest.mark.parametrize("value", ["false", "true", 1, 0, None, [], {}])
    def test_the_endpoint_refuses_a_non_boolean(self, client, value):
        r = client.post("/api/feed/settings",
                        headers={"X-HTMail-Token": token_of(client)},
                        json={"auto_check": value})
        assert r.status_code == 400

    @pytest.mark.parametrize("value", [True, False])
    def test_real_booleans_are_stored(self, client, value):
        r = client.post("/api/feed/settings",
                        headers={"X-HTMail-Token": token_of(client)},
                        json={"auto_check": value})
        assert r.status_code == 200
        assert r.get_json()["auto_check"] is value

    def test_a_corrupted_value_fails_closed(self):
        import json as _json
        config.feed_cache_path().write_text(
            _json.dumps({"auto_check": "garbage"}), encoding="utf-8")
        assert feed.read_cache()["auto_check"] is False

    def test_an_absent_value_keeps_the_product_default(self):
        import json as _json
        config.feed_cache_path().write_text(_json.dumps({}), encoding="utf-8")
        assert feed.read_cache()["auto_check"] is True


class TestBuilderRefusesAnUnusablePreviousManifest:
    def test_a_non_integer_revision_stops_the_build(self, tmp_path):
        import json as _json
        import subprocess
        import sys

        directory = tmp_path / "presets"
        directory.mkdir()
        (directory / "one.json").write_text(_json.dumps({
            "name": "One", "description": "", "version": 1, "subject": "s",
            "theme": {}, "header": {"blocks": []}, "body": {"blocks": []},
            "footer": {"blocks": []}}), encoding="utf-8")
        script = str(REPO_ROOT / "tools" / "build_feed.py")
        subprocess.run([sys.executable, script, str(directory)],
                       capture_output=True, check=True)

        manifest = _json.loads((directory / "index.json").read_text())
        manifest["presets"][0]["revision"] = "abc"
        original = _json.dumps(manifest)
        (directory / "index.json").write_text(original, encoding="utf-8")

        result = subprocess.run([sys.executable, script, str(directory)],
                                capture_output=True, text=True, check=False)
        assert result.returncode == 1
        assert "positive integer" in result.stderr
        assert (directory / "index.json").read_text() == original


class TestFeedCacheIsPrivate:
    def test_the_cache_file_is_owner_only(self):
        feed.write_cache(last_checked=1)
        mode = stat.S_IMODE(config.feed_cache_path().stat().st_mode)
        assert not mode & 0o077
