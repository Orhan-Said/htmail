from typing import ClassVar

import pytest

from htmail import app as app_module
from htmail.mail.message import envelope


@pytest.fixture
def client():
    application = app_module.create_app()
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


def headers():
    return {"Origin": "http://127.0.0.1:8000",
            "X-HTMail-Token": app_module.SESSION_TOKEN}


def a_doc(subject="Hi"):
    return {"version": 1, "subject": subject, "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": "Hello"}]},
            "footer": {"blocks": []}}


def make_account(client, **over):
    payload = {"label": "l", "host": "h", "port": 587, "user": "u",
               "from_addr": "me@e.com", "display_name": "",
               "use_starttls": True, **over}
    return client.post("/api/accounts", json=payload,
                       headers=headers()).get_json()["account"]


class TestGuards:
    def test_post_without_token_is_rejected(self, client):
        r = client.post("/api/render", json={"document": a_doc()},
                        headers={"Origin": "http://127.0.0.1:8000"})
        assert r.status_code == 403

    def test_post_with_foreign_origin_is_rejected(self, client):
        r = client.post("/api/render", json={"document": a_doc()},
                        headers={"Origin": "https://evil.example",
                                 "X-HTMail-Token": app_module.SESSION_TOKEN})
        assert r.status_code == 403

    def test_get_needs_no_token(self, client):
        assert client.get("/api/presets", headers=headers()).status_code == 200


class TestRender:
    def test_returns_html(self, client):
        r = client.post("/api/render", json={"document": a_doc()},
                        headers=headers())
        assert r.status_code == 200
        assert r.get_json()["html"].startswith("<!DOCTYPE html>")

    def test_returns_text(self, client):
        r = client.post("/api/render/text", json={"document": a_doc()},
                        headers=headers())
        assert "Hello" in r.get_json()["text"]

    def test_invalid_document_returns_400_with_the_path(self, client):
        bad = a_doc()
        bad["body"]["blocks"][0]["type"] = "nope"
        r = client.post("/api/render", json={"document": bad},
                        headers=headers())
        assert r.status_code == 400
        assert r.get_json()["path"] == "body.blocks[0].type"


class TestPresets:
    def test_listing_includes_the_nineteen_builtins(self, client):
        entries = client.get("/api/presets", headers=headers()).get_json()["presets"]
        assert len([e for e in entries if e["source"] == "builtin"]) == 19

    def test_loading_a_builtin(self, client):
        r = client.get("/api/presets/builtin:newsletter", headers=headers())
        assert r.status_code == 200
        assert r.get_json()["document"]["version"] == 1

    def test_unknown_preset_is_404(self, client):
        assert client.get("/api/presets/user:nope", headers=headers()).status_code == 404

    def test_malformed_id_is_400(self, client):
        assert client.get("/api/presets/nonsense", headers=headers()).status_code == 400

    def test_save_then_delete(self, client):
        r = client.post("/api/presets",
                        json={"name": "Mine", "document": a_doc()},
                        headers=headers())
        assert r.status_code == 200
        assert r.get_json()["preset"]["id"] == "user:mine"
        assert client.delete("/api/presets/user:mine",
                             headers=headers()).status_code == 200

    def test_deleting_a_builtin_is_400(self, client):
        r = client.delete("/api/presets/builtin:newsletter", headers=headers())
        assert r.status_code == 400


class TestAccounts:
    def test_create_and_list(self, client):
        make_account(client)
        listed = client.get("/api/accounts", headers=headers()).get_json()
        assert len(listed["accounts"]) == 1
        assert listed["storage_mode"] in ("keyring", "file")

    def test_the_provider_picker_is_offered_zoho(self, client):
        providers = client.get("/api/accounts",
                               headers=headers()).get_json()["providers"]
        assert providers["zoho"]["host"] == "smtp.zoho.com"
        assert providers["zoho-domain"]["host"] == "smtppro.zoho.com"

    def test_password_is_never_returned(self, client):
        created = make_account(client, password="hunter2")
        listed = client.get("/api/accounts", headers=headers()).get_data(as_text=True)
        assert "hunter2" not in listed
        assert created["id"]

    def test_invalid_account_is_400(self, client):
        r = client.post("/api/accounts",
                        json={"label": "l", "host": "h", "port": 0,
                              "user": "u", "from_addr": "me@e.com"},
                        headers=headers())
        assert r.status_code == 400


