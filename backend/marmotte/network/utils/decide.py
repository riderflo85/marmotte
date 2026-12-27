"""When the setup Wi-Fi of the babyphone opens and closes: a pure decision (no Django, no asyncio, no clock)."""

from dataclasses import dataclass
from dataclasses import replace
from enum import StrEnum

from marmotte.network.constants import CABLE_LOST_S
from marmotte.network.constants import CABLE_ONLINE_S
from marmotte.network.constants import CONNECTING_GRACE_S
from marmotte.network.constants import RETRY_KNOWN_S
from marmotte.network.constants import SEARCH_S
from marmotte.network.constants import SETUP_OPEN_AFTER_S
from marmotte.network.constants import SETUP_OPEN_S
from marmotte.network.constants import UNTOUCHED_S


class CableState(StrEnum):
    """State of the Ethernet cable."""

    NONE = "none"
    """Unplugged, or without an address."""
    OFFLINE = "offline"
    """Without internet, also until the first test has answered."""
    ONLINE = "online"


class WifiState(StrEnum):
    """State of the Wi-Fi of the Pi."""

    OFF = "off"
    SEARCHING = "searching"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    SETUP = "setup"


class NetworkAction(StrEnum):
    """What to do with the Wi-Fi of the Pi."""

    KEEP = "keep"
    OPEN_SETUP = "open_setup"
    SEARCH = "search"
    WIFI_OFF = "wifi_off"


@dataclass(frozen=True)
class NetworkView:
    """What the Pi sees of its network at one instant."""

    uptime_s: float
    """Seconds since the boot."""
    cable: CableState
    """State of the cable."""
    wifi: WifiState
    """State of the Wi-Fi."""
    wifi_online: bool | None
    """Whether the joined Wi-Fi has internet; ``None`` until the test of this network has answered."""
    in_service: bool
    """Whether the parents have launched the sieste or the monitoring."""
    last_phone_s: float | None
    """Last instant a phone was connected to the setup Wi-Fi."""
    last_touch_s: float | None
    """Last gesture of a parent on the setup Wi-Fi."""
    known_seen: bool | None = None
    """Whether the searches with the setup Wi-Fi open see a known network; ``None`` when they cannot tell."""


@dataclass(frozen=True)
class NetworkMemory:
    """What the decision remembers from one instant to the next, kept across a restart of the web service."""

    boot_id: str
    """Boot this memory belongs to."""
    connected_once: bool = False
    """Whether the Pi has been connected since the boot."""
    cable_online_since_s: float | None = None
    """Since when the cable has internet without a break."""
    cable_lost_at_s: float | None = None
    """When the cable lost internet or was unplugged, until something replaces it."""
    wifi_lost_at_s: float | None = None
    """When the known Wi-Fi was lost, or last searched for."""
    alternating: bool = False
    """Whether the setup Wi-Fi alternates with searches."""
    phase_since_s: float = 0.0
    """Start of the current opening or search of the alternation."""


def opened(memory: NetworkMemory, uptime_s: float) -> NetworkMemory:
    """Return the memory after an opening of the setup Wi-Fi (every opening goes through here)."""
    return replace(memory, alternating=True, phase_since_s=uptime_s)


def decide(view: NetworkView, memory: NetworkMemory) -> tuple[NetworkAction, NetworkMemory]:
    """Return what to do with the Wi-Fi and the new memory: the first rule that applies wins."""
    now = view.uptime_s
    memory = _note_cable(view, memory)
    connected = replace(memory, connected_once=True, cable_lost_at_s=None, wifi_lost_at_s=None, alternating=False)
    grace_s = CONNECTING_GRACE_S if view.wifi == WifiState.CONNECTING else 0.0

    if memory.cable_online_since_s is not None:
        if now - memory.cable_online_since_s < CABLE_ONLINE_S:
            return NetworkAction.KEEP, memory
        return NetworkAction.KEEP if view.wifi == WifiState.OFF else NetworkAction.WIFI_OFF, connected
    if view.wifi == WifiState.CONNECTED:
        if view.cable == CableState.NONE or view.wifi_online:
            return NetworkAction.KEEP, connected
        if view.wifi_online is None:
            return NetworkAction.KEEP, memory
    if view.wifi == WifiState.SETUP:
        return _decide_setup(view, memory)
    if memory.alternating:
        return _open_after(SEARCH_S + grace_s, memory.phase_since_s, now, memory)
    lost_at_s = memory.cable_lost_at_s
    if view.cable == CableState.OFFLINE and lost_at_s is not None:
        if now - lost_at_s < CABLE_LOST_S:
            return NetworkAction.KEEP, memory
        return NetworkAction.SEARCH, replace(memory, alternating=True, phase_since_s=now)
    if lost_at_s is not None:
        if view.wifi == WifiState.OFF:
            return NetworkAction.SEARCH, memory
        return _open_after(CABLE_LOST_S + grace_s, lost_at_s, now, memory)
    if memory.connected_once:
        # NetworkManager blocks a network that broke during the key exchange: only an explicit search lifts that.
        wifi_lost_at_s = now if memory.wifi_lost_at_s is None else memory.wifi_lost_at_s
        if view.wifi == WifiState.SEARCHING and now - wifi_lost_at_s >= RETRY_KNOWN_S:
            return NetworkAction.SEARCH, replace(memory, wifi_lost_at_s=now)
        return NetworkAction.KEEP, replace(memory, wifi_lost_at_s=wifi_lost_at_s)
    return _open_after(SETUP_OPEN_AFTER_S + grace_s, 0.0, now, memory)


def _note_cable(view: NetworkView, memory: NetworkMemory) -> NetworkMemory:
    """Note since when the cable is online, and when it was lost."""
    if view.cable == CableState.ONLINE:
        if memory.cable_online_since_s is None:
            return replace(memory, cable_online_since_s=view.uptime_s)
        return memory
    was_lost = memory.cable_online_since_s is not None or view.cable == CableState.OFFLINE
    if was_lost and memory.cable_lost_at_s is None:
        memory = replace(memory, cable_lost_at_s=view.uptime_s)
    return replace(memory, cable_online_since_s=None)


def _decide_setup(view: NetworkView, memory: NetworkMemory) -> tuple[NetworkAction, NetworkMemory]:
    """Close the open setup Wi-Fi to search when nobody is there, or when nobody touches it and it matters.

    Untouched matters in service, and once the searches made with it open see a known network. Never while they see
    none.
    """
    if view.known_seen is False:
        return NetworkAction.KEEP, memory
    now = view.uptime_s
    deserted = now - max(memory.phase_since_s, view.last_phone_s or 0.0) >= SETUP_OPEN_S
    matters = view.in_service or view.known_seen is True
    untouched = matters and now - max(memory.phase_since_s, view.last_touch_s or 0.0) >= UNTOUCHED_S
    if deserted or untouched:
        return NetworkAction.SEARCH, replace(memory, phase_since_s=now)
    return NetworkAction.KEEP, memory


def _open_after(
    delay_s: float, since_s: float, now: float, memory: NetworkMemory
) -> tuple[NetworkAction, NetworkMemory]:
    """Open the setup Wi-Fi once ``delay_s`` have passed since ``since_s``."""
    if now - since_s < delay_s:
        return NetworkAction.KEEP, memory
    return NetworkAction.OPEN_SETUP, opened(memory, now)
