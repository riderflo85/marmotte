"""Check of the push service address that a phone gives when it subscribes.

The notifications service later sends a request to this address, with the identity of the babyphone. An address that
points anywhere else (a device of the home network, a server of an attacker) would turn the babyphone into a relay: only
the addresses of the real push services are accepted.

The whole address is matched by one pattern, not parsed: ``urlsplit`` and the HTTP client (urllib3) do not read a
backslash, a ``%`` or a bracket in the host the same way, and what the first one checks may not be what the second one
calls. What the browsers give is plain: a lowercase host, a path of visible ASCII characters. Anything else is refused,
and the address is neither normalised nor rewritten: what is checked is exactly what is stored and sent.
"""

import re

PUSH_SERVICE_HOSTS = frozenset({"fcm.googleapis.com", "updates.push.services.mozilla.com"})
"""Hosts of the push services of Google (Chrome, Android) and Mozilla (Firefox), compared as a whole."""
PUSH_SERVICE_DOMAIN_SUFFIX = ".push.apple.com"
"""End of the hosts of the push service of Apple (Safari, iPhone): its servers are numbered, ``web.push.apple.com``."""
ENDPOINT_PATTERN = re.compile(
    # Lowercase https scheme, a host of labels (lowercase letters, digits and hyphens, never empty) separated by single
    # dots (no login, no bracket, no escape), the port of https if any, then a path (and query) of visible ASCII
    # characters: no space, no control character, no backslash (the one character that urllib3 reads as the end of the
    # host).
    r"https://(?P<host>[a-z0-9-]+(?:\.[a-z0-9-]+)*)(?::443)?/[!-\[\]-~]*"
)
"""Shape of a push service address; ``host`` is the host, to compare with the known push services."""


def is_push_service_endpoint(url: str) -> bool:
    """Tell whether ``url`` is the address of a known push service: plain HTTPS, port 443, no login, expected host."""
    match = ENDPOINT_PATTERN.fullmatch(url)
    if match is None:
        return False
    host = match["host"]
    return host in PUSH_SERVICE_HOSTS or host.endswith(PUSH_SERVICE_DOMAIN_SUFFIX)
