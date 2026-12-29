"""One confirmed answer, one email.

On 2026-07-28 and later a client resumes a call by sending back the sealed
request state together with the user's answers. The SDK checks the seal and
the expiry, but a token that was valid once stays valid until it expires, so
a client that sends it twice -- a retry after a timeout, a bug -- would get
two emails out of one yes.

The record is keyed on the sealed token exactly as it arrived. The server
seals every round afresh, with a random nonce, so two separate confirmations
of the same email never share a key, and nothing a client adds beside the
token -- another answer, an extra key -- changes it. The SDK unseals the
token before any tool runs and hands tools only the decoded state, which is
the same for any two identical questions, so a middleware outside the SDK's
boundary keeps a copy of the token for the call.
"""
import hashlib
import threading
import time
from contextvars import ContextVar

from mcp.server.request_state import RequestStateBoundary

# Longer than the SDK's default state lifetime (600 s), after which it
# refuses the token itself, so nothing is forgotten while it could still
# be replayed.
TTL = 15 * 60

SENDING, SENT, MAYBE_DELIVERED = "sending", "sent", "maybe_delivered"

_SEALED: ContextVar[str | None] = ContextVar("htmail_sealed_state",
                                            default=None)


async def keep_sealed_state(ctx, call_next):
    """Hold the call's sealed request state for round_key() to read."""
    params = ctx.params if ctx.method == "tools/call" else None
    state = params.get("requestState") if params else None
    token = _SEALED.set(state if isinstance(state, str) else None)
    try:
        return await call_next(ctx)
    finally:
        _SEALED.reset(token)


def install(server) -> None:
    """Put keep_sealed_state just outside the SDK's request-state boundary.

    Inside it the token is already gone. Without the boundary there is
    nothing to key on, so the server refuses to start rather than run
    without replay protection.
    """
    chain = server.middleware
    for index, middleware in enumerate(chain):
        if isinstance(middleware, RequestStateBoundary):
            chain.insert(index, keep_sealed_state)
            return
    raise RuntimeError(
        "The MCP SDK's request-state boundary was not found, so a confirmed "
        "send could not be protected against replay; refusing to start.")


def round_key() -> str | None:
    """The key of the round being resumed, or None if there is none."""
    sealed = _SEALED.get()
    if sealed is None:
        return None
    return hashlib.sha256(sealed.encode("utf-8")).hexdigest()


class SpentRounds:
    """Which confirmed rounds have sent, are sending, or may have sent.

    A round is claimed before delivery, so concurrent replays cannot both
    send. A definite failure releases it: nothing went out, so the yes
    still stands for one email.
    """

    def __init__(self, ttl: float = TTL, clock=time.monotonic):
        self._ttl, self._clock = ttl, clock
        self._rounds: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def claim(self, key: str) -> tuple[str, float] | None:
        """Claim `key` for one delivery. None if it was free; otherwise
        what became of it (SENDING, SENT or MAYBE_DELIVERED) and how many
        seconds ago it was claimed."""
        now = self._clock()
        with self._lock:
            self._rounds = {k: v for k, v in self._rounds.items()
                            if now - v[1] < self._ttl}
            held = self._rounds.get(key)
            if held is not None:
                return held[0], now - held[1]
            self._rounds[key] = (SENDING, now)
            return None

    def settle(self, key: str, outcome: str | None) -> None:
        """Record how the claimed delivery ended; None releases the key."""
        with self._lock:
            if outcome is None:
                self._rounds.pop(key, None)
            elif key in self._rounds:
                self._rounds[key] = (outcome, self._rounds[key][1])
