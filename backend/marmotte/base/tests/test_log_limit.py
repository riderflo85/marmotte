from marmotte.common.log_limit import LogLimiter


class _FakeClock:
    """A clock that moves only when the test says so."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class TestLogLimiter:
    def test_allows_once_per_period_and_key(self) -> None:
        """A key is allowed the first time, then again after the period; another key has its own period."""
        # GIVEN
        clock = _FakeClock()
        limiter = LogLimiter(every_s=60.0, clock=clock)
        # WHEN / THEN
        assert limiter.allow("disk") is True
        clock.now = 30.0
        assert limiter.allow("disk") is False
        assert limiter.allow("network") is True
        clock.now = 60.0
        assert limiter.allow("disk") is True

    def test_default_period_is_one_minute(self) -> None:
        """Without a period, an error is allowed at most once a minute."""
        # GIVEN
        clock = _FakeClock()
        limiter = LogLimiter(clock=clock)
        # WHEN / THEN
        assert limiter.allow("disk") is True
        clock.now = 59.9
        assert limiter.allow("disk") is False
        clock.now = 60.0
        assert limiter.allow("disk") is True
