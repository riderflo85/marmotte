"""The limit of the wrong codes: 5, then 5 minutes of waiting, counted for each caller and never for all of them."""

import ipaddress
import math
import threading
import time
from collections.abc import Callable
from collections.abc import Generator
from contextlib import contextmanager

from django.http import HttpRequest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode

MAX_ATTEMPTS = 5
"""Wrong attempts of a key before it has to wait."""
ATTEMPTS_WAIT_S = 300.0
"""Wait after the last allowed wrong attempt, in seconds."""
MAX_TRACKED = 1_000
"""Keys kept in memory, so that a caller who changes address cannot fill it."""


class AttemptLimiter:
    """Counts the wrong attempts of each key, in the memory of the web service.

    A code is tried inside ``attempt``, never between a bare ``check`` and ``failed``: parallel requests would all pass
    the check before the first failure is counted.
    """

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._lock = threading.Lock()
        # One attempt at a time in the process, whatever its key: the count is then up to date at each check, and the
        # slow hashes take one core of the Pi at most, next to the cry detection. The cost: attempts queue behind each
        # other, those of other callers included.
        self._one_at_a_time = threading.Lock()
        # Key: (wrong attempts, time of the last one). Insertion order: the key that failed longest ago comes first.
        self._failures: dict[str, tuple[int, float]] = {}

    @contextmanager
    def attempt(self, key: str, wrong: RefusalCode) -> Generator[None]:
        """Run one attempt of ``key``: refuse it if it has to wait, count a ``wrong`` refusal, forget on success.

        The block holds the turn of every caller: put nothing in it but the attempt itself.
        """
        with self._one_at_a_time:
            self.check(key)
            try:
                yield
            except ActionRefused as refusal:
                if refusal.code == wrong:
                    self.failed(key)
                raise
            self.succeeded(key)

    def check(self, key: str) -> None:
        """Refuse (``too_many_attempts``) a key that has to wait."""
        with self._lock:
            count, last = self._failures.get(key, (0, 0.0))
            if count < MAX_ATTEMPTS:
                return
            left = last + ATTEMPTS_WAIT_S - self._monotonic()
            if left <= 0:
                del self._failures[key]
                return
        raise ActionRefused(RefusalCode.TOO_MANY_ATTEMPTS, "Too many wrong attempts.", retry_after_s=math.ceil(left))

    def failed(self, key: str) -> None:
        """Count a wrong attempt of ``key``."""
        with self._lock:
            count, _ = self._failures.pop(key, (0, 0.0))
            self._failures[key] = (count + 1, self._monotonic())
            if len(self._failures) > MAX_TRACKED:
                del self._failures[next(iter(self._failures))]

    def succeeded(self, key: str) -> None:
        """Forget the wrong attempts of ``key``."""
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        """Forget every key."""
        with self._lock:
            self._failures.clear()


limiter = AttemptLimiter()
"""The limiter of the web service (one process)."""


def address_key(request: HttpRequest) -> str:
    """Return what the caller is counted by: its IPv4, or the /64 network of its IPv6.

    Behind nginx, ``REMOTE_ADDR`` is the address that Uvicorn reads from ``X-Forwarded-For``, which nginx overwrites.
    """
    address = ipaddress.ip_address(request.META["REMOTE_ADDR"])
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is None:
            # From the number, not the text: a link-local address may carry the name of an interface.
            return str(ipaddress.IPv6Network((int(address), 64), strict=False))
        return str(address.ipv4_mapped)
    return str(address)
