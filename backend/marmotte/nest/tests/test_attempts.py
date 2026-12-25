import threading
from collections.abc import Callable

import pytest
from django.test import RequestFactory

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.attempts import MAX_ATTEMPTS
from marmotte.nest.utils.attempts import MAX_TRACKED
from marmotte.nest.utils.attempts import AttemptLimiter
from marmotte.nest.utils.attempts import address_key


class _Clock:
    """A monotonic clock moved by hand."""

    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def _fail(limiter: AttemptLimiter, key: str, times: int = MAX_ATTEMPTS) -> None:
    for _ in range(times):
        limiter.failed(key)


class TestAttemptLimiter:
    def test_refuses_after_five_failures(self) -> None:
        """Four failures pass, the fifth makes the key wait 300 s."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        _fail(limiter, "a", 4)
        limiter.check("a")
        # WHEN
        limiter.failed("a")
        # THEN
        with pytest.raises(ActionRefused) as refusal:
            limiter.check("a")
        assert refusal.value.code == RefusalCode.TOO_MANY_ATTEMPTS
        assert refusal.value.retry_after_s == 300

    def test_accepts_again_after_the_wait(self) -> None:
        """At 300 s the key passes, with a count back to zero."""
        # GIVEN
        clock = _Clock()
        limiter = AttemptLimiter(clock)
        _fail(limiter, "a")
        clock.now += 299.5
        with pytest.raises(ActionRefused) as refusal:
            limiter.check("a")
        assert refusal.value.retry_after_s == 1
        # WHEN
        clock.now += 0.5
        limiter.check("a")
        limiter.failed("a")
        # THEN
        limiter.check("a")

    def test_a_success_forgets_the_failures(self) -> None:
        """After a success, the count starts over."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        _fail(limiter, "a", 4)
        # WHEN
        limiter.succeeded("a")
        _fail(limiter, "a", 4)
        # THEN
        limiter.check("a")

    def test_keys_are_independent(self) -> None:
        """A blocked key does not block another."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        # WHEN
        _fail(limiter, "a")
        # THEN
        limiter.check("b")

    def test_forgets_the_oldest_key_beyond_the_limit(self) -> None:
        """With 1 001 keys, only the last 1 000 are kept."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        _fail(limiter, "first")
        _fail(limiter, "second")
        # WHEN
        for number in range(MAX_TRACKED - 1):
            limiter.failed(f"key {number}")
        # THEN
        limiter.check("first")
        with pytest.raises(ActionRefused):
            limiter.check("second")


class _WatchedLock:
    """The lock of the attempts, which notes each thread that asks for it."""

    def __init__(self, lock: threading.Lock, arrived: Callable[[], None]) -> None:
        self._lock = lock
        self._arrived = arrived

    def __enter__(self) -> None:
        self._arrived()
        self._lock.acquire()

    def __exit__(self, *error: object) -> None:
        self._lock.release()


class TestAttempt:
    def test_attempts_sent_together_do_not_pass_the_limit(self) -> None:
        """Of 12 wrong attempts of one key at the same moment, 5 are tried and 7 are refused."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        count = 12
        seen: set[int] = set()
        everyone = threading.Event()

        def arrived() -> None:
            seen.add(threading.get_ident())
            if len(seen) == count:
                everyone.set()

        limiter._one_at_a_time = _WatchedLock(limiter._one_at_a_time, arrived)  # pyright: ignore[reportAttributeAccessIssue]
        tried: list[int] = []
        outcomes: list[RefusalCode] = []

        def guess() -> None:
            try:
                with limiter.attempt("a", RefusalCode.PAIRING_REFUSED):
                    tried.append(1)
                    arrived()
                    # No attempt ends before every thread is here, waiting for its turn or already trying.
                    assert everyone.wait(timeout=10)
                    raise ActionRefused(RefusalCode.PAIRING_REFUSED, "wrong")
            except ActionRefused as refusal:
                outcomes.append(refusal.code)

        threads = [threading.Thread(target=guess) for _ in range(count)]
        # WHEN
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        # THEN
        assert len(tried) == MAX_ATTEMPTS
        assert outcomes.count(RefusalCode.PAIRING_REFUSED) == MAX_ATTEMPTS
        assert outcomes.count(RefusalCode.TOO_MANY_ATTEMPTS) == count - MAX_ATTEMPTS

    @pytest.mark.parametrize("error", [RuntimeError("boom"), ActionRefused(RefusalCode.NEST_FULL, "full")])
    def test_another_error_counts_nothing_and_frees_the_turn(self, error: Exception) -> None:
        """Only the refusal of a wrong code counts, and any exception lets the next attempt in."""
        # GIVEN
        limiter = AttemptLimiter(_Clock())
        _fail(limiter, "a", 4)
        # WHEN
        with pytest.raises(type(error)), limiter.attempt("a", RefusalCode.PAIRING_REFUSED):
            raise error
        # THEN
        limiter.check("a")
        assert not limiter._one_at_a_time.locked()


class TestAddressKey:
    @pytest.mark.parametrize(
        ("first", "second", "same"),
        [
            ("2001:db8::1", "2001:db8::2", True),
            ("2001:db8::1", "2001:db8:0:1::1", False),
            ("192.0.2.1", "192.0.2.2", False),
            ("192.0.2.1", "::ffff:192.0.2.1", True),
            ("::ffff:192.0.2.1", "::ffff:192.0.2.2", False),
        ],
    )
    def test_groups_ipv6_by_network(self, rf: RequestFactory, first: str, second: str, same: bool) -> None:
        """An IPv4 counts alone, an IPv6 with its /64, and an IPv4 written as IPv6 is an IPv4."""
        # WHEN
        keys = [address_key(rf.get("/", REMOTE_ADDR=address)) for address in (first, second)]
        # THEN
        assert (keys[0] == keys[1]) is same
