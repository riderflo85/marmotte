"""Signs of life given to systemd, which restarts a program that stops giving them (``Type=notify``, ``WatchdogSec=``).

The protocol is one datagram on the socket named by ``NOTIFY_SOCKET``: no dependency is needed. A program says
``ready()`` once, then ``alive()`` from the loop that does its work, never from a thread or a timer of its own, which
would go on while the work is stuck. Outside systemd (PC, tests, a program started by hand), nothing is sent.
"""

import logging
import os
import socket
import time
from collections.abc import Callable
from typing import Self

from marmotte.common.log_limit import LogLimiter

logger = logging.getLogger(__name__)

ALIVE_EVERY_S = 1.0
"""Least number of seconds between two signs of life: a loop may call ``alive`` as often as it turns."""
SEND_TIMEOUT_S = 1.0
"""Longest wait, in seconds, on a full queue, for ``ready`` and ``stopping``: sent once, they must not be lost.

``alive`` never waits: the next sign replaces a lost one, and a wait would stall the loop that calls at every turn.
"""


class ServiceNotifier:
    """Tell systemd that a program is ready, then that it is still alive. A send that fails is never raised."""

    def __init__(self, address: str | None = None, monotonic: Callable[[], float] = time.monotonic) -> None:
        # systemd writes "@name" for an abstract socket, whose real name starts with a null byte.
        self._address = "\0" + address[1:] if address and address.startswith("@") else address
        self._alive_limiter = LogLimiter(ALIVE_EVERY_S, monotonic)
        self._error_limiter = LogLimiter(clock=monotonic)

    @classmethod
    def from_environment(cls) -> Self:
        """The notifier of this process: it speaks to the socket of ``NOTIFY_SOCKET``, set by systemd."""
        return cls(os.environ.get("NOTIFY_SOCKET"))

    def ready(self) -> None:
        """Say that the start-up is over: ``systemctl start`` returns, and the watchdog starts counting."""
        self._send(b"READY=1", SEND_TIMEOUT_S)

    def alive(self) -> None:
        """Give a sign of life, at most one every ``ALIVE_EVERY_S`` seconds."""
        if self._alive_limiter.allow("alive"):
            self._send(b"WATCHDOG=1", 0.0)

    def stopping(self) -> None:
        """Say that the program is ending: systemd stops the watchdog and applies the stop timeout instead.

        The last alerts may take longer to leave than ``WatchdogSec``; ``Restart=always`` still restarts the program.
        """
        self._send(b"STOPPING=1", SEND_TIMEOUT_S)

    def _send(self, message: bytes, timeout_s: float) -> None:
        if not self._address:
            return
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout_s)
                sock.sendto(message, self._address)
        except OSError:
            if self._error_limiter.allow("send"):
                logger.warning("Cannot give a sign of life to systemd", exc_info=True)
