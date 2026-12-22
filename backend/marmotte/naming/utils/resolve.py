"""The addresses that the resolver of this network gives for a name: what a phone on it would get."""

import asyncio
import socket

from marmotte.naming.utils.dns64 import NO_ADDRESS


async def resolve_name(host: str, family: socket.AddressFamily) -> set[str]:
    """Return the addresses of ``family`` that the resolver of this network gives for ``host``.

    A resolver that answers the name has no address of the family (``EAI_NONAME``, ``EAI_NODATA``) gives an empty set.
    Any other error (no resolver, no network, a timeout) is no answer: the ``OSError`` comes out.
    """
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, family=family)
    except socket.gaierror as error:
        if error.errno in NO_ADDRESS:
            return set()
        raise
    return {str(info[4][0]) for info in found}
