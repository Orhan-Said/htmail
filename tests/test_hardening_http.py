"""Security-audit regressions: the HTTP boundary -- Host and Origin checks,
response headers, authentication, and clean refusals instead of 500s.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
from typing import ClassVar

import pytest

from htmail.render.document import DocumentError, validate_document
from tests.hardening_helpers import a_doc, token_of


class TestDNSRebinding:
    """A rebound page is same-origin and can read anything unchecked --
    including GET /, which carries the session token."""

    FOREIGN: ClassVar[dict] = {"Host": "evil.example.com"}

    @pytest.mark.parametrize("path", [
        "/", "/api/accounts", "/api/presets", "/api/feed",
        "/api/presets/builtin:newsletter",
    ])
    def test_every_get_refuses_a_foreign_host(self, client, path):
        assert client.get(path, headers=self.FOREIGN).status_code == 403

    def test_the_token_cannot_be_read_from_a_foreign_host(self, client):
        body = client.get("/", headers=self.FOREIGN).get_data(as_text=True)
        assert "HTMAIL_TOKEN" not in body

    def test_a_guarded_post_refuses_a_foreign_host(self, client):
        r = client.post("/api/render",
                        headers={**self.FOREIGN,
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 403

    @pytest.mark.parametrize("host", [
        "127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost",
    ])
    def test_localhost_still_works(self, client, host):
        assert client.get("/", headers={"Host": host}).status_code == 200


class TestOriginParsing:
    def test_userinfo_cannot_disguise_a_foreign_origin(self, client):
        """"http://127.0.0.1@evil.test" splits naively into a host that looks
        allowed; urlsplit reads the real host."""
        r = client.post("/api/render",
                        headers={"Origin": "http://127.0.0.1@evil.test",
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 403

    def test_a_real_foreign_origin_is_refused(self, client):
        r = client.post("/api/render",
                        headers={"Origin": "https://evil.test",
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 403


class TestResponseHardening:
    def test_the_ui_cannot_be_framed(self, client):
        """It can send mail, so framing it is a clickjacking vector."""
        headers = client.get("/").headers
        assert headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]

    def test_a_content_security_policy_is_present(self, client):
        csp = client.get("/").headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "form-action 'none'" in csp

    def test_referrer_and_sniffing_headers(self, client):
        headers = client.get("/").headers
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["X-Content-Type-Options"] == "nosniff"


class TestNoUnhandledFiveHundreds:
    """Every one of these used to escape as an unhandled exception."""

    def account(self, client):
        return client.post("/api/accounts",
                           headers={"X-HTMail-Token": token_of(client)},
                           json={"label": "l", "host": "h", "port": 587,
                                 "user": "u", "from_addr": "me@e.com",
                                 "display_name": "", "use_starttls": True}
                           ).get_json()["account"]

    @pytest.mark.parametrize("field", ["to", "subject", "cc", "reply_to"])
    def test_crlf_in_a_header_is_a_clean_400(self, client, field):
        account = self.account(client)
        r = client.post("/api/message/details",
                        headers={"X-HTMail-Token": token_of(client)},
                        json={"document": a_doc(),
                              "account_id": account["id"],
                              "options": {"to": "you@e.com", "subject": "Hi",
                                          field: "x\r\nBcc: evil@example.com"}})
        assert r.status_code == 400

    @pytest.mark.parametrize("body", [[1, 2, 3], "a string", 42, None])
    def test_a_non_object_json_body_is_a_clean_400(self, client, body):
        r = client.post("/api/render",
                        headers={"X-HTMail-Token": token_of(client)},
                        json=body)
        assert r.status_code == 400

    def test_a_falsy_zone_is_rejected_not_silently_emptied(self):
        for bad in (0, "", []):
            with pytest.raises(DocumentError):
                validate_document(a_doc(header=bad))


class TestHostParsingForms:
    """Host is parsed with urlsplit. rsplit(":", 1) turned the bracketed IPv6
    literal "[::1]" into "[:" and refused a legitimate localhost request."""

    @pytest.mark.parametrize("host", [
        "127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost",
        "LOCALHOST", "LocalHost:8000", "[::1]:8000", "[::1]",
    ])
    def test_localhost_spellings_are_accepted(self, client, host):
        assert client.get("/", headers={"Host": host}).status_code == 200

    @pytest.mark.parametrize("host", [
        "evil.example.com", "127.0.0.1.evil.com", "localhost.evil.com",
        "evil.com:8000", "0.0.0.0", "127.1", "2130706433", "0177.0.0.1",
    ])
    def test_everything_else_is_refused(self, client, host):
        assert client.get("/", headers={"Host": host}).status_code == 403


class TestOriginSpellings:
    @pytest.mark.parametrize("origin", [
        "http://evil.test", "http://127.0.0.1@evil.test",
        "http://127.0.0.1.evil.test", "http://localhost.evil.test",
        "https://evil.test", "null", "http://[::1]@evil.test",
        "http://evil.test#127.0.0.1", "http://user:pass@evil.test",
        "http://127.0.0.1evil.test",
    ])
    def test_foreign_origins_refused(self, client, origin):
        r = client.post("/api/render",
                        headers={"Origin": origin,
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 403

    @pytest.mark.parametrize("origin", [
        "http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1",
        "http://LOCALHOST:8000", "http://[::1]:8000",
    ])
    def test_local_origins_accepted(self, client, origin):
        r = client.post("/api/render",
                        headers={"Origin": origin,
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 200


class TestBackslashOrigin:
    """Python's urlsplit and the WHATWG parser disagree about backslashes and
    pick different hosts."""

    @pytest.mark.parametrize("origin", [
        "http://127.0.0.1\\@evil.test",
        "http://127.0.0.1\\.evil.test",
        "http:\\\\127.0.0.1",
        "http://localhost\\@evil.test",
    ])
    def test_a_backslash_origin_is_refused(self, client, origin):
        r = client.post("/api/render",
                        headers={"Origin": origin,
                                 "X-HTMail-Token": token_of(client)},
                        json={"document": a_doc()})
        assert r.status_code == 403


class TestTheApiRequiresAuthentication:
    """Reads were unauthenticated, so any process able to reach 127.0.0.1 --
    including one belonging to another account on a shared machine -- could
    list the user's accounts and read their drafts, then harvest the token
    from the page and send mail with the stored password."""

    @pytest.mark.parametrize("path", [
        "/api/accounts", "/api/presets", "/api/feed",
        "/api/presets/builtin:newsletter",
    ])
    def test_a_read_without_the_token_is_refused(self, client, path):
        assert client.get(path).status_code == 403

    @pytest.mark.parametrize("path", [
        "/api/accounts", "/api/presets", "/api/feed",
    ])
    def test_a_read_with_the_token_succeeds(self, client, path):
        r = client.get(path,
                       headers={"X-HTMail-Token": token_of(client)})
        assert r.status_code == 200

    def test_a_wrong_token_is_refused(self, client):
        r = client.get("/api/accounts",
                       headers={"X-HTMail-Token": "not-the-token"})
        assert r.status_code == 403

    def test_the_page_itself_stays_open(self, client):
        """It is what delivers the token to the browser."""
        assert client.get("/").status_code == 200

    def test_no_account_data_leaks_in_the_refusal(self, client):
        client.post("/api/accounts",
                    headers={"X-HTMail-Token": token_of(client)},
                    json={"label": "secret-label", "host": "smtp.private.example",
                          "port": 587, "user": "u", "from_addr": "me@e.com",
                          "display_name": "", "use_starttls": True})
        body = client.get("/api/accounts").get_data(as_text=True)
        assert "secret-label" not in body
        assert "smtp.private.example" not in body
