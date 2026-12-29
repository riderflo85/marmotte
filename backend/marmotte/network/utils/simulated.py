"""The network of the PC: fictitious networks around, driven by the simulation file.

The saved network names live in the file, so ``manage.py simulate`` sees them. Passwords, unproven profiles and the
radio stay in the memory of the web process: a password is never written nor logged.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from itertools import count
from pathlib import Path

from marmotte.common.enums import WifiBand
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.network.constants import ETHERNET_INTERFACE
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import AccessPoint
from marmotte.network.utils.nearby import network_id

HOME_SSID = "Maison"
"""The home network: around only while ``home_wifi`` is on."""
BOX_SSID = "Livebox-1234"
"""The network that checks its password."""
BOX_PASSWORD = "marmotte-test"  # noqa: S105 (the password of a fictitious network)
"""The only password the box accepts."""
REFUSING_SSID = "Voisins"
"""The network that refuses every password, on 2.4 GHz only."""
VANISHING_SSID = "Cave"
"""The network that is listed but cannot be found when tried."""
OFFLINE_SSID = "Café"
"""The open network without internet."""
COMPANY_SSID = "Bureau"
"""The company network (802.1X), which the Pi cannot join."""

_NEARBY = tuple(
    AccessPoint(ssid, f"00:00:00:00:00:0{index}", channel, freq_mhz, rate, signal, security)
    for index, (ssid, channel, freq_mhz, rate, signal, security) in enumerate(
        (
            (HOME_SSID, 36, 5180, "270 Mbit/s", 90, "WPA2"),
            (BOX_SSID, 40, 5200, "270 Mbit/s", 70, "WPA2"),
            (REFUSING_SSID, 6, 2437, "130 Mbit/s", 50, "WPA2"),
            (VANISHING_SSID, 44, 5220, "130 Mbit/s", 40, "WPA2"),
            (OFFLINE_SSID, 48, 5240, "130 Mbit/s", 35, ""),
            (COMPANY_SSID, 52, 5260, "270 Mbit/s", 30, "WPA2 802.1X"),
        )
    )
)
"""The access points around, strongest first."""

_controls: dict[Path, SimulatedNetworkControl] = {}
"""The simulated network of each run folder, which the internet probe of the same process asks."""


@dataclass(frozen=True)
class _Profile:
    """A simulated profile."""

    ssid: str
    """Name of its network."""
    password: str | None = field(repr=False)
    """Password given at its creation."""
    hidden: bool
    """Whether the network does not announce its name."""
    proven: bool
    """Whether it is saved."""


def _around(state: SimulationState) -> list[AccessPoint]:
    """The access points in range."""
    return [point for point in _NEARBY if point.ssid != HOME_SSID or state.home_wifi]


def _refusal(state: SimulationState, profile: _Profile) -> JoinReason | None:
    """Why joining with ``profile`` fails, or ``None`` when it works."""
    if profile.ssid == VANISHING_SSID or profile.ssid not in [point.ssid for point in _around(state)]:
        return JoinReason.NOT_FOUND
    if profile.ssid == REFUSING_SSID or (profile.ssid == BOX_SSID and profile.password != BOX_PASSWORD):
        return JoinReason.WRONG_PASSWORD
    if profile.ssid == COMPANY_SSID:
        return JoinReason.FAILED
    return None


class SimulatedNetworkControl:
    """The ``NetworkControl`` of the PC. Every operation answers at once."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir
        self._profiles: dict[str, _Profile] = {}
        self._numbers = count(1)
        self._boot_id: str | None = None
        self._reset_radio()
        _controls[run_dir] = self

    def _reset_radio(self) -> None:
        self._on = True
        self._join_known = True
        self._setup = False
        self._chosen: str | None = None

    def _sync(self) -> SimulationState:
        """Read the file, and make the profiles follow it: a reboot, a name added or removed by someone else."""
        state = read_simulation(self._run_dir)
        if state.boot_id != self._boot_id:
            self._boot_id = state.boot_id
            self._reset_radio()
            self._profiles = {key: profile for key, profile in self._profiles.items() if profile.proven}
        self._profiles = {
            key: profile
            for key, profile in self._profiles.items()
            if not profile.proven or profile.ssid in state.saved_wifi
        }
        known = {profile.ssid for profile in self._profiles.values() if profile.proven}
        for ssid in state.saved_wifi:
            if ssid not in known:
                # Its password was never seen: it counts as the right one.
                for key in (f"marmotte {ssid} 5 GHz", f"marmotte {ssid}"):
                    self._profiles[key] = _Profile(ssid, BOX_PASSWORD, hidden=False, proven=True)
        return state

    def _save_names(self, state: SimulationState) -> None:
        """Write the names of the proven networks to the file."""
        names = tuple(dict.fromkeys(profile.ssid for profile in self._profiles.values() if profile.proven))
        write_simulation(self._run_dir, replace(state, saved_wifi=names))

    def _joined(self, state: SimulationState) -> str | None:
        """The network the Wi-Fi is on: the one activated, else a saved one it may join by itself."""
        joined = None
        if self._on and not self._setup:
            chosen = [profile for profile in self._profiles.values() if profile.ssid == self._chosen]
            if any(_refusal(state, profile) is None for profile in chosen):
                joined = self._chosen
            elif self._join_known:
                usable = {p.ssid for p in self._profiles.values() if p.proven and _refusal(state, p) is None}
                joined = next((point.ssid for point in _around(state) if point.ssid in usable), None)
        return joined

    def joined_ssid(self) -> str | None:
        """The network the Wi-Fi is on now."""
        return self._joined(self._sync())

    async def read(self) -> NetworkReading:
        state = self._sync()
        ssid = self._joined(state)
        if not self._on:
            wifi = WifiState.OFF
        elif self._setup:
            wifi = WifiState.SETUP
        elif ssid is None:
            wifi = WifiState.SEARCHING
        else:
            wifi = WifiState.CONNECTED
        # Every network that can be joined is on 5 GHz.
        band = WifiBand.GHZ_5 if wifi == WifiState.CONNECTED else None
        return NetworkReading(state.cable != "unplugged", wifi, ssid, band, setup_ready=True)

    async def saved(self) -> list[SavedNetwork]:
        self._sync()
        by_name: dict[str, list[str]] = {}
        for key, profile in self._profiles.items():
            if profile.proven:
                by_name.setdefault(profile.ssid, []).append(key)
        return [
            SavedNetwork(network_id(ssid), ssid, tuple(keys), any(self._profiles[key].hidden for key in keys))
            for ssid, keys in by_name.items()
        ]

    async def scan(self, *, rescan: bool) -> list[AccessPoint]:
        state = self._sync()
        return _around(state) if self._on else []

    async def create(self, ssid: str, password: str | None, *, hidden: bool, proven: bool) -> tuple[str, ...]:
        state = self._sync()
        # Numbered: new profiles of a saved name must not be the old ones, which get deleted afterwards.
        number = next(self._numbers)
        keys = (f"marmotte {ssid} 5 GHz #{number}", f"marmotte {ssid} #{number}")
        for key in keys:
            self._profiles[key] = _Profile(ssid, password, hidden=hidden, proven=proven)
        if proven:
            self._save_names(state)
        return keys

    async def prove(self, profiles: Sequence[str]) -> None:
        state = self._sync()
        for key in profiles:
            if key in self._profiles:
                self._profiles[key] = replace(self._profiles[key], proven=True)
        self._save_names(state)

    async def activate(self, profiles: Sequence[str], timeout_s: float) -> JoinReason | None:
        state = self._sync()
        tried = [self._profiles[key] for key in profiles if key in self._profiles]
        if not self._on or self._setup or not tried:
            return JoinReason.FAILED
        reason = _refusal(state, tried[0])
        self._chosen = tried[0].ssid if reason is None else None
        return reason

    async def delete(self, profiles: Sequence[str]) -> None:
        state = self._sync()
        for key in profiles:
            self._profiles.pop(key, None)
        self._save_names(state)

    async def unproven(self) -> list[str]:
        self._sync()
        return [key for key, profile in self._profiles.items() if not profile.proven]

    async def open_setup(self) -> None:
        self._sync()
        if not self._on:
            raise NetworkUnavailable("the Wi-Fi is off")
        self._setup = True
        self._chosen = None

    async def close_setup(self) -> None:
        self._sync()
        self._setup = False

    async def set_wifi(self, on: bool, *, join_known: bool = True) -> None:
        self._sync()
        self._on = on
        self._join_known = join_known
        if not on:
            self._setup = False
            self._chosen = None

    async def prefer_wifi(self, prefer: bool) -> None:
        """Nothing to do: the PC has no route to move."""

    async def phones(self) -> int:
        state = self._sync()
        return state.setup_phones if self._setup else 0


class SimulatedInternetProbe:
    """The ``InternetProbe`` of the PC: the cable follows the file, the Wi-Fi the network it is on,
    unless the file cuts the internet of the Wi-Fi.
    """

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir

    async def reachable(self, interface: str) -> bool:
        if interface == ETHERNET_INTERFACE:
            return read_simulation(self._run_dir).cable == "online"
        control = _controls.get(self._run_dir) or SimulatedNetworkControl(self._run_dir)
        return read_simulation(self._run_dir).wifi_internet and control.joined_ssid() not in (None, OFFLINE_SSID)
