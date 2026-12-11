from __future__ import annotations

import pytest

from polyglav_hub.domain.rate_limit import (
    WindowLimiter,
    enforce_rate_limit,
    login_limiter,
)
from polyglav_hub.errors import ApiError


def test_window_limiter_blocks_and_recovers() -> None:
    limiter = WindowLimiter()
    assert limiter.hit("ip", 2, 60, now=100.0) == (True, None)
    assert limiter.hit("ip", 2, 60, now=110.0) == (True, None)
    allowed, retry = limiter.hit("ip", 2, 60, now=120.0)
    assert allowed is False
    assert retry == 40.0
    assert limiter.hit("other", 2, 60, now=120.0) == (True, None)
    assert limiter.hit("ip", 2, 60, now=160.0) == (True, None)


def test_reset_clears_state() -> None:
    limiter = WindowLimiter()
    limiter.hit("ip", 1, 60, now=1.0)
    assert limiter.hit("ip", 1, 60, now=2.0)[0] is False
    limiter.reset("ip")
    assert limiter.hit("ip", 1, 60, now=2.0) == (True, None)
    limiter.hit("ip", 1, 60, now=3.0)
    limiter.reset()
    assert limiter.hit("ip", 1, 60, now=3.0) == (True, None)


def test_enforce_rate_limit_raises_structured_error() -> None:
    enforce_rate_limit(login_limiter, "key", 1, 60, now=10.0)
    with pytest.raises(ApiError) as error:
        enforce_rate_limit(login_limiter, "key", 1, 60, now=11.0)
    assert error.value.code == "rate_limited"
    assert error.value.status == 429
    assert error.value.details == {"retry_after": 59}