class TestSendOutcome:
    """What the page is told when the server takes the message for only some
    recipients, or may have taken it despite an error."""

    def _send(self, client, monkeypatch, transport):
        monkeypatch.setattr(app_module, "TRANSPORT", transport)
        account = make_account(client, password="pw")
        return client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com, gone@e.com", "subject": "Hi"}})

    def test_refused_recipients_come_back_with_the_send(
            self, client, monkeypatch):
        class Partial:
            def send(self, account, password, msg):
                return {"gone@e.com": (550, b"no such user")}

        r = self._send(client, monkeypatch, Partial())
        assert r.status_code == 200
        assert r.get_json()["refused"] == ["gone@e.com (550 no such user)"]

    def test_a_full_send_refuses_no_one(self, client, monkeypatch):
        class Fine:
            def send(self, account, password, msg):
                return None

        r = self._send(client, monkeypatch, Fine())
        assert r.get_json()["refused"] == []

    def test_a_maybe_delivered_failure_says_so(self, client, monkeypatch):
        from htmail.mail import sender as sender_module

        class Dropped:
            def send(self, account, password, msg):
                raise sender_module._DeliveryUnknown(OSError("reset"))

        r = self._send(client, monkeypatch, Dropped())
        assert r.status_code == 502
        body = r.get_json()
        assert body["maybe_delivered"] is True
        assert "may already have been delivered" in body["error"]

    def test_a_maybe_delivered_failure_names_the_sent_message_id(
            self, client, monkeypatch):
        from htmail.mail import sender as sender_module
        seen = []

        class Dropped:
            def send(self, account, password, msg):
                seen.append(msg)
                raise sender_module._DeliveryUnknown(OSError("reset"))

        r = self._send(client, monkeypatch, Dropped())
        body = r.get_json()
        assert body["message_id"] == str(seen[0]["Message-ID"])
        assert body["message_from"] == seen[0]["From"].addresses[0].addr_spec
        assert body["message_account"]

    def test_a_resend_under_that_id_keeps_it(self, client, monkeypatch):
        from htmail.mail import sender as sender_module
        seen = []

        class DropsOnce:
            def send(self, account, password, msg):
                seen.append(msg)
                if len(seen) == 1:
                    raise sender_module._DeliveryUnknown(OSError("reset"))

        monkeypatch.setattr(app_module, "TRANSPORT", DropsOnce())
        account = make_account(client, password="pw")
        request = {"document": a_doc(), "account_id": account["id"],
                   "options": {"to": "you@e.com", "subject": "Hi"}}
        body = client.post("/api/send", headers=headers(),
                           json=request).get_json()
        request["options"] = {**request["options"],
                              "message_id": body["message_id"],
                              "message_from": body["message_from"],
                              "message_account": body["message_account"]}
        r = client.post("/api/send", headers=headers(), json=request)
        assert r.status_code == 200
        assert str(seen[1]["Message-ID"]) == str(seen[0]["Message-ID"])

    def test_a_definite_failure_carries_no_message_id(
            self, client, monkeypatch):
        class Refused:
            def send(self, account, password, msg):
                raise OSError("connection refused")

        body = self._send(client, monkeypatch, Refused()).get_json()
        assert body["maybe_delivered"] is False
        assert "message_id" not in body


