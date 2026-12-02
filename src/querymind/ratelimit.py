"""Per-visitor rate limits for the actions a stranger could repeat to cause harm or cost.

Signing in, asking, exporting, checking a key, testing a database connection and uploading each
allow a number of requests per time
window for each visitor: the signed-in account, or the visitor's address before sign-in. Counts
are kept in memory, per server process; that is enough to stop a script hammering one server, and
the per-account limits in the app database (demo questions, upload sizes) still apply on top.

Limits apply only when sign-in is on, so someone running QueryMind for themselves is never slowed
down.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request

from querymind.store import LOCAL_USER_ID


class RateLimiter:
    """At most `limit` requests in any `window_s` seconds for each key."""

    def __init__(
        self,
        limit: int,
        window_s: float,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self.max_keys = max_keys
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._hits)

    def allow(self, key: str) -> bool:
        return self.retry_after(key) == 0

    def retry_after(self, key: str) -> int:
        """0 when the request is allowed (and counted); else seconds until the next one is."""
        now = self.clock()
        with self._lock:
            hits = self._hits.pop(key, None) or deque()
            while hits and hits[0] <= now - self.window_s:
                hits.popleft()
            self._hits[key] = hits  # most recently seen last
            while len(self._hits) > self.max_keys:
                self._hits.popitem(last=False)  # forget the visitor seen longest ago
            if len(hits) >= self.limit:
                return max(1, math.ceil(hits[0] + self.window_s - now))
            hits.append(now)
            return 0


@dataclass(frozen=True)
class Limits:
    """The limiters for one server; `None` when sign-in is off (no limits)."""

    sign_in: RateLimiter
    connect: RateLimiter
    upload: RateLimiter
    suggest: RateLimiter  # "Retry" and follow-up suggestions, which call the model
    ask: RateLimiter  # questions: each runs the agent, and a streamed one has a thread of its own
    query: RateLimiter  # exports and ratings, which run SQL
    keys: RateLimiter  # key checks, which make this server call a provider with any key sent

    @classmethod
    def hosted(cls) -> Limits:
        return cls(
            sign_in=RateLimiter(20, 10 * 60),
            connect=RateLimiter(20, 10 * 60),
            upload=RateLimiter(20, 60 * 60),
            suggest=RateLimiter(30, 10 * 60),
            ask=RateLimiter(60, 10 * 60),
            query=RateLimiter(60, 10 * 60),
            keys=RateLimiter(20, 10 * 60),
        )


def visitor(request: Request, user_id: str | None = None) -> str:
    """Who to count a request against: the account, or the address before sign-in."""
    if user_id and user_id != LOCAL_USER_ID:
        return f"user:{user_id}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def check(limiter: RateLimiter | None, key: str, what: str) -> None:
    """Raise 429 when `key` has used up `limiter` (no-op without a limiter)."""
    if limiter is None:
        return
    wait = limiter.retry_after(key)
    if wait:
        minutes = max(1, math.ceil(wait / 60))
        raise HTTPException(
            429,
            f"Too many {what} from you in a short time. Try again in {minutes} "
            f"minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(wait)},
        )
