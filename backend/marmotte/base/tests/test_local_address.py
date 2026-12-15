import errno
import socket

import pytest

from marmotte.common.local_address import SourceAddress
from marmotte.common.local_address import read_ipv4
from marmotte.common.local_address import read_ipv6


def _source(address: str) -> SourceAddress:
    """Return a ``source_address`` that always answers ``address``, whatever the family."""

    def source_address(family: socket.AddressFamily) -> str:
        return address

    return source_address


def _no_route(family: socket.AddressFamily) -> str:
    """A ``source_address`` of a machine with no route to the probe address: the system refuses to connect."""
    raise OSError(errno.ENETUNREACH, "Network is unreachable")


class TestReadIpv4:
    @pytest.mark.parametrize("address", ["192.168.1.20", "10.0.0.5", "172.20.10.5"])
    def test_keeps_local_addresses(self, address: str) -> None:
        """The three private ranges are local addresses, the 172.16.0.0/12 of an iPhone hotspot included."""
        # WHEN / THEN
        assert read_ipv4(_source(address)) == address

    @pytest.mark.parametrize("address", ["192.0.0.2", "100.64.0.1", "169.254.1.1", "203.0.113.5"])
    def test_refuses_other_addresses(self, address: str) -> None:
        """A tethering address (192.0.0.2), carrier-grade NAT, link-local or public address is not local."""
        # WHEN / THEN
        assert read_ipv4(_source(address)) is None

    def test_no_route_is_none(self) -> None:
        """A machine with no network has no address: ``None``, not an error."""
        # WHEN / THEN
        assert read_ipv4(_no_route) is None


class TestReadIpv6:
    def test_keeps_a_global_address(self) -> None:
        """An address of ``2000::/3`` is the global address of the Pi."""
        # WHEN / THEN
        assert read_ipv6(_source("2001:db8::5")) == "2001:db8::5"

    @pytest.mark.parametrize("address", ["fd00::1", "fe80::1", "64:ff9b::1"])
    def test_refuses_other_addresses(self, address: str) -> None:
        """A unique local, link-local or NAT64 address is not a global one."""
        # WHEN / THEN
        assert read_ipv6(_source(address)) is None

    def test_no_route_is_none(self) -> None:
        """A machine with no IPv6 route has no address: ``None``, not an error."""
        # WHEN / THEN
        assert read_ipv6(_no_route) is None