class TestSend:
    def test_send_uses_the_injected_transport(self, client, monkeypatch):
        sent = []

        class Fake:
            def send(self, account, password, msg):
                sent.append(msg)

            def check(self, account, password):
                pass

        monkeypatch.setattr(app_module, "TRANSPORT", Fake())
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "you@e.com", "subject": "Hi"},
        })
        assert r.status_code == 200, r.get_json()
        assert len(sent) == 1

    def _capture(self, monkeypatch):
        sent = []

        class Fake:
            def send(self, account, password, msg):
                sent.append(msg)

            def check(self, account, password):
                pass

        monkeypatch.setattr(app_module, "TRANSPORT", Fake())
        return sent

    def test_details_and_send_agree_on_the_message(self, client, monkeypatch):
        """The id details reports is the id that goes out, and the bytes
        match apart from the Date stamped at send time."""
        from htmail.mail.message import wire_bytes
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        payload = {"document": a_doc(), "account_id": account["id"],
                   "options": {"to": "you@e.com", "subject": "Hi",
                               "bcc": "b@e.com"}}
        details = client.post("/api/message/details", headers=headers(),
                              json=payload).get_json()
        assert details["message_from"] == "me@e.com"
        assert details["message_account"] == account["id"]
        payload["options"]["message_id"] = details["message_id"]
        payload["options"]["message_from"] = details["message_from"]
        payload["options"]["message_account"] = details["message_account"]
        r = client.post("/api/send", headers=headers(), json=payload)
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["message_id"] == details["message_id"]
        msg = sent[0]
        assert msg["Message-ID"] == details["message_id"]
        assert r.get_json()["size"] == details["size"]
        msg.replace_header("Date", details["headers"]["Date"])
        assert len(wire_bytes(msg)) == details["size"]
        assert details["recipients"] == ["you@e.com", "b@e.com"]

    def test_an_id_minted_for_another_address_is_not_reused(
            self, client, monkeypatch):
        """The client's account list can be stale: an edit from another tab
        kept the domain, so the domain check passed and the id reviewed for
        one mailbox went out from another."""
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw", from_addr="old@e.com")
        payload = {"document": a_doc(), "account_id": account["id"],
                   "options": {"to": "you@e.com"}}
        details = client.post("/api/message/details", headers=headers(),
                              json=payload).get_json()
        make_account(client, id=account["id"], revision=account["revision"],
                     from_addr="new@e.com")
        payload["options"].update(message_id=details["message_id"],
                                  message_from=details["message_from"],
                                  message_account=details["message_account"])
        r = client.post("/api/send", headers=headers(), json=payload)
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != details["message_id"]
        assert r.get_json()["message_id"] == sent[0]["Message-ID"]

    def test_an_id_minted_for_another_account_at_the_same_address_is_not_reused(
            self, client, monkeypatch):
        """Two accounts can share a From address -- the same mailbox through
        two providers. Matching the address alone let an id reviewed for
        one go out through the other."""
        sent = self._capture(monkeypatch)
        first = make_account(client, password="pw", host="smtp.one.test")
        second = make_account(client, password="pw", host="smtp.two.test")
        payload = {"document": a_doc(), "account_id": first["id"],
                   "options": {"to": "you@e.com"}}
        details = client.post("/api/message/details", headers=headers(),
                              json=payload).get_json()
        payload["account_id"] = second["id"]
        payload["options"].update(message_id=details["message_id"],
                                  message_from=details["message_from"],
                                  message_account=details["message_account"])
        r = client.post("/api/send", headers=headers(), json=payload)
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != details["message_id"]

    def test_an_id_without_the_account_it_was_minted_for_is_not_reused(
            self, client, monkeypatch):
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com", "message_id": "<x@e.com>",
                        "message_from": "me@e.com"}})
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != "<x@e.com>"

    def test_an_id_without_the_address_it_was_minted_for_is_not_reused(
            self, client, monkeypatch):
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com", "message_id": "<x@e.com>"}})
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != "<x@e.com>"

    def test_an_id_it_never_made_is_not_reused_whatever_it_claims(
            self, client, monkeypatch):
        """message_from and message_account come from the caller, so naming
        the right ones proved nothing about where an id came from."""
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com", "message_id": "<forged@e.com>",
                        "message_from": "me@e.com",
                        "message_account": account["id"]}})
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != "<forged@e.com>"

    def test_another_accounts_id_is_not_reused_under_this_ones_name(
            self, client, monkeypatch):
        sent = self._capture(monkeypatch)
        first = make_account(client, password="pw", host="smtp.one.test")
        second = make_account(client, password="pw", host="smtp.two.test")
        payload = {"document": a_doc(), "account_id": first["id"],
                   "options": {"to": "you@e.com"}}
        details = client.post("/api/message/details", headers=headers(),
                              json=payload).get_json()
        payload["account_id"] = second["id"]
        payload["options"].update(message_id=details["message_id"],
                                  message_from="me@e.com",
                                  message_account=second["id"])
        r = client.post("/api/send", headers=headers(), json=payload)
        assert r.status_code == 200, r.get_json()
        assert sent[0]["Message-ID"] != details["message_id"]

    def test_saving_under_an_unknown_id_is_refused(self, client):
        r = client.post("/api/accounts", headers=headers(), json={
            "id": "not0a0real0id", "revision": 1, "label": "X", "host": "smtp.e.com",
            "port": 587, "user": "me", "from_addr": "me@e.com"})
        assert r.status_code == 404
        assert "not found" in r.get_json()["error"]

    def test_send_reports_the_message_id_it_minted(self, client, monkeypatch):
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com", "subject": "Hi"}})
        assert r.get_json()["message_id"] == sent[0]["Message-ID"]
        assert sent[0]["Message-ID"].endswith("@e.com>")

    def test_send_without_recipient_is_400(self, client):
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": ""},
        })
        assert r.status_code == 400

    def test_a_semicolon_list_sends_nothing(self, client, monkeypatch):
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "a@x.com; b@x.com", "subject": "Hi"},
        })
        assert r.status_code == 400
        assert "separate addresses with commas" in r.get_json()["error"]
        assert sent == []

    @pytest.mark.parametrize("reply_to", [
        "a@x.com; b@x.com", "Team: a@x.com; b@x.com", ":),?=a@["])
    def test_an_unclear_reply_to_sends_nothing(
            self, client, monkeypatch, reply_to):
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "a@x.com", "reply_to": reply_to},
        })
        assert r.status_code == 400
        assert r.get_json()["error"].startswith("reply-to: ")
        assert sent == []

    def test_nobody_in_a_comment_gets_the_message(self, client, monkeypatch):
        """The \\) ends no comment, so bob is part of one, and once got
        the message."""
        sent = self._capture(monkeypatch)
        account = make_account(client, password="pw")
        for comment, reached in (
                ("(old \\), bob (b \\())", ["ann@x.com", "jane@x.com"]),
                ("(old \\), bob@x.com (b \\())", None)):
            r = client.post("/api/send", headers=headers(), json={
                "document": a_doc(),
                "account_id": account["id"],
                "options": {"to": f"ann@x.com {comment}, jane@x.com"},
            })
            assert r.status_code == (200 if reached else 400)
            assert [envelope(msg)[1] for msg in sent] == (
                [reached] if reached else [])
            sent.clear()

    def test_send_without_a_password_is_502_with_guidance(self, client):
        account = make_account(client)
        r = client.post("/api/send", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "you@e.com", "subject": "Hi"},
        })
        assert r.status_code == 502
        assert "password" in r.get_json()["error"]

    def test_details_endpoint_reports_size_and_parts(self, client):
        account = make_account(client)
        r = client.post("/api/message/details", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "you@e.com", "subject": "Hi"},
        })
        body = r.get_json()
        assert body["size"] > 0
        assert "text/html" in body["parts"]

    def test_details_of_a_malformed_list_are_a_400(self, client):
        account = make_account(client)
        r = client.post("/api/message/details", headers=headers(), json={
            "document": a_doc(),
            "account_id": account["id"],
            "options": {"to": "a@x.com", "cc": "Doe, John <j@x.com>"},
        })
        assert r.status_code == 400
        assert r.get_json()["error"].startswith(
            "cc: 'Doe' has no email address")


