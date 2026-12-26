"""What the web service asks of the network of the Pi: NetworkManager on the Pi, a simulation on the PC.

"Connected", and a working cable, mean that the interface has a local IPv4 address or a global IPv6 one, by the ranges
of ``marmotte/common/local_address.py``: a cable or a Wi-Fi without an address does not count.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from marmotte.common.enums import WifiBand
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import AccessPoint


class JoinReason(StrEnum):
    """Why a network chosen by a parent could not be used."""

    WRONG_PASSWORD = "wrong_password"  # noqa: S105 (a reason, not a password)
    NOT_FOUND = "not_found"
    NO_ADDRESS = "no_address"
    NO_INTERNET = "no_internet"
    FAILED = "failed"


@dataclass(frozen=True)
class SavedNetwork:
    """A network the Pi knows."""

    id: str
    """Identifier of the name (``network_id``)."""
    ssid: str
    """Name of the network."""
    profiles: tuple[str, ...]
    """Identifiers of its profiles, the 5 GHz one first."""
    hidden: bool
    """Whether the network does not announce its name."""


@dataclass(frozen=True)
class NetworkReading:
    """What the network of the Pi is at one instant."""

    ethernet: bool
    """Whether the cable has an address."""
    wifi: WifiState
    """State of the Wi-Fi; ``CONNECTED`` only with an address."""
    ssid: str | None
    """Name of the network joined or being joined; ``None`` otherwise, also with the setup Wi-Fi open."""
    band: WifiBand | None
    """Band of the joined network; ``None`` when none is."""
    setup_ready: bool
    """Whether the profile of the setup Wi-Fi exists."""


class NetworkUnavailable(Exception):  # noqa: N818 (names a state of the network, like the refusal code)
    """NetworkManager cannot be asked, or refused. The message never holds a password."""


class NetworkControl(Protocol):
    """The network of the Pi. Every method may raise ``NetworkUnavailable``.

    A profile is one saved way to join a network; its identifier is only meaningful to the object that gave it.
    """

    async def read(self) -> NetworkReading:
        """Return the state of the network now."""
        ...

    async def saved(self) -> list[SavedNetwork]:
        """Return the known Wi-Fi networks, one per name, hand-made profiles included.

        Neither the unproven profiles nor the setup Wi-Fi are listed.
        """
        ...

    async def scan(self, *, rescan: bool) -> list[AccessPoint]:
        """Return the access points around: after a new search with ``rescan``, else those of the last one.

        Nothing is seen with the Wi-Fi off. A search leaves an open setup Wi-Fi open, and its phones connected; the Pi's
        own setup Wi-Fi is never listed.
        """
        ...

    async def create(self, ssid: str, password: str | None, *, hidden: bool, proven: bool) -> tuple[str, ...]:
        """Add the two profiles of a network and return their identifiers.

        They are named ``marmotte <ssid> 5 GHz`` (5 GHz band only), then ``marmotte <ssid>`` (any band): ``unproven``
        relies on these names. ``password=None`` means an open network. A profile with ``proven=False`` is never joined
        by itself. On failure no profile is left behind.
        """
        ...

    async def prove(self, profiles: Sequence[str]) -> None:
        """Keep these profiles: they are saved, and may be joined by themselves.

        One that no longer exists is not an error.
        """
        ...

    async def activate(self, profiles: Sequence[str], timeout_s: float) -> JoinReason | None:
        """Try to join with these profiles; return ``None`` once connected, else why not.

        The Wi-Fi must be on and the setup Wi-Fi closed first (the caller calls ``close_setup``). A profile that no
        longer exists gives ``FAILED``. ``NO_INTERNET`` is never returned: the caller decides it. The 5 GHz profile goes
        first, with half of the time, only if the last search (kept in memory) saw this network on 5 GHz. A wrong
        password stops at once, without trying the other profile.
        """
        ...

    async def delete(self, profiles: Sequence[str]) -> None:
        """Delete these profiles; one that no longer exists is not an error."""
        ...

    async def unproven(self) -> list[str]:
        """Return the profiles never proven: only ones named ``marmotte …``, never a hand-made one nor the setup one."""
        ...

    async def open_setup(self) -> None:
        """Open the setup Wi-Fi, leaving the joined network.

        The Wi-Fi must be on first (the caller calls ``set_wifi(True)``).
        """
        ...

    async def close_setup(self) -> None:
        """Close the setup Wi-Fi; nothing to do when it is closed."""
        ...

    async def set_wifi(self, on: bool, *, join_known: bool = True) -> None:
        """Turn the Wi-Fi on or off, and set whether it joins the known networks by itself.

        Off also closes the setup Wi-Fi; on leaves an open one open (a web service that restarts must not cut a parent
        who is typing). Both are set at each call, so ``join_known=False`` lasts until the next one.
        With ``on``, return once the interface is ready to search, after 10 s at most.
        """
        ...

    async def prefer_wifi(self, prefer: bool) -> None:
        """Put the default route through the Wi-Fi ahead of the cable's, or give the cable its place back."""
        ...

    async def phones(self) -> int:
        """Return how many devices are connected to the setup Wi-Fi; 0 when it is closed."""
        ...


class InternetProbe(Protocol):
    """A way to know whether an interface reaches the internet."""

    async def reachable(self, interface: str) -> bool:
        """Return whether the internet answers through ``interface``."""
        ...
