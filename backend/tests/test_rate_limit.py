import pytest
from fastapi import HTTPException

from app.core.rate_limit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_allows_up_to_limit_then_blocks_with_retry_after():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    for _ in range(3):
        limiter.check("user-1", limit=3, window_seconds=60)
    with pytest.raises(HTTPException) as info:
        limiter.check("user-1", limit=3, window_seconds=60)
    assert info.value.status_code == 429
    assert info.value.headers["Retry-After"] == "61"


def test_window_slides_so_old_hits_expire():
    clock = FakeClock()
    limiter = RateLimiter(clock)
    for _ in range(2):
        limiter.check("u", limit=2, window_seconds=60)
    clock.now += 61
    limiter.check("u", limit=2, window_seconds=60)  # does not raise


def test_users_are_limited_separately():
    limiter = RateLimiter(FakeClock())
    limiter.check("alice", limit=1, window_seconds=60)
    limiter.check("bob", limit=1, window_seconds=60)  # bob is unaffected by alice


def test_zero_means_unlimited():
    limiter = RateLimiter(FakeClock())
    for _ in range(100):
        limiter.check("u", limit=0, window_seconds=60)