def a_feed_document(subject="From the feed"):
    return {"version": 1, "subject": subject, "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": "Hello from the feed"}]},
            "footer": {"blocks": []}}


class FakeFeed:
    """Serves a manifest and presets without a socket."""

    def __init__(self, presets=None, documents=None):
        self.presets = presets if presets is not None else [
            {"id": "newsletter", "name": "Newsletter", "revision": 5,
             "description": "Updated remotely.", "file": "newsletter.json"},
            {"id": "black-friday", "name": "Black Friday", "revision": 1,
             "description": "New pack.", "file": "black-friday.json"},
        ]
        self.documents = documents or {}
        # slug -> bytes served instead of the real body, so a test can make
        # the file diverge from the digest the manifest advertises.
        self.tamper = {}
        self.requests = []

    def _body_for(self, slug):
        import json as _json
        return _json.dumps(
            self.documents.get(slug, a_feed_document())).encode()

    def __call__(self, request, timeout=None):
        import hashlib
        import io
        import json as _json
        url = request.full_url
        self.requests.append(url)
        if url.endswith("index.json"):
            # Digests are mandatory, so the manifest is built from the bodies
            # this fake will actually serve. Tests that want a mismatch set
            # `tamper` instead of hand-editing a digest.
            entries = []
            for entry in self.presets:
                slug = entry["id"]
                digest = hashlib.sha256(self._body_for(slug)).hexdigest()
                entries.append({**entry, "sha256": digest})
            body = _json.dumps({"schema": 1, "updated": "2026-08-20",
                                "presets": entries}).encode()
        else:
            slug = url.rsplit("/", 1)[-1].removesuffix(".json")
            body = self._body_for(slug)
            if slug in self.tamper:
                body = self.tamper[slug]

        class R(io.BytesIO):
            headers: ClassVar[dict] = {}

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *exc):
                return False

        return R(body)


