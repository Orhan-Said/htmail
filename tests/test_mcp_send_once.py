"""One yes, one email, on clients that resume a call (2026-07-28 and later).

Such a client gets the question with a sealed request state and resumes by
sending that state back with the user's answer. These tests drive the round
trip by hand, so a resume can be replayed, altered or raced.
"""
# The fixtures imported from test_mcp_server are what the tests' arguments
# resolve to, so pyflakes sees each argument as redefining the import.
# ruff: noqa: F811
import pytest

# Before anything from the mcp extra, anyio included: without the extra
# these tests skip instead of failing to import.
pytest.importorskip("mcp")

import anyio
import mcp.types as mcp_types
from mcp import Client

from htmail.mail import sender as sender_module
from htmail.mcp_server import server as server_module
from tests.test_mcp_server import (  # noqa: F401  fixtures
    SEND_ARGS,
    Asker,
    account,
    error_text,
    outbox,
    payload,
)

YES = mcp_types.ElicitResult(action="accept", content={"send": True})


def ask(session, args):
    """Start a call and return its question round."""
    async def run():
        first = await session.call_tool("send_email", args,
                                        allow_input_required=True)
        assert isinstance(first, mcp_types.InputRequiredResult)
        return first
    return run()


async def resume(session, args, first, answers=None):
    answers = answers or {key: YES for key in first.input_requests}
    return await session.call_tool(
        "send_email", args, input_responses=answers,
        request_state=first.request_state, allow_input_required=True)


def session_run(body):
    async def run():
        async with Client(server_module.create_server(),
                          elicitation_callback=Asker()) as client:
            return await body(client.session)
    return anyio.run(run)


@pytest.fixture
def args(account):
    return {"account_id": account["id"], **SEND_ARGS}


class TestOneYesOneEmail:
    def test_the_first_resume_sends(self, args, outbox):
        async def body(session):
            return await resume(session, args, await ask(session, args))
        assert payload(session_run(body))["sent"] is True
        assert len(outbox) == 1

    def test_a_replayed_resume_sends_nothing_more(self, args, outbox):
        async def body(session):
            first = await ask(session, args)
            return (await resume(session, args, first),
                    await resume(session, args, first))
        sent, replay = session_run(body)
        assert payload(sent)["sent"] is True
        assert "already sent this email" in error_text(replay)
        assert len(outbox) == 1

    def test_an_extra_answer_key_does_not_make_it_a_new_round(
            self, args, outbox):
        async def body(session):
            first = await ask(session, args)
            padded = {**{k: YES for k in first.input_requests},
                      "extra:bogus": YES}
            return (await resume(session, args, first),
                    await resume(session, args, first, padded))
        sent, replay = session_run(body)
        assert payload(sent)["sent"] is True
        assert replay.is_error
        assert len(outbox) == 1

    def test_concurrent_replays_send_once(self, args, outbox):
        async def body(session):
            first = await ask(session, args)
            results = []

            async def one():
                results.append(await resume(session, args, first))

            async with anyio.create_task_group() as group:
                for _ in range(3):
                    group.start_soon(one)
            return results
        results = session_run(body)
        assert sum(not r.is_error for r in results) == 1
        assert len(outbox) == 1


class TestSeparateConfirmations:
    def test_two_separate_yeses_to_the_same_email_send_two(
            self, args, outbox):
        # The decoded state is the same for both; the sealed token is not.
        async def body(session):
            one = await resume(session, args, await ask(session, args))
            two = await resume(session, args, await ask(session, args))
            return one, two
        one, two = session_run(body)
        assert payload(one)["sent"] is True
        assert payload(two)["sent"] is True
        assert len(outbox) == 2


class Failing:
    def __init__(self, error):
        self.error, self.attempts = error, 0

    def send(self, account, password, msg):
        self.attempts += 1
        raise self.error


class TestAfterAFailure:
    def test_a_definite_failure_leaves_the_yes_standing(
            self, args, monkeypatch):
        failing = Failing(OSError("connection refused"))
        monkeypatch.setattr(server_module, "TRANSPORT", failing)

        async def body(session):
            first = await ask(session, args)
            return (await resume(session, args, first),
                    await resume(session, args, first))
        one, two = session_run(body)
        assert "Could not reach" in error_text(one)
        # Tried again, and the error is the real one, not "already sent".
        assert "Could not reach" in error_text(two)
        assert "already" not in error_text(two)
        assert failing.attempts == 2

    def test_a_retry_after_a_definite_failure_can_still_send(
            self, args, monkeypatch, outbox):
        working = server_module.TRANSPORT
        monkeypatch.setattr(server_module, "TRANSPORT",
                            Failing(OSError("connection refused")))

        async def body(session):
            first = await ask(session, args)
            await resume(session, args, first)
            server_module.TRANSPORT = working
            return await resume(session, args, first)
        assert payload(session_run(body))["sent"] is True
        assert len(outbox) == 1

    def test_a_maybe_delivered_round_is_not_sent_again(
            self, args, monkeypatch):
        failing = Failing(sender_module._DeliveryUnknown(OSError("reset")))
        monkeypatch.setattr(server_module, "TRANSPORT", failing)

        async def body(session):
            first = await ask(session, args)
            return (await resume(session, args, first),
                    await resume(session, args, first))
        one, two = session_run(body)
        assert "may already have been delivered" in error_text(one)
        text = error_text(two)
        assert "may already have been delivered" in text
        assert "Ask the user before sending it again" in text
        assert failing.attempts == 1


class TestWithoutTheSealedToken:
    def test_a_resume_that_skipped_the_middleware_sends_nothing(
            self, args, outbox, monkeypatch):
        from htmail.mcp_server import replay
        monkeypatch.setattr(replay, "round_key", lambda: None)

        async def body(session):
            return await resume(session, args, await ask(session, args))
        assert "cannot be checked against replay" in error_text(
            session_run(body))
        assert outbox == []
