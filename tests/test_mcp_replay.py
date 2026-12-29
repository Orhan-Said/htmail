"""The record of confirmed rounds, and where its key comes from."""
import pytest

# Before anything from the mcp extra, anyio included: without the extra
# these tests skip instead of failing to import.
pytest.importorskip("mcp")

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.request_state import RequestStateBoundary

from htmail.mcp_server import replay
from htmail.mcp_server.replay import (
    MAYBE_DELIVERED,
    SENDING,
    SENT,
    SpentRounds,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestSpentRounds:
    def test_a_fresh_round_is_claimed(self):
        assert SpentRounds(clock=Clock()).claim("k") is None

    def test_a_claimed_round_is_held_while_sending(self):
        clock = Clock()
        rounds = SpentRounds(clock=clock)
        rounds.claim("k")
        clock.now += 3
        assert rounds.claim("k") == (SENDING, 3)

    def test_a_sent_round_says_so_and_when(self):
        clock = Clock()
        rounds = SpentRounds(clock=clock)
        rounds.claim("k")
        rounds.settle("k", SENT)
        clock.now += 42
        assert rounds.claim("k") == (SENT, 42)

    def test_a_maybe_delivered_round_says_so(self):
        rounds = SpentRounds(clock=Clock())
        rounds.claim("k")
        rounds.settle("k", MAYBE_DELIVERED)
        assert rounds.claim("k") == (MAYBE_DELIVERED, 0)

    def test_a_definite_failure_releases_the_round(self):
        rounds = SpentRounds(clock=Clock())
        rounds.claim("k")
        rounds.settle("k", None)
        assert rounds.claim("k") is None

    def test_a_round_is_forgotten_after_the_ttl(self):
        clock = Clock()
        rounds = SpentRounds(ttl=60, clock=clock)
        rounds.claim("k")
        rounds.settle("k", SENT)
        clock.now += 61
        assert rounds.claim("k") is None

    def test_settling_an_expired_round_does_not_bring_it_back(self):
        clock = Clock()
        rounds = SpentRounds(ttl=60, clock=clock)
        rounds.claim("k")
        clock.now += 61
        rounds.claim("other")          # sweeps the expired round
        rounds.settle("k", SENT)
        assert rounds.claim("k") is None

    def test_rounds_are_independent(self):
        rounds = SpentRounds(clock=Clock())
        rounds.claim("a")
        assert rounds.claim("b") is None


class Ctx:
    def __init__(self, method, params):
        self.method, self.params = method, params


def through_middleware(method, params):
    async def run():
        async def inner(ctx):
            return replay.round_key()
        return await replay.keep_sealed_state(Ctx(method, params), inner)
    return anyio.run(run)


class TestRoundKey:
    def test_the_key_is_the_sealed_token_hashed(self):
        import hashlib
        expected = hashlib.sha256(b"v1.sealed").hexdigest()
        assert through_middleware(
            "tools/call", {"requestState": "v1.sealed"}) == expected

    def test_different_tokens_give_different_keys(self):
        assert through_middleware("tools/call", {"requestState": "a"}) \
            != through_middleware("tools/call", {"requestState": "b"})

    def test_no_state_means_no_key(self):
        assert through_middleware("tools/call", {"name": "x"}) is None

    def test_other_methods_are_ignored(self):
        assert through_middleware(
            "prompts/get", {"requestState": "v1.sealed"}) is None

    def test_the_key_does_not_outlive_the_call(self):
        through_middleware("tools/call", {"requestState": "v1.sealed"})
        assert replay.round_key() is None


class TestInstall:
    def test_it_sits_just_outside_the_sdk_boundary(self):
        server = MCPServer("t")
        replay.install(server)
        chain = server.middleware
        index = chain.index(replay.keep_sealed_state)
        assert isinstance(chain[index + 1], RequestStateBoundary)

    def test_without_the_boundary_it_refuses_to_start(self):
        server = MCPServer("t")
        server.middleware[:] = [m for m in server.middleware
                                if not isinstance(m, RequestStateBoundary)]
        with pytest.raises(RuntimeError, match="refusing to start"):
            replay.install(server)
