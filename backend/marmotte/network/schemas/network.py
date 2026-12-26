import re
import unicodedata
from typing import Annotated

from ninja import Schema
from pydantic import AfterValidator

from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.nearby import WifiKind

SSID_MAX_BYTES = 32
"""Longest name of a Wi-Fi network, in bytes of UTF-8."""


def _without_controls(value: str) -> str:
    """Refuse control characters and lone surrogates. The messages of the validators never repeat the value."""
    if any(unicodedata.category(character) in ("Cc", "Cs") for character in value):
        raise ValueError("control characters are not allowed")
    return value


def _ssid(value: str) -> str:
    _without_controls(value)
    if not 1 <= len(value.encode()) <= SSID_MAX_BYTES:
        raise ValueError(f"a network name takes 1 to {SSID_MAX_BYTES} bytes")
    return value


def _password(value: str) -> str:
    _without_controls(value)
    # Bytes, as NetworkManager counts them.
    if not (8 <= len(value.encode()) <= 63 or re.fullmatch(r"[0-9A-Fa-f]{64}", value)):
        raise ValueError("a password takes 8 to 63 characters, or 64 hexadecimal signs")
    return value


class ChooseNetworkIn(Schema):
    ssid: Annotated[str, AfterValidator(_ssid)]
    """Name of the network, taken as typed."""
    password: Annotated[str, AfterValidator(_password)] | None = None
    """Password, taken as typed; ``None`` for an open network."""
    hidden: bool = False
    """Whether the network does not announce its name."""


class ChosenOut(Schema):
    joining: bool
    """``True`` when the network is being tried, ``False`` when it was only saved."""


class JoinFailureOut(Schema):
    ssid: str
    """Name of the network."""
    reason: JoinReason
    """Why it could not be used."""


class SavedNetworkOut(Schema):
    id: str
    """Identifier of the name, for the removal."""
    ssid: str
    """Name of the network."""
    in_use: bool
    """Whether the Pi is on it: it cannot be removed then."""


class NetworksOut(Schema):
    saved: list[SavedNetworkOut]
    """The known networks, the one in use first, then by name."""
    setup_open: bool
    """Whether the setup Wi-Fi is open: a chosen network is then joined at once."""
    joining: str | None
    """Name of the network being tried."""
    last_failure: JoinFailureOut | None
    """The last failed choice, until the next one or a connection."""


class NearbyNetworkOut(Schema):
    id: str
    """Identifier of the name."""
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


class NearbyOut(Schema):
    networks: list[NearbyNetworkOut]
    """The networks of the last search, strongest first."""
    scanning: bool
    """Whether a search runs."""