@pytest.fixture
def fake_feed(monkeypatch):
    fake = FakeFeed()
    monkeypatch.setattr(app_module, "FEED_OPENER", fake)
    monkeypatch.setenv("HTMAIL_PRESET_FEED",
                       "https://example.com/htmail/presets/index.json")
    return fake


class TestFeed:
    def test_a_fresh_install_makes_no_request(self, client, fake_feed):
        body = client.get("/api/feed", headers=headers()).get_json()
        assert body["ever_installed"] is False
        assert body["available"] == []
        assert fake_feed.requests == []

    def test_status_reports_the_configured_url(self, client, fake_feed):
        assert client.get("/api/feed", headers=headers()).get_json()["url"].startswith("https://")

    def test_check_reports_updates_and_new_presets(self, client, fake_feed):
        body = client.post("/api/feed/check", headers=headers()).get_json()
        kinds = {e["id"]: e["kind"] for e in body["available"]}
        # newsletter ships at revision 1, the feed offers 5
        assert kinds == {"newsletter": "update", "black-friday": "new"}

    def test_check_requires_the_session_token(self, client, fake_feed):
        assert client.post("/api/feed/check").status_code == 403

    def test_install_writes_a_preset_that_shadows_the_builtin(self, client,
                                                              fake_feed):
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["newsletter"]})
        assert r.status_code == 200, r.get_json()
        ids = {p["id"] for p in client.get("/api/presets", headers=headers()).get_json()["presets"]}
        assert "remote:newsletter" in ids
        assert "builtin:newsletter" not in ids

    def test_installed_preset_is_loadable_and_rendered(self, client,
                                                       fake_feed):
        client.post("/api/feed/check", headers=headers())
        client.post("/api/feed/install", headers=headers(),
                    json={"ids": ["black-friday"]})
        doc = client.get("/api/presets/remote:black-friday", headers=headers()).get_json()
        r = client.post("/api/render", headers=headers(),
                        json={"document": doc["document"]})
        assert "Hello from the feed" in r.get_json()["html"]

    def test_install_marks_the_user_as_opted_in(self, client, fake_feed):
        client.post("/api/feed/check", headers=headers())
        client.post("/api/feed/install", headers=headers(),
                    json={"ids": ["newsletter"]})
        assert client.get("/api/feed", headers=headers()).get_json()["ever_installed"] is True

    def test_installing_clears_it_from_the_available_list(self, client,
                                                          fake_feed):
        client.post("/api/feed/check", headers=headers())
        client.post("/api/feed/install", headers=headers(),
                    json={"ids": ["newsletter", "black-friday"]})
        assert client.get("/api/feed", headers=headers()).get_json()["available"] == []

    def test_install_rejects_an_id_the_feed_does_not_offer(self, client,
                                                           fake_feed):
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["not-in-the-feed"]})
        assert r.status_code == 404

    def test_install_needs_at_least_one_id(self, client, fake_feed):
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": []})
        assert r.status_code == 400

    def test_a_malicious_preset_is_refused_by_document_validation(
            self, client, fake_feed):
        """The feed is untrusted. A javascript: link must not reach disk."""
        fake_feed.documents["black-friday"] = {
            "version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "button",
                                 "label": "Claim",
                                 "href": "javascript:alert(1)"}]},
            "footer": {"blocks": []},
        }
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["black-friday"]})
        assert r.status_code == 400
        assert "javascript" in r.get_json()["error"]
        ids = {p["id"] for p in client.get("/api/presets", headers=headers()).get_json()["presets"]}
        assert "remote:black-friday" not in ids

    def test_a_preset_with_an_unknown_block_type_is_refused(self, client,
                                                            fake_feed):
        fake_feed.documents["black-friday"] = {
            "version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "iframe",
                                 "src": "https://evil.example"}]},
            "footer": {"blocks": []},
        }
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["black-friday"]})
        assert r.status_code == 400

    def test_a_feed_error_surfaces_as_502_not_a_crash(self, client,
                                                      monkeypatch):
        import urllib.error

        def broken(request, timeout=None):
            raise urllib.error.URLError("offline")

        monkeypatch.setattr(app_module, "FEED_OPENER", broken)
        r = client.post("/api/feed/check", headers=headers())
        assert r.status_code == 502
        assert "could not reach" in r.get_json()["error"]

    def test_auto_check_can_be_switched_off(self, client, fake_feed):
        client.post("/api/feed/settings", headers=headers(),
                    json={"auto_check": False})
        assert client.get("/api/feed", headers=headers()).get_json()["auto_check"] is False

    def test_a_file_that_does_not_match_its_digest_is_not_installed(
            self, client, fake_feed):
        """The host serves something other than what the manifest advertises:
        a stale CDN edge, a partial upload, or a swapped file."""
        import json as _json
        fake_feed.tamper["black-friday"] = _json.dumps(
            {**a_feed_document(), "subject": "Swapped"}).encode()
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["black-friday"]})
        assert r.status_code == 502
        assert "integrity" in r.get_json()["error"]
        ids = {p["id"] for p in client.get("/api/presets", headers=headers()).get_json()["presets"]}
        assert "remote:black-friday" not in ids

    def test_one_bad_file_does_not_leave_a_half_finished_install(
            self, client, fake_feed):
        fake_feed.tamper["black-friday"] = b'{"version": 1}'
        client.post("/api/feed/check", headers=headers())
        r = client.post("/api/feed/install", headers=headers(),
                        json={"ids": ["black-friday", "newsletter"]})
        assert r.status_code == 502
        # newsletter came second and was never reached
        ids = {p["id"] for p in client.get("/api/presets", headers=headers()).get_json()["presets"]}
        assert "remote:newsletter" not in ids
        assert "builtin:newsletter" in ids


