"""Connection to a push service that keeps to one limit: past it, it fails, and the message does not leave.

urllib3 alone gives its connection timeout to each address in turn, then to TLS again, and sends the message whatever
time that took. Apple has 8 IPv6 and 8 IPv4 addresses: with a dead IPv6 and 8 s for each, the message would leave after
64 s, long after another sender has taken the delivery over (two notifications on the phone).
"""

import math
import socket
import time
from itertools import chain
from itertools import zip_longest
from typing import Any
from typing import cast

from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError

ADDRESS_TIMEOUT_S = 2.0
"""Longest wait for one address when another one can be tried, in seconds: a lost packet is sent again after 1 s."""


SLOW_ADDRESSES_MAX_AGE_S = 300.0
"""How long the addresses given by a slow DNS are used again, in seconds: longer than the longest wait between two tries
of a delivery (60 s)."""
_slow_addresses: dict[str, tuple[float, list[tuple[Any, ...]]]] = {}
"""Addresses of a host whose slow DNS made a connection fail, and when: with a DNS slower than the limit, a resolution
started again at each try would never let an alert leave. Every send uses them, until a connection fails with them or
they get too old."""


class PushConnection(HTTPSConnection):
    """An HTTPS connection whose ``timeout`` covers the DNS, every address tried and TLS together."""

    _deadline = 0.0
    _addresses: list[tuple[Any, ...]]

    def connect(self) -> None:
        """Connect in time, or raise before anything is sent.

        Only the DNS can last longer than the limit; no address is tried after it.
        """
        started = time.monotonic()
        self._deadline = started + cast(float, self.timeout)
        kept_at, self._addresses = _slow_addresses.get(self.host, (-math.inf, []))
        if started - kept_at > SLOW_ADDRESSES_MAX_AGE_S:
            self._addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        slow_dns = time.monotonic() - started > ADDRESS_TIMEOUT_S
        try:
            super().connect()
            self._time_left()
        except Exception as error:
            self.close()
            if slow_dns:
                _slow_addresses[self.host] = (time.monotonic(), self._addresses)
            else:
                _slow_addresses.pop(self.host, None)
            if isinstance(error, TimeoutError):
                # Not the error of an answer that does not come: here, the message did not leave.
                raise ConnectTimeoutError(self, "not connected within the limit") from error
            raise

    def _new_conn(self) -> socket.socket:
        """Return a connected socket whose timeout is the time left, which the TLS negotiation then keeps to.

        The two IP versions take turns, the one the system prefers first: when one does not connect, the other gets its
        chance in time.
        """
        first_family = self._addresses[0][0]
        preferred = [info for info in self._addresses if info[0] == first_family]
        other = [info for info in self._addresses if info[0] != first_family]
        error: OSError = TimeoutError()
        in_turn = [info for info in chain.from_iterable(zip_longest(preferred, other)) if info]
        for info in in_turn:
            family, kind, protocol, _, address = info
            sock = None
            try:
                left = self._time_left()
                sock = socket.socket(family, kind, protocol)
                for option in self.socket_options or ():
                    sock.setsockopt(*option)
                sock.settimeout(left if info is in_turn[-1] else min(ADDRESS_TIMEOUT_S, left))
                sock.connect(address)
                sock.settimeout(self._time_left())
                return sock
            except OSError as failure:
                error = failure
                if sock is not None:
                    sock.close()
        raise error

    def _time_left(self) -> float:
        """Return the time left to connect, in seconds; raise ``TimeoutError`` when there is none."""
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("connection limit reached")
        return left


class PushConnectionPool(HTTPSConnectionPool):
    """The pool that opens ``PushConnection``."""

    ConnectionCls = PushConnection  # pyright: ignore[reportAssignmentType] # urllib3's own class fails its protocol too
