"""A fake network, internet and clock for the tests of the watcher: nothing waits, nothing is asked for real."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import replace
from itertools import count

from marmotte.common.boot import BootReading
from marmotte.common.enums import WifiBand
from marmotte.network.constants import ETHERNET_INTERFACE
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import AccessPoint
from marmotte.network.utils.nearby import network_id

SECRET = "secret"  # noqa: S105 (a fictitious password)
"""The password of a network added without one given."""


class FakeClock:
    """A boot clock that only the fake ``sleep`` and the tests advance."""

    def __init__(self) -> None:
        self.boot_id = "boot"
        """Identifier of the boot."""
        self.uptime_s = 0.0
        """Seconds since the boot."""

    def read(self) -> BootReading:
        return BootReading(self.boot_id, self.uptime_s)

    async def sleep(self, seconds: float) -> None:
        self.uptime_s += seconds
        await asyncio.sleep(0)


@dataclass(frozen=True)
class FakeProfile:
    """A profile of the fake network."""

    ssid: str
    """Name of its network."""
    password: str | None
    """Password given at its creation."""
    proven: bool
    """Whether it is saved."""


@dataclass
class Hold:
    """A call that waits for the test."""

    entered: asyncio.Event
    """Set when the call starts to wait."""
    release: asyncio.Event
    """Set by the test to let it go on."""


class FakeNetworkControl:
    """A ``NetworkControl`` that notes its calls, in order; the networks around are set by the test."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        """Every call, internet tests included."""
        self.cable = False
        """Whether the cable has an address."""
        self.around: dict[str, int] = {}
        """Signal of the networks around."""
        self.passwords: dict[str, str | None] = {}
        """The password each network accepts."""
        self.hidden: set[str] = set()
        """Names of the saved networks that do not announce their name."""
        self.profiles: dict[str, FakeProfile] = {}
        self.on = True
        self.setup = False
        self.join_known = True
        self.joined: str | None = None
        self.connecting = False
        """Whether a connection is being made."""
        self.setup_ready = True
        self.phone_count = 0
        self.failing: set[str] = set()
        """Names of the calls that raise ``NetworkUnavailable``."""
        self.holds: dict[str, Hold] = {}
        self._numbers = count(1)

    def add(self, ssid: str, password: str | None = SECRET, *, signal: int = 50, saved: bool = False) -> None:
        """Put a network around, and save it if asked."""
        self.around[ssid] = signal
        self.passwords[ssid] = password
        if saved:
            self.save(ssid, password)

    def save(self, ssid: str, password: str | None = SECRET) -> None:
        self.profiles[f"marmotte {ssid}"] = FakeProfile(ssid, password, proven=True)

    def hold(self, name: str) -> Hold:
        """Make the call ``name`` wait until released."""
        self.holds[name] = Hold(asyncio.Event(), asyncio.Event())
        return self.holds[name]

    def names(self) -> list[object]:
        """The names of the calls that change something, in order."""
        return [call[0] for call in self.calls if call[0] not in ("read", "saved", "phones", "unproven")]

    async def call(self, name: str, *args: object) -> None:
        self.calls.append((name, *args))
        if held := self.holds.get(name):
            held.entered.set()
            await held.release.wait()
        if name in self.failing:
            raise NetworkUnavailable(f"{name} refused")

    async def read(self) -> NetworkReading:
        # What is read is the network when the call starts: a held reading comes back stale.
        if self.on and not self.setup and self.join_known and self.joined is None and not self.connecting:
            known = [
                profile.ssid
                for profile in self.profiles.values()
                if profile.proven and profile.ssid in self.around and self.passwords[profile.ssid] == profile.password
            ]
            self.joined = max(known, key=lambda ssid: self.around[ssid], default=None)
        if not self.on:
            wifi = WifiState.OFF
        elif self.setup:
            wifi = WifiState.SETUP
        elif self.connecting:
            wifi = WifiState.CONNECTING
        elif self.joined is None:
            wifi = WifiState.SEARCHING
        else:
            wifi = WifiState.CONNECTED
        band = WifiBand.GHZ_5 if wifi == WifiState.CONNECTED else None
        ssid = self.joined if wifi == WifiState.CONNECTED else None
        reading = NetworkReading(self.cable, wifi, ssid, band, self.setup_ready)
        await self.call("read")
        return reading

    async def saved(self) -> list[SavedNetwork]:
        await self.call("saved")
        by_name: dict[str, list[str]] = {}
        for key, profile in self.profiles.items():
            if profile.proven:
                by_name.setdefault(profile.ssid, []).append(key)
        return [
            SavedNetwork(network_id(ssid), ssid, tuple(keys), ssid in self.hidden) for ssid, keys in by_name.items()
        ]

    async def scan(self, *, rescan: bool) -> list[AccessPoint]:
        await self.call("scan")
        if not self.on:
            return []
        return [
            AccessPoint(ssid, "00:00:00:00:00:01", 36, 5180, "270 Mbit/s", signal, "WPA2")
            for ssid, signal in self.around.items()
        ]

    async def create(self, ssid: str, password: str | None, *, hidden: bool, proven: bool) -> tuple[str, ...]:
        await self.call("create", ssid, proven)
        number = next(self._numbers)
        keys = (f"marmotte {ssid} 5 GHz #{number}", f"marmotte {ssid} #{number}")
        for key in keys:
            self.profiles[key] = FakeProfile(ssid, password, proven)
        return keys

    async def prove(self, profiles: Sequence[str]) -> None:
        await self.call("prove", tuple(profiles))
        for key in profiles:
            self.profiles[key] = replace(self.profiles[key], proven=True)

    async def activate(self, profiles: Sequence[str], timeout_s: float) -> JoinReason | None:
        await self.call("activate", tuple(profiles), timeout_s)
        tried = [self.profiles[key] for key in profiles if key in self.profiles]
        self.joined = None
        if not tried or tried[0].ssid not in self.around:
            return JoinReason.NOT_FOUND
        if self.passwords[tried[0].ssid] != tried[0].password:
            return JoinReason.WRONG_PASSWORD
        self.joined = tried[0].ssid
        return None

    async def delete(self, profiles: Sequence[str]) -> None:
        await self.call("delete", tuple(profiles))
        for key in profiles:
            self.profiles.pop(key, None)
        if self.joined not in {profile.ssid for profile in self.profiles.values()}:
            self.joined = None

    async def unproven(self) -> list[str]:
        await self.call("unproven")
        return [key for key, profile in self.profiles.items() if not profile.proven]

    async def open_setup(self) -> None:
        await self.call("open_setup")
        self.setup = True
        self.joined = None

    async def close_setup(self) -> None:
        await self.call("close_setup")
        self.setup = False

    async def set_wifi(self, on: bool, *, join_known: bool = True) -> None:
        await self.call("set_wifi", on, join_known)
        self.on, self.join_known = on, join_known
        if not on:
            self.setup = False
            self.joined = None

    async def prefer_wifi(self, prefer: bool) -> None:
        await self.call("prefer_wifi", prefer)

    async def phones(self) -> int:
        await self.call("phones")
        return self.phone_count


class FakeInternetProbe:
    """An ``InternetProbe``: the cable and each Wi-Fi network reach the internet or not."""

    def __init__(self, control: FakeNetworkControl) -> None:
        self._control = control
        self.cable_online = True
        self.online: set[str] = set()
        """Names of the Wi-Fi networks with internet."""

    async def reachable(self, interface: str) -> bool:
        await self._control.call("test", interface)
        if interface == ETHERNET_INTERFACE:
            return self._control.cable and self.cable_online
        return self._control.joined in self.online