class TestPreviewImages:
    """The preview is a srcdoc iframe, which inherits this page's CSP. With
    img-src 'self' data: every https image in the shipped presets, and the
    default image element, rendered as a broken box."""

    def _directives(self, client):
        csp = client.get("/").headers["Content-Security-Policy"]
        return dict(d.strip().split(" ", 1) for d in csp.split(";"))

    def test_https_images_may_load(self, client):
        sources = self._directives(client)["img-src"].split()
        assert "https:" in sources

    def test_plain_http_images_still_may_not(self, client):
        sources = self._directives(client)["img-src"].split()
        assert "http:" not in sources and "*" not in sources

    def test_nothing_else_is_widened(self, client):
        directives = self._directives(client)
        assert directives["connect-src"] == "'self'"
        assert directives["default-src"] == "'self'"


class TestAccountSaveUnderALockedKeychain:
    def test_saving_with_a_password_is_json_and_reports_file(
            self, client, monkeypatch):
        from htmail.mail import accounts

        class Locked:
            def set_password(self, *args):
                raise RuntimeError("keychain locked")

            def get_password(self, *args):
                return None

            def delete_password(self, *args):
                raise RuntimeError("keychain locked")

        monkeypatch.setattr(accounts, "_keyring", Locked())
        r = client.post("/api/accounts", headers=headers(), json={
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "password": "pw"})
        assert r.status_code == 200, r.data[:200]
        body = r.get_json()
        assert body["password_storage"] == "file"
        assert accounts._get_password(body["account"]["id"]) == "pw"
        assert "keychain" in body["warning"]

    def test_plain_file_mode_carries_no_warning(self, client):
        r = client.post("/api/accounts", headers=headers(), json={
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "password": "pw"})
        assert r.get_json()["warning"] is None


class TestDetailsKeepWireOrder:
    def test_header_lines_arrive_in_the_order_they_are_sent(self, client):
        """jsonify sorts object keys, so the headers dict reached the browser
        alphabetised: Content-Type first, To last."""
        account = make_account(client)
        r = client.post("/api/message/details", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@e.com", "subject": "Hi"}})
        names = [name for name, _ in r.get_json()["header_lines"]]
        assert names[:3] == ["Date", "Message-ID", "From"]
        assert names.index("To") < names.index("Content-Type")


class TestAnAccountSavedBeforeTheAddressCheck:
    """accounts.json may hold an address the form now refuses. Details and
    send turned the parser's HeaderParseError into a 500."""

    def test_details_answers_400_not_500(self, client):
        from htmail.mail import accounts
        account = make_account(client, display_name="Me")
        records = accounts._load()
        accounts._write([{**r, "from_addr": "me@example.com."}
                         for r in records])
        r = client.post("/api/message/details", headers=headers(), json={
            "document": a_doc(), "account_id": account["id"],
            "options": {"to": "you@example.com"}})
        assert r.status_code == 400, r.data[:200]
        assert "from address" in r.get_json()["error"]
