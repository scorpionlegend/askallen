from __future__ import annotations

import asyncio
import time
from collections import deque


class RateLimiter:
    """A small in-memory sliding-window limiter.

    This is intentionally process-local. It is appropriate for a single-worker
    deployment; use a shared store such as Redis if you run several workers.
    """

    def __init__(self, limit: int, window_seconds: int) -> None:
        if limit < 1 or window_seconds < 1:
            raise ValueError("Rate limit and window must both be positive.")

        self._limit = limit
        self._window = float(window_seconds)
        self._events: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()
        self._last_cleanup = time.monotonic()

    async def hit(self, key: str) -> float | None:
        """Record a request.

        Returns None when the request is allowed, or the number of seconds to
        wait when the key has exhausted its window.
        """

        now = time.monotonic()

        async with self._lock:
            events = self._events.get(key)
            cutoff = now - self._window

            if events is not None:
                while events and events[0] <= cutoff:
                    events.popleft()

                if len(events) >= self._limit:
                    return max(0.0, self._window - (now - events[0]))

            if events is None:
                events = deque()
                self._events[key] = events

            events.append(now)

            if now - self._last_cleanup >= self._window:
                self._cleanup(now)
                self._last_cleanup = now

            return None

    def _cleanup(self, now: float) -> None:
        cutoff = now - self._window
        for key in list(self._events):
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if not events:
                del self._events[key]
