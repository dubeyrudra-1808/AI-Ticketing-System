import time
from collections import deque

MAX_KEYS = 10_000


class RateLimiter:
    """Sliding window: at most `limit` calls per key in any `window` seconds."""

    # shortcut: counts are per process, move them to MongoDB when the API runs more than one process.
    def __init__(self, limit: int, window: float):
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        """Count one call. False, and not counted, when the key is already at its limit."""
        now = time.monotonic()
        hits = self._hits.get(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        # Re-inserting keeps the dict ordered by last use, so the first key is always the one to evict.
        self._hits.pop(key, None)
        self._hits[key] = hits
        if len(self._hits) > MAX_KEYS:
            del self._hits[next(iter(self._hits))]
        return True

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def clear(self) -> None:
        self._hits.clear()
