"""The internet test of the Pi: a TCP connection through one interface, to the servers the alerts need.

Nothing is sent: the connection alone tells that the way works.
"""

import asyncio
import socket
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Coroutine
from typing import Any

from marmotte.network.constants import INTERNET_TIMEOUT_S

PORT = 443
"""HTTPS, what the push services and Infomaniak listen on."""

type Address = tuple[int, tuple[Any, ...]]
"""Family and socket address of one way to reach a host."""


async def resolve_host(host: str) -> list[Address]:
    """Return every address of ``host``."""
    found = await asyncio.get_running_loop().getaddrinfo(host, PORT, type=socket.SOCK_STREAM)
    return [(family, address) for family, _, _, _, address in found]


async def connect_through(family: int, address: tuple[Any, ...], interface: str) -> None:
    """Connect to ``address`` through ``interface`` only, then close; raise ``OSError`` when it cannot."""
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        # Linux only, and allowed without root.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode())
        probe.setblocking(False)
        await asyncio.get_running_loop().sock_connect(probe, address)


async def _any_of(attempts: list[Coroutine[Any, Any, bool]]) -> bool:
    """Whether one attempt succeeds; the others are then dropped."""
    tasks = [asyncio.create_task(attempt) for attempt in attempts]
    try:
        for next_done in asyncio.as_completed(tasks):
            if await next_done:
                return True
        return False
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class TcpInternetProbe:
    """The ``InternetProbe`` of the Pi: one address of one host of ``hosts`` is enough."""

    def __init__(
        self,
        hosts: Callable[[], Awaitable[list[str]]],
        resolve: Callable[[str], Awaitable[list[Address]]] = resolve_host,
        connect: Callable[[int, tuple[Any, ...], str], Awaitable[None]] = connect_through,
    ) -> None:
        self._hosts = hosts
        self._resolve = resolve
        self._connect = connect

    async def reachable(self, interface: str) -> bool:
        hosts = await self._hosts()
        # Nothing to test (a new nest without a zone): a working cable or Wi-Fi must not count as cut.
        if not hosts:
            return True
        try:
            async with asyncio.timeout(INTERNET_TIMEOUT_S):
                return await _any_of([self._try_host(host, interface) for host in hosts])
        except TimeoutError:
            return False

    async def _try_host(self, host: str, interface: str) -> bool:
        try:
            addresses = await self._resolve(host)
        # UnicodeError: a name that cannot be encoded, such as a label over 63 characters.
        except OSError, UnicodeError:
            return False
        # All of them: a box without IPv6 refuses the first one.
        return await _any_of([self._try_address(family, address, interface) for family, address in addresses])

    async def _try_address(self, family: int, address: tuple[Any, ...], interface: str) -> bool:
        try:
            await self._connect(family, address, interface)
        except OSError:
            return False
        return True
