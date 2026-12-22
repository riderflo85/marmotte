"""The address of this machine on the local network, read without sending a packet.

go2rtc announces the addresses of the Pi to the phones, and it opens its sockets on the ones present at its start. The
web service reads them again to know what the network is now (the name, the live). It does not need Django.
"""

import socket
from collections.abc import Callable
from ipaddress import IPv4Address
from ipaddress import IPv4Network
from ipaddress import IPv6Address
from ipaddress import IPv6Network

LOCAL_NETWORKS = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"))
"""The private IPv4 ranges: the address of a box, and of an iPhone hotspot (172.20.10.x). Anything else (the 192.0.0.2
of Android tethering, carrier-grade NAT, link-local, public) is not an address a phone at home can reach."""

GLOBAL_IPV6_NETWORK = IPv6Network("2000::/3")
"""The global IPv6 addresses: the unique local, link-local and NAT64 ones are not the Pi's address on the internet."""

PROBE_IPV4 = "192.0.2.1"
"""An address of documentation (RFC 5737) that the system routes without anyone answering."""

PROBE_IPV6 = "2001:db8::1"
"""An address of documentation (RFC 3849)."""

PROBE_PORT = 9
"""The port of the probe: nothing is sent to it, the socket is only connected."""

type SourceAddress = Callable[[socket.AddressFamily], str]
"""Gives the address of this machine that the system picks to reach the probe address of a family, or raises ``OSError``
when it has no route."""


def _source_address(family: socket.AddressFamily) -> str:
    """Return the address the system picks as the source towards the probe address of ``family``.

    Connecting a UDP socket only picks a route: no packet leaves the machine.
    """
    probe = PROBE_IPV4 if family == socket.AF_INET else PROBE_IPV6
    with socket.socket(family, socket.SOCK_DGRAM) as probe_socket:
        probe_socket.connect((probe, PROBE_PORT))
        return probe_socket.getsockname()[0]


def read_ipv4(source_address: SourceAddress = _source_address) -> str | None:
    """Return the IPv4 address of this machine, or ``None`` without a route or outside ``LOCAL_NETWORKS``."""
    try:
        address = source_address(socket.AF_INET)
    except OSError:
        return None
    return address if any(IPv4Address(address) in network for network in LOCAL_NETWORKS) else None


def read_ipv6(source_address: SourceAddress = _source_address) -> str | None:
    """Return the global IPv6 address of this machine, or ``None`` without a route or outside ``2000::/3``."""
    try:
        address = source_address(socket.AF_INET6)
    except OSError:
        return None
    return address if IPv6Address(address) in GLOBAL_IPV6_NETWORK else None
