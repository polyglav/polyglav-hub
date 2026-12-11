from __future__ import annotations

import math
import threading
import time
from collections import deque

from ..errors import ApiError


class WindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(
        self,
        key: str,
        limit: int,
        window: float,
        *,
        now: float | None = None,
    ) -> tuple[bool, float | None]:
        current = time.monotonic() if now is None else float(now)
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            cutoff = current - window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max(1, int(limit)):
                retry = max(0.0, bucket[0] + window - current)
                return False, retry
            bucket.append(current)
            return True, None

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


def enforce_rate_limit(
    limiter: WindowLimiter,
    key: str,
    limit: int,
    window: float,
    *,
    now: float | None = None,
) -> None:
    allowed, retry = limiter.hit(key, limit, window, now=now)
    if not allowed:
        retry_after = max(1, math.ceil(retry or 0))
        raise ApiError(
            "rate_limited",
            "Too many attempts. Try again later.",
            429,
            {"retry_after": retry_after},
        )


login_limiter = WindowLimiter()
register_limiter = WindowLimiter()
