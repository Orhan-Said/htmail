"""Helpers shared by the test_hardening_*.py modules.

The client fixture they use comes from conftest.py, which defines the same
one the original single file carried.
"""
import re


def token_of(client):
    body = client.get("/").get_data(as_text=True)
    return re.search(r'HTMAIL_TOKEN = "([^"]+)"', body).group(1)


def a_doc(**over):
    base = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": "Hello"}]},
            "footer": {"blocks": []}}
    return {**base, **over}
