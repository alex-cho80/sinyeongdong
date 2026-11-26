import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    """In-memory sliding-window limiter (single process; thread-safe)."""

    def __init__(self, time_fn: Callable[[], float] = time.monotonic) -> None:
        self._time = time_fn
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def _prune(self, key: str, window_s: int, now: float) -> deque[float]:
        q = self._hits.get(key)
        if q is None:
            return deque()
        while q and q[0] <= now - window_s:
            q.popleft()
        if not q:
            self._hits.pop(key, None)
        return q

    def hit(self, key: str, limit: int, window_s: int) -> bool:
        """Record a hit. True = allowed (within limit); denied hits are not recorded."""
        with self._lock:
            now = self._time()
            q = self._prune(key, window_s, now)
            if len(q) >= limit:
                return False
            q.append(now)
            self._hits[key] = q
            return True

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        """True if `limit` hits already sit in the window. Does not record."""
        with self._lock:
            return len(self._prune(key, window_s, self._time())) >= limit

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = RateLimiter()
LOGIN_LIMIT = 5
LOGIN_WINDOW_S = 15 * 60


public_limiter = RateLimiter()
PUBLIC_LIMIT = 30
PUBLIC_WINDOW_S = 60
