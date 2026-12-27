"""The internet test, with a fake resolution and fake connections: no socket is opened."""

import asyncio
import socket
from collections.abc import Sequence

import pytest

from marmotte.network.utils import internet
from marmotte.network.utils.internet import Address
from marmotte.network.utils.internet import TcpInternetProbe


class Net:
    """Fake resolution and connections; ``answers`` are the addresses that accept."""

    def __init__(self, addresses: dict[str, list[str]], answers: Sequence[str] = (), hang: bool = False) -> None:
        self.addresses = addresses
        self.answers = answers
        self.hang = hang
        self.tried: list[tuple[str, str]] = []
        """Address and interface of each connection."""

    async def resolve(self, host: str) -> list[Address]:
        if host not in self.addresses:
            raise socket.gaierror("unknown name")
        return [(socket.AF_INET, (address, 443)) for address in self.addresses[host]]

    async def connect(self, family: int, address: tuple[object, ...], interface: str) -> None:
        self.tried.append((str(address[0]), interface))
        if address[0] not in self.answers:
            if self.hang:
                await asyncio.Event().wait()
            raise OSError("Network is unreachable")

    def probe(self, hosts: list[str]) -> TcpInternetProbe:
        async def read_hosts() -> list[str]:
            return hosts

        return TcpInternetProbe(read_hosts, resolve=self.resolve, connect=self.connect)


class TestTcpInternetProbe:
    def test_one_host_of_two_is_enough(self) -> None:
        """An unknown name does not hide the host that answers."""
        # GIVEN
        net = Net({"b.example": ["192.0.2.2"]}, answers=["192.0.2.2"])
        # WHEN / THEN
        assert asyncio.run(net.probe(["a.example", "b.example"]).reachable("eth0")) is True
        assert net.tried == [("192.0.2.2", "eth0")]

    def test_every_address_of_a_host_is_tried(self) -> None:
        """A box without IPv6 refuses the first address."""
        # GIVEN
        net = Net({"a.example": ["192.0.2.1", "192.0.2.2"]}, answers=["192.0.2.2"])
        # WHEN / THEN
        assert asyncio.run(net.probe(["a.example"]).reachable("wlan0")) is True

    def test_no_answer_is_false_within_the_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connections that hang are dropped at the longest time."""
        # GIVEN
        monkeypatch.setattr(internet, "INTERNET_TIMEOUT_S", 0.01)
        net = Net({"a.example": ["192.0.2.1"]}, hang=True)
        # WHEN / THEN
        assert asyncio.run(net.probe(["a.example"]).reachable("eth0")) is False

    def test_every_connection_refused_is_false(self) -> None:
        """Nothing answers."""
        # GIVEN
        net = Net({"a.example": ["192.0.2.1"]})
        # WHEN / THEN
        assert asyncio.run(net.probe(["a.example"]).reachable("eth0")) is False

    def test_a_name_that_cannot_be_encoded_does_not_answer(self) -> None:
        """A label over 63 characters: the real resolution refuses it before any request."""
        # GIVEN
        net = Net({})

        async def read_hosts() -> list[str]:
            return ["a" * 64 + ".example"]

        probe = TcpInternetProbe(read_hosts, connect=net.connect)
        # WHEN / THEN
        assert asyncio.run(probe.reachable("eth0")) is False
        assert net.tried == []

    def test_without_a_host_there_is_nothing_to_test(self) -> None:
        """A new nest without a zone: a working cable must not count as cut."""
        # GIVEN
        net = Net({})
        # WHEN / THEN
        assert asyncio.run(net.probe([]).reachable("eth0")) is True
        assert net.tried == []
