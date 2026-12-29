"""Security-audit regressions: the sender identity and the options a
message is built from.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
import pytest

from htmail.render.document import validate_document
from tests.hardening_helpers import a_doc, token_of


class TestFromHeader:
    def test_display_name_cannot_replace_the_real_address(self):
        from email.utils import getaddresses

        from htmail.mail.message import build_message
        msg = build_message(validate_document(a_doc()), {
            "from_addr": "me@real.com",
            "display_name": "Real Person <attacker@evil.com>",
            "to": "you@e.com", "cc": "", "bcc": "", "subject": "Hi",
            "reply_to": "", "in_reply_to": "", "references": []})
        addresses = [addr for _, addr in getaddresses([msg["From"]])]
        assert addresses == ["me@real.com"]
        assert "attacker@evil.com" not in addresses


class TestSenderIdentityIsBoundToTheAccount:
    """options were merged OVER the account defaults, so a request could
    claim to be from any address the user had not selected."""

    def _account(self, client):
        return client.post("/api/accounts",
                           headers={"X-HTMail-Token": token_of(client)},
                           json={"label": "real", "host": "h", "port": 587,
                                 "user": "u", "from_addr": "me@real.com",
                                 "display_name": "Me", "use_starttls": True}
                           ).get_json()["account"]

    def _details(self, client, options):
        account = self._account(client)
        return client.post("/api/message/details",
                           headers={"X-HTMail-Token": token_of(client)},
                           json={"document": a_doc(),
                                 "account_id": account["id"],
                                 "options": {"to": "you@e.com",
                                             "subject": "Hi", **options}}
                           ).get_json()

    def test_a_request_cannot_choose_its_own_from_address(self, client):
        headers = self._details(client,
                                {"from_addr": "ceo@victim.example"})["headers"]
        assert "me@real.com" in headers["From"]
        assert "victim" not in headers["From"]

    def test_a_request_cannot_choose_its_own_display_name(self, client):
        headers = self._details(client,
                                {"display_name": "The CEO"})["headers"]
        assert headers["From"] == "Me <me@real.com>"

    def test_everything_else_from_the_request_is_still_honoured(self, client):
        headers = self._details(client, {"to": "someone@else.com",
                                         "subject": "Chosen"})["headers"]
        assert headers["To"] == "someone@else.com"
        assert headers["Subject"] == "Chosen"

    def test_a_non_object_options_value_is_rejected(self, client):
        account = self._account(client)
        r = client.post("/api/message/details",
                        headers={"X-HTMail-Token": token_of(client)},
                        json={"document": a_doc(),
                              "account_id": account["id"],
                              "options": ["not", "an", "object"]})
        assert r.status_code == 400


class TestSendOptionsAreBounded:
    """Document validation caps the document's own subject, but the subject
    actually sent comes from the request options, which validation never
    sees. Nor did anything bound the address fields or the reference chain."""

    def _account(self, client):
        return client.post("/api/accounts",
                           headers={"X-HTMail-Token": token_of(client)},
                           json={"label": "l", "host": "h", "port": 587,
                                 "user": "u", "from_addr": "me@e.com",
                                 "display_name": "", "use_starttls": True}
                           ).get_json()["account"]

    def _details(self, client, **options):
        account = self._account(client)
        return client.post("/api/message/details",
                           headers={"X-HTMail-Token": token_of(client)},
                           json={"document": a_doc(),
                                 "account_id": account["id"],
                                 "options": {"to": "you@e.com",
                                             "subject": "S", **options}})

    @pytest.mark.parametrize("options,expected", [
        ({"subject": "S" * 500_000}, "subject"),
        ({"to": "a@b.com," * 60_000}, "recipient list"),
        ({"cc": "a@b.com," * 60_000}, "cc"),
        ({"bcc": "a@b.com," * 60_000}, "bcc"),
        ({"in_reply_to": "<" + "a" * 500_000 + ">"}, "message id"),
        ({"in_reply_to": "<a@b>", "references": ["<x@y>"] * 5_000},
         "reference chain"),
    ])
    def test_an_oversized_option_is_refused(self, client, options, expected):
        r = self._details(client, **options)
        assert r.status_code == 400
        assert expected in r.get_json()["error"]

    def test_references_must_be_a_list(self, client):
        r = self._details(client, in_reply_to="<a@b>", references="not a list")
        assert r.status_code == 400

    def test_an_ordinary_message_is_unaffected(self, client):
        assert self._details(client).status_code == 200

    def test_a_subject_at_the_rfc_limit_is_accepted(self, client):
        assert self._details(client, subject="S" * 998).status_code == 200
