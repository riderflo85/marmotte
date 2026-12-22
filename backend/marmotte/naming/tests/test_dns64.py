import asyncio
import socket
from collections.abc import Callable
from typing import Any

import pytest

from marmotte.naming.utils.dns64 import has_dns64

type AddressInfo = list[tuple[Any, ...]]
"""What ``loop.getaddrinfo`` gives: one tuple per address."""

NAT64_ADDRESS = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::c000:aa", 0, 0, 0))
"""The address a DNS64 makes for ``ipv4only.arpa`` (RFC 7050)."""


def _answer_with(monkeypatch: pytest.MonkeyPatch, answer: Callable[[], AddressInfo]) -> list[dict[str, Any]]:
    """Make ``loop.getaddrinfo`` of the running loop run ``answer``; return the list of the arguments of its calls.

    Must run inside the loop: no DNS query leaves the machine.
    """
    calls: list[dict[str, Any]] = []

    async def getaddrinfo(host: str, port: int | None, *, family: int = 0) -> AddressInfo:
        calls.append({"host": host, "port": port, "family": family})
        return answer()

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    return calls


def _raise(error: Exception) -> Callable[[], AddressInfo]:
    """Return an answer that raises ``error``."""

    def answer() -> AddressInfo:
        raise error

    return answer


class TestHasDns64:
    def test_an_ipv6_address_for_ipv4only_arpa_is_a_dns64(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A network whose resolver gives an IPv6 address to ``ipv4only.arpa`` has a DNS64."""

        # GIVEN
        async def scenario() -> tuple[bool, list[dict[str, Any]]]:
            calls = _answer_with(monkeypatch, lambda: [NAT64_ADDRESS])
            return await has_dns64(), calls

        # WHEN
        found, calls = asyncio.run(scenario())
        # THEN
        assert found is True
        assert calls == [{"host": "ipv4only.arpa", "port": None, "family": socket.AF_INET6}]

    @pytest.mark.parametrize("code", [socket.EAI_NONAME, socket.EAI_NODATA])
    def test_a_name_without_an_address_is_no_dns64(self, monkeypatch: pytest.MonkeyPatch, code: int) -> None:
        """A resolver that has no address for ``ipv4only.arpa`` (no name, no data) says there is no DNS64."""

        # GIVEN
        async def scenario() -> bool:
            _answer_with(monkeypatch, _raise(socket.gaierror(code, "no address")))
            return await has_dns64()

        # WHEN / THEN
        assert asyncio.run(scenario()) is False

    def test_any_other_error_comes_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A resolver that cannot answer (no network, a failure) is not an answer: the error comes out."""

        # GIVEN
        async def scenario() -> bool:
            _answer_with(monkeypatch, _raise(socket.gaierror(socket.EAI_AGAIN, "try again")))
            return await has_dns64()

        # WHEN / THEN
        with pytest.raises(OSError, match="try again"):
            asyncio.run(scenario())
