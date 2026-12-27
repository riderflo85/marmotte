"""The networks around the Pi: the access points a search sees, gathered into one line per network name."""

from collections.abc import Container
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class WifiKind(StrEnum):
    """What joining a network takes."""

    OPEN = "open"
    PASSWORD = "password"  # noqa: S105 (a kind, not a password)
    UNSUPPORTED = "unsupported"
    """A network the Pi cannot join: a company one (802.1X), or WEP."""


@dataclass(frozen=True)
class AccessPoint:
    """One access point seen by a search, as NetworkManager describes it."""

    ssid: str
    """Name of its network; empty when hidden."""
    bssid: str
    """Its own address."""
    channel: int
    """Radio channel."""
    freq_mhz: int
    """Radio frequency, in MHz."""
    rate: str
    """Best rate announced, as text."""
    signal: int
    """Strength, in percent."""
    security: str
    """Protocols separated by spaces (``WPA2 802.1X``); empty for an open network."""


@dataclass(frozen=True)
class NearbyNetwork:
    """A network around the Pi: one line of the list, described by its strongest access point."""

    id: str
    """Identifier of the name (``network_id``)."""
    ssid: str
    """Name of the network."""
    signal: int
    """Strength, in percent."""
    has_5ghz: bool
    """Whether one of its access points is on 5 GHz."""
    channel: int
    """Radio channel."""
    rate: str
    """Best rate announced, as text."""
    security: str
    """Protocols separated by spaces; empty for an open network."""
    kind: WifiKind
    """What joining it takes."""
    saved: bool
    """Whether the Pi knows this network."""


def network_id(ssid: str) -> str:
    """Return the identifier of a network name, safe in a URL: its UTF-8 bytes in hexadecimal."""
    return ssid.encode().hex()


def _kind(security: str) -> WifiKind:
    """Say what joining a network of this security takes."""
    protocols = security.split()
    if "802.1X" in protocols or "WEP" in protocols:
        return WifiKind.UNSUPPORTED
    # No protocol at all, or only OWE (encryption without a password).
    if all(protocol.startswith("OWE") for protocol in protocols):
        return WifiKind.OPEN
    return WifiKind.PASSWORD


def group_access_points(points: Sequence[AccessPoint], saved: Container[str]) -> list[NearbyNetwork]:
    """Return one network per name, strongest first then by name; hidden access points are left out."""
    by_name: dict[str, list[AccessPoint]] = {}
    for point in points:
        if point.ssid:
            by_name.setdefault(point.ssid, []).append(point)
    networks = []
    for ssid, same_name in by_name.items():
        best = max(same_name, key=lambda point: point.signal)
        networks.append(
            NearbyNetwork(
                id=network_id(ssid),
                ssid=ssid,
                signal=best.signal,
                has_5ghz=any(point.freq_mhz >= 5000 for point in same_name),
                channel=best.channel,
                rate=best.rate,
                security=best.security,
                kind=_kind(best.security),
                saved=ssid in saved,
            )
        )
    return sorted(networks, key=lambda network: (-network.signal, network.ssid))
