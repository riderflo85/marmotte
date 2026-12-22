"""The test of a DNS64: does the resolver of this network make an IPv6 address for a name that has only IPv4 ones?

A phone on an IPv6-only hotspot (the 4G of an operator) reaches IPv4 through a NAT64, and learns the addresses it needs
from a DNS64. The name of the babyphone then needs an ``AAAA`` record of the Pi (design of lot 7, « Le partage de
connexion »). It does not need Django.
"""

import asyncio
import socket

DNS64_PROBE = "ipv4only.arpa"
"""The name that has IPv4 addresses only (192.0.0.170 and 192.0.0.171): RFC 7050 asks its IPv6 one to find a DNS64."""

NO_ADDRESS = (socket.EAI_NONAME, socket.EAI_NODATA)
"""The codes of a resolver that answers the name has no address of the family asked."""


async def has_dns64() -> bool:
    """Return whether the resolver of this network gives an IPv6 address to ``ipv4only.arpa``.

    A resolver that answers the name has no address (``EAI_NONAME``, ``EAI_NODATA``) has no DNS64. Any other error (no
    resolver, no network, a timeout) is no answer: the ``OSError`` comes out.
    """
    try:
        await asyncio.get_running_loop().getaddrinfo(DNS64_PROBE, None, family=socket.AF_INET6)
    except socket.gaierror as error:
        if error.errno in NO_ADDRESS:
            return False
        raise
    return True
