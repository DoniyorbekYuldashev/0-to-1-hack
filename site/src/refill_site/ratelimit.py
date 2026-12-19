"""In-memory per-key limits for one gateway process (the deploy runs exactly one)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class Limiter:
    """Sliding-window counters: allow(key, limit, window_s) records a hit only when it is allowed."""

    def __init__(self, clock=time.monotonic) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._clock = clock
        self._last_sweep = clock()

    def allow(self, key: str, limit: int, window_s: float) -> bool:
        if limit <= 0:
            return True
        now = self._clock()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] >= window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if now - self._last_sweep > 600:
                self._sweep(now)
            return True

    def retry_after(self, key: str, window_s: float) -> int:
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return 0
            return max(1, int(window_s - (self._clock() - q[0])) + 1)

    def _sweep(self, now: float) -> None:
        self._last_sweep = now
        for k in [k for k, q in self._hits.items() if not q or now - q[-1] > 3600]:
            del self._hits[k]


class Slots:
    """Concurrency: at most `per_key` open sessions per key and `total` overall."""

    def __init__(self) -> None:
        self._open: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    @property
    def total(self) -> int:
        return sum(self._open.values())

    def acquire(self, key: str, per_key: int, total: int) -> bool:
        with self._lock:
            if self._open[key] >= per_key or sum(self._open.values()) >= total:
                return False
            self._open[key] += 1
            return True

    def release(self, key: str) -> None:
        with self._lock:
            self._open[key] -= 1
            if self._open[key] <= 0:
                del self._open[key]
