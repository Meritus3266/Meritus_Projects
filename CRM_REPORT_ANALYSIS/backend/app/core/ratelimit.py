import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """Allows `limit` calls per `window` seconds for each key.

    Kept in memory, so it limits each server process separately. That is enough to stop
    one person from running up the AI bill by accident; a shared store is the next step
    if the API is ever run on several servers.
    """

    def __init__(self, limit: int, window: float = 60.0, clock=time.monotonic):
        self.limit = limit
        self.window = window
        self._clock = clock
        self._calls: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> float | None:
        """Record a call. Returns None if allowed, else the seconds to wait."""
        now = self._clock()
        calls = self._calls[key]
        while calls and now - calls[0] >= self.window:
            calls.popleft()
        if len(calls) >= self.limit:
            return max(self.window - (now - calls[0]), 0.0)
        calls.append(now)
        return None
