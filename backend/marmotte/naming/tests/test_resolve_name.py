import asyncio
import socket
from typing import Any

import pytest

from marmotte.naming.utils.resolve import resolve_name

HOST = "sentinelle.marmotte.example"
"""The name that is resolved."""


def _resolve(monkeypatch: pytest.MonkeyPatch, answer: list[str] | OSError) -> set[str]:
    """Run ``resolve_name`` with a resolver that gives ``answer``: no DNS query leaves the machine."""

    async def scenario() -> set[str]:
        async def getaddrinfo(host: str, port: int | None, *, family: int = 0) -> list[tuple[Any, ...]]:
            assert (host, port, family) == (HOST, None, socket.AF_INET)
            if isinstance(answer, OSError):
                raise answer
            return [(family, socket.SOCK_STREAM, 6, "", (address, 0)) for address in answer]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
        return await resolve_name(HOST, socket.AF_INET)

    return asyncio.run(scenario())


class TestResolveName:
    def test_addresses_are_given_once_each(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The addresses of the name are given as a set: one per address, not one per type of socket."""
        # GIVEN / WHEN
        found = _resolve(monkeypatch, ["192.168.1.10", "192.168.1.10", "192.168.1.20"])
        # THEN
        assert found == {"192.168.1.10", "192.168.1.20"}

    @pytest.mark.parametrize("code", [socket.EAI_NONAME, socket.EAI_NODATA])
    def test_a_name_without_an_address_gives_none(self, monkeypatch: pytest.MonkeyPatch, code: int) -> None:
        """A resolver that answers the name has no address of the family is an answer: an empty set."""
        # GIVEN / WHEN / THEN
        assert _resolve(monkeypatch, socket.gaierror(code, "no address")) == set()

    def test_any_other_error_comes_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A resolver that cannot answer (no network) is not an answer: the error comes out."""
        # GIVEN / WHEN / THEN
        with pytest.raises(OSError, match="try again"):
            _resolve(monkeypatch, socket.gaierror(socket.EAI_AGAIN, "try again"))
