"""Per-user limits for AI calls (each one spends the LLM provider's free quota).

In-memory sliding window: correct for a single server process, which is what the
free hosting tier runs. With several instances, move the counters to Redis.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status


class RateLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> None:
        """Records one hit; raises 429 (with Retry-After) if `limit` is exceeded in the window."""
        if limit <= 0:
            return  # 0 = unlimited
        now = self._clock()
        with self._lock:
            hits = self._hits[f"{key}:{window_seconds}"]
            while hits and hits[0] <= now - window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = int(hits[0] + window_seconds - now) + 1
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Demo limit reached: {limit} AI requests per "
                    f"{'minute' if window_seconds == 60 else 'day'}. Try again in {retry_after} s.",
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)


limiter = RateLimiter()
