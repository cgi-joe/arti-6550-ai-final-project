"""One request rate for linxicon.com across every Player in a run (spec §7)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class RateLimiter:
    """`wait()` blocks until the caller's turn: turns are `1 / rate` seconds
    apart, across every thread sharing the limiter. Each caller reserves its
    slot under the lock and sleeps outside it."""

    def __init__(self, rate: float, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.gap = 1 / rate
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._next: float | None = None

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            slot = now if self._next is None else max(now, self._next)
            self._next = slot + self.gap
        if slot > now:
            self._sleep(slot - now)
