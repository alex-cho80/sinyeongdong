import math
import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    """In-memory sliding-window limiter (single process; thread-safe).

    Keys whose window has expired are swept when the key count exceeds ``sweep_at``
    or at least every ``sweep_every_s`` seconds, so memory stays bounded by the
    number of clients active within one window.
    """

    def __init__(
        self,
        time_fn: Callable[[], float] = time.monotonic,
        sweep_at: int = 10_000,
        sweep_every_s: float = 300.0,
    ) -> None:
        self._time = time_fn
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._windows: dict[str, int] = {}
        self._sweep_at = sweep_at
        self._sweep_every = sweep_every_s
        self._last_sweep = time_fn()

    def _prune(self, key: str, window_s: int, now: float) -> deque[float]:
        q = self._hits.get(key)
        if q is None:
            return deque()
        while q and q[0] <= now - window_s:
            q.popleft()
        if not q:
            self._hits.pop(key, None)
            self._windows.pop(key, None)
        return q

    def _maybe_sweep(self, now: float) -> None:
        if len(self._hits) <= self._sweep_at and now - self._last_sweep < self._sweep_every:
            return
        self._last_sweep = now
        for key in list(self._hits):
            self._prune(key, self._windows.get(key, 0), now)

    def hit(self, key: str, limit: int, window_s: int) -> bool:
        """Record a hit. True = allowed (within limit); denied hits are not recorded."""
        with self._lock:
            now = self._time()
            self._maybe_sweep(now)
            q = self._prune(key, window_s, now)
            if len(q) >= limit:
                return False
            q.append(now)
            self._hits[key] = q
            self._windows[key] = window_s
            return True

    def retry_after(self, key: str, window_s: int) -> int:
        """Seconds until the oldest hit of ``key`` leaves the window (>= 1)."""
        with self._lock:
            now = self._time()
            q = self._prune(key, window_s, now)
            if not q:
                return 1
            return max(1, math.ceil(q[0] + window_s - now))

    def blocked(self, key: str, limit: int, window_s: int) -> bool:
        """True if `limit` hits already sit in the window. Does not record."""
        with self._lock:
            return len(self._prune(key, window_s, self._time())) >= limit

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
            self._windows.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
            self._windows.clear()

    def size(self) -> int:
        with self._lock:
            return len(self._hits)


login_limiter = RateLimiter()
LOGIN_LIMIT = 5  # per (email, client IP)
LOGIN_ACCOUNT_LIMIT = 10  # per email, from any IP (IP rotation / spraying one account)
LOGIN_WINDOW_S = 15 * 60

# Change-password failures use their own keys (never the login keys).
password_change_limiter = RateLimiter()
PASSWORD_CHANGE_LIMIT = 5
PASSWORD_CHANGE_WINDOW_S = 15 * 60

# Public summary: limit counted on cache MISSES only (settings.public_rate_limit /
# public_rate_window_s); cache hits are free.
public_limiter = RateLimiter()
