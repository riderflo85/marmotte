"""The network of the Pi: NetworkManager, asked through ``nmcli``, and ``iw`` for what it does not say.

``nmcli`` is never given ``-s``: it then shows no secret. A password only goes to the standard input of
``nmcli connection edit``; the output of that command repeats it, so it is never logged nor put in an error.
"""

import asyncio
import re
import shutil
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Mapping
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from marmotte.common.enums import WifiBand
from marmotte.network.constants import ETHERNET_INTERFACE
from marmotte.network.constants import SCAN_TIMEOUT_S
from marmotte.network.constants import SETUP_ADDRESS
from marmotte.network.constants import SETUP_PROFILE
from marmotte.network.constants import SETUP_SSID
from marmotte.network.constants import WIFI_INTERFACE
from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.command import RunCommand
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import AccessPoint
from marmotte.network.utils.nearby import network_id
from marmotte.network.utils.nmcli_output import DEVICE_FIELDS
from marmotte.network.utils.nmcli_output import PROFILE_FIELDS
from marmotte.network.utils.nmcli_output import SCAN_FIELDS
from marmotte.network.utils.nmcli_output import Device
from marmotte.network.utils.nmcli_output import Profile
from marmotte.network.utils.nmcli_output import parse_access_points
from marmotte.network.utils.nmcli_output import parse_band
from marmotte.network.utils.nmcli_output import parse_devices
from marmotte.network.utils.nmcli_output import parse_profiles

SCAN_COMMAND = ("nmcli", "-t", "-f", SCAN_FIELDS, "device", "wifi", "list", "ifname", WIFI_INTERFACE)
"""The access points of the Wi-Fi interface."""
IW = "/usr/sbin/iw"
"""``iw`` in full: ``/usr/sbin`` is not in the path of the service."""
COMMAND_TIMEOUT_S = 10.0
"""Longest time of a command that does not wait for the radio."""
SETUP_OPEN_WAIT_S = 20
"""Longest time ``nmcli`` waits for the setup Wi-Fi to open."""
WAIT_MARGIN_S = 5.0
"""Time left to ``nmcli`` to end by itself after its own ``-w``."""
WIFI_READY_POLL_S = 0.5
"""Time between two looks at an interface that was just turned on."""
WIFI_READY_TRIES = 20
"""Looks before giving up: 10 s in all."""
SETUP_DRAFT = f"{SETUP_PROFILE}-new"
"""Name of the setup profile while it is being made."""
SETUP_SETTINGS = {
    "connection.autoconnect": "no",
    "802-11-wireless.mode": "ap",
    "802-11-wireless.band": "bg",
    # Fixed: the Pi chose 13 by itself, which some phones bought outside Europe do not see.
    "802-11-wireless.channel": "6",
    "802-11-wireless.powersave": "2",
    "802-11-wireless-security.key-mgmt": "wpa-psk",
    "802-11-wireless-security.proto": "rsn",
    "802-11-wireless-security.pairwise": "ccmp",
    "802-11-wireless-security.group": "ccmp",
    "ipv4.method": "shared",
    "ipv4.addresses": f"{SETUP_ADDRESS}/24",
    "ipv6.method": "disabled",
}
"""The profile of the setup Wi-Fi, as tried on the Pi."""
CABLE_METRIC = "700"
"""Route metric that puts the cable behind the Wi-Fi (600)."""

OFF_STATES = (10, 20)
"""Unmanaged, unavailable."""
CONNECTED_STATE = 100
"""Activated."""
CONNECTING_STATES = range(40, CONNECTED_STATE)
"""From the preparation to the last check."""
UNKNOWN_PROFILE = 10
"""Exit code of ``nmcli`` for a profile or an active connection that does not exist."""
WAIT_EXPIRED = 3
"""Exit code of ``nmcli`` when its ``-w`` ran out: NetworkManager goes on with the attempt."""
REASONS = {
    "Secrets were required": JoinReason.WRONG_PASSWORD,
    "network could not be found": JoinReason.NOT_FOUND,
    "IP configuration could not be reserved": JoinReason.NO_ADDRESS,
}
"""Texts of ``nmcli`` in the first ``Error:`` line of a failed attempt."""


class NmcliControl:
    """The ``NetworkControl`` of the Pi. ``run`` and ``sleep`` are injected, so that a test starts nothing."""

    def __init__(
        self, run: RunCommand, run_dir: Path, sleep: Callable[[float], Awaitable[object]] = asyncio.sleep
    ) -> None:
        self._run = run
        self._sleep = sleep
        self._history_dir = run_dir / "nmcli-edit"
        """Where ``nmcli`` writes the lines typed to ``connection edit``, password included."""
        # A web service that was killed may have left it.
        shutil.rmtree(self._history_dir, ignore_errors=True)
        self._points: list[AccessPoint] = []
        """The access points of the last search."""

    # Commands.

    async def _exec(
        self,
        args: Sequence[str],
        what: str,
        *,
        stdin: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
    ) -> CommandResult:
        """Run a command, with a longest time. ``what`` names it in the errors, without its values."""
        timeout_s = COMMAND_TIMEOUT_S if timeout_s is None else timeout_s
        try:
            # The timeout cancels ``run``, which kills the process.
            async with asyncio.timeout(timeout_s):
                return await self._run(args, stdin, {"LC_ALL": "C.UTF-8", **(env or {})})
        except TimeoutError:
            raise NetworkUnavailable(f"{what} did not answer in {timeout_s:g} s") from None

    async def _checked(
        self, args: Sequence[str], what: str, *, also: int = 0, timeout_s: float | None = None
    ) -> CommandResult:
        """Run a command that must end with 0, or with ``also``."""
        result = await self._exec(args, what, timeout_s=timeout_s)
        if result.code not in (0, also):
            raise NetworkUnavailable(f"{what} failed (code {result.code})")
        return result

    async def _devices(self) -> dict[str, Device]:
        result = await self._checked(["nmcli", "-t", "-f", DEVICE_FIELDS, "device", "show"], "nmcli device show")
        return parse_devices(result.stdout)

    async def _setup_active(self) -> bool:
        device = (await self._devices()).get(WIFI_INTERFACE)
        return device is not None and device.connection == SETUP_PROFILE

    async def _show(self, uuids: Sequence[str]) -> CommandResult:
        args = ["nmcli", "--escape", "no", "-g", PROFILE_FIELDS, "connection", "show", *uuids]
        return await self._exec(args, "nmcli connection show")

    async def _profiles(self) -> list[Profile]:
        """The Wi-Fi profiles. Listed again once when one is removed between the list and the reading."""
        code = 0
        for _ in range(2):
            listed = await self._checked(
                ["nmcli", "-t", "-f", "UUID,TYPE", "connection", "show"], "nmcli connection show"
            )
            uuids = [line.split(":")[0] for line in listed.stdout.splitlines() if line.endswith(":802-11-wireless")]
            if not uuids:
                return []
            shown = await self._show(uuids)
            code = shown.code
            if code == 0:
                return parse_profiles(shown.stdout)
            if code != UNKNOWN_PROFILE:
                break
        raise NetworkUnavailable(f"nmcli connection show failed (code {code})")

    # Reading.

    async def read(self) -> NetworkReading:
        devices = await self._devices()
        cable = devices.get(ETHERNET_INTERFACE)
        device = devices.get(WIFI_INTERFACE)
        ssid = band = None
        if device is None or device.state in OFF_STATES:
            wifi = WifiState.OFF
        elif device.connection == SETUP_PROFILE and device.state <= CONNECTED_STATE:
            wifi = WifiState.SETUP
        elif device.state == CONNECTED_STATE and device.has_address:
            wifi = WifiState.CONNECTED
        elif device.state in CONNECTING_STATES or device.state == CONNECTED_STATE:
            wifi = WifiState.CONNECTING
        else:
            wifi = WifiState.SEARCHING
        if device is not None and wifi in (WifiState.CONNECTING, WifiState.CONNECTED) and device.uuid:
            shown = parse_profiles((await self._show([device.uuid])).stdout)
            ssid = (shown[0].ssid or None) if shown else None
        if wifi == WifiState.CONNECTED:
            band = await self._band()
        names = await self._checked(
            ["nmcli", "--escape", "no", "-g", "NAME", "connection", "show"], "nmcli connection show"
        )
        return NetworkReading(
            cable is not None and cable.has_address, wifi, ssid, band, SETUP_PROFILE in names.stdout.splitlines()
        )

    async def _band(self) -> WifiBand | None:
        """The band of the joined network; ``None`` when ``iw`` fails, the reading still holds."""
        try:
            result = await self._exec([IW, "dev", WIFI_INTERFACE, "link"], "iw link")
        except NetworkUnavailable:
            return None
        return parse_band(result.stdout) if result.code == 0 else None

    async def saved(self) -> list[SavedNetwork]:
        by_name: dict[str, list[Profile]] = {}
        for profile in await self._profiles():
            if profile.ssid and not profile.ap and not profile.unproven and profile.name != SETUP_PROFILE:
                by_name.setdefault(profile.ssid, []).append(profile)
        return [
            SavedNetwork(
                network_id(ssid),
                ssid,
                tuple(profile.uuid for profile in sorted(profiles, key=lambda profile: not profile.is_5ghz)),
                any(profile.hidden for profile in profiles),
            )
            for ssid, profiles in by_name.items()
        ]

    async def unproven(self) -> list[str]:
        return [profile.uuid for profile in await self._profiles() if profile.unproven]

    async def scan(self, *, rescan: bool) -> list[AccessPoint]:
        device = (await self._devices()).get(WIFI_INTERFACE)
        if device is None or device.state in OFF_STATES:
            return []
        result = await self._checked(
            [*SCAN_COMMAND, "--rescan", "yes" if rescan else "no"],
            "nmcli device wifi list",
            timeout_s=SCAN_TIMEOUT_S,
        )
        # The Pi also sees its own setup Wi-Fi, even some time after it closed.
        self._points = [point for point in parse_access_points(result.stdout) if point.ssid != SETUP_SSID]
        return self._points

    async def phones(self) -> int:
        # Joined to a network, the station listed is its box, not a phone.
        if not await self._setup_active():
            return 0
        result = await self._checked([IW, "dev", WIFI_INTERFACE, "station", "dump"], "iw station dump")
        return len(re.findall(r"^Station ", result.stdout, re.MULTILINE))

    # Profiles.

    async def create(self, ssid: str, password: str | None, *, hidden: bool, proven: bool) -> tuple[str, ...]:
        seen = [point.security.split() for point in self._points if point.ssid == ssid]
        wpa3_only = bool(seen) and all("WPA3" in s and "WPA2" not in s and "WPA1" not in s for s in seen)
        common = ["ifname", WIFI_INTERFACE, "802-11-wireless.ssid", ssid]
        common += ["connection.autoconnect", "no", "802-11-wireless.powersave", "2"]
        if hidden:
            common += ["802-11-wireless.hidden", "yes"]
        if password is not None:
            common += ["802-11-wireless-security.key-mgmt", "sae" if wpa3_only else "wpa-psk"]
        profiles = {
            f"marmotte {ssid} 5 GHz": ["802-11-wireless.band", "a", "connection.autoconnect-priority", "10"],
            f"marmotte {ssid}": ["connection.autoconnect-priority", "0", "connection.autoconnect-retries", "0"],
        }
        added: list[str] = []
        try:
            for name, own in profiles.items():
                added.append(await self._add(["con-name", name, *common, *own]))
                if password is not None:
                    await self._set_password(added[-1], password)
            # Only now: a profile without its password must never be tried.
            if proven:
                await self.prove(added)
        except BaseException:
            await self._discard(added, profiles)
            raise
        return tuple(added)

    async def _add(self, settings: Sequence[str]) -> str:
        """Add a Wi-Fi profile and return its identifier."""
        args = ["nmcli", "connection", "add", "type", "wifi", *settings]
        result = await self._checked(args, "nmcli connection add")
        found = re.search(r"\(([0-9a-f-]{36})\) successfully added", result.stdout)
        if found is None:
            raise NetworkUnavailable("nmcli connection add gave no identifier")
        return found[1]

    async def _discard(self, added: Sequence[str], names: Mapping[str, object]) -> None:
        """Delete what a failed ``create`` made, even a profile whose identifier was never read. Never raises."""
        uuids = list(added)
        with suppress(NetworkUnavailable):
            uuids += [p.uuid for p in await self._profiles() if p.name in names and p.unproven and p.uuid not in added]
        for uuid in uuids:
            # One that cannot be deleted stays unproven: the next start of the web service deletes it.
            with suppress(NetworkUnavailable):
                await self.delete([uuid])

    async def _set_password(self, uuid: str, password: str) -> None:
        # ``nmcli`` writes its history with loose rights: the folder is what protects it.
        try:
            self._history_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            raise NetworkUnavailable("the history folder of nmcli cannot be made") from None
        try:
            result = await self._exec(
                ["nmcli", "connection", "edit", uuid],
                "nmcli connection edit",
                stdin=f"set 802-11-wireless-security.psk\n{password}\nsave persistent\nquit\n",
                env={"XDG_CACHE_HOME": str(self._history_dir)},
            )
        finally:
            shutil.rmtree(self._history_dir, ignore_errors=True)
        # It ends with 0 even when nothing was saved. The password it echoes may itself hold "Error:": only the echo, as
        # seen on the Pi, is set aside. Any other copy counts, so a doubt is a failed save.
        output = f"{result.stdout}\n{result.stderr}".replace(f"Enter 'psk' value: {password}", "", 1)
        if result.code != 0 or "Error:" in output:
            raise NetworkUnavailable("nmcli connection edit did not save the password")

    async def create_setup(self, password: str, *, replace: bool) -> None:
        """Make the profile of the setup Wi-Fi. ``FileExistsError`` if there is one, unless ``replace``.

        It is made under another name and takes its own once complete, and only then does the old one go: a failure
        leaves what was there.
        """
        profiles = await self._profiles()
        old = [profile.uuid for profile in profiles if profile.name == SETUP_PROFILE]
        if old and not replace:
            raise FileExistsError(SETUP_PROFILE)
        # A run that was killed may have left one.
        await self.delete([profile.uuid for profile in profiles if profile.name == SETUP_DRAFT])
        uuid = None
        removing = False
        try:
            settings = [word for setting in SETUP_SETTINGS.items() for word in setting]
            own = ["ifname", WIFI_INTERFACE, "con-name", SETUP_DRAFT, "802-11-wireless.ssid", SETUP_SSID]
            uuid = await self._add([*own, *settings])
            await self._set_password(uuid, password)
            args = ["nmcli", "connection", "modify", uuid, "connection.id", SETUP_PROFILE]
            await self._checked(args, "nmcli connection modify")
            removing = True
            await self.delete(old)
        except BaseException:
            await self._discard_setup(uuid, old if removing else [])
            raise

    async def _discard_setup(self, uuid: str | None, removing: Sequence[str]) -> None:
        """Delete the new setup profile, unless the old ones being deleted are all gone. Never raises."""
        profiles: list[Profile] = []
        try:
            profiles = await self._profiles()
        except NetworkUnavailable:
            if removing:
                return
        # ``delete`` can fail after the fact: the new profile is then the only setup Wi-Fi left.
        if removing and not any(profile.uuid in removing for profile in profiles):
            return
        doomed = [uuid] if uuid else []
        doomed += [p.uuid for p in profiles if p.name == SETUP_DRAFT and p.uuid != uuid]
        for one in doomed:
            with suppress(NetworkUnavailable):
                await self.delete([one])

    async def prove(self, profiles: Sequence[str]) -> None:
        for uuid in profiles:
            args = ["nmcli", "connection", "modify", uuid, "connection.autoconnect", "yes"]
            await self._checked(args, "nmcli connection modify", also=UNKNOWN_PROFILE)

    async def delete(self, profiles: Sequence[str]) -> None:
        for uuid in profiles:
            args = ["nmcli", "connection", "delete", uuid]
            await self._checked(args, "nmcli connection delete", also=UNKNOWN_PROFILE)

    # Joining.

    def _seen_on_5ghz(self, ssid: str) -> bool:
        return any(point.ssid == ssid and point.freq_mhz >= 5000 for point in self._points)

    async def activate(self, profiles: Sequence[str], timeout_s: float) -> JoinReason | None:
        known = {profile.uuid: profile for profile in await self._profiles()}
        tried = sorted((known[uuid] for uuid in profiles if uuid in known), key=lambda profile: not profile.is_5ghz)
        if len(tried) > 1:
            tried = [profile for profile in tried if not profile.is_5ghz or self._seen_on_5ghz(profile.ssid)]
        clock = asyncio.get_running_loop().time
        deadline = clock() + timeout_s
        reason: JoinReason | None = JoinReason.FAILED
        for index, profile in enumerate(tried):
            left = deadline - clock()
            if left < 1:
                break
            share = timeout_s / 2 if profile.is_5ghz and index + 1 < len(tried) else left
            reason = await self._up(profile.uuid, max(1, round(share)))
            if reason in (None, JoinReason.WRONG_PASSWORD):
                break
        return reason

    async def _up(self, uuid: str, wait_s: int) -> JoinReason | None:
        """One attempt, that does not outlive its time in NetworkManager."""
        args = ["nmcli", "-w", str(wait_s), "connection", "up", uuid]
        try:
            result = await self._exec(args, "nmcli connection up", timeout_s=wait_s + WAIT_MARGIN_S)
        except BaseException:
            await self._abandon(uuid)
            raise
        if result.code == 0:
            return None
        if result.code == WAIT_EXPIRED:
            await self._abandon(uuid)
        error = next((line for line in result.stderr.splitlines() if line.startswith("Error:")), "")
        return next((reason for text, reason in REASONS.items() if text in error), JoinReason.FAILED)

    async def _abandon(self, uuid: str) -> None:
        """Stop an attempt still running in NetworkManager. Never raises."""
        with suppress(NetworkUnavailable):
            await self._exec(["nmcli", "connection", "down", uuid], "nmcli connection down")

    # The radio and the routes.

    async def open_setup(self) -> None:
        await self._checked(
            ["nmcli", "-w", str(SETUP_OPEN_WAIT_S), "connection", "up", "id", SETUP_PROFILE],
            "nmcli connection up",
            timeout_s=SETUP_OPEN_WAIT_S + WAIT_MARGIN_S,
        )

    async def close_setup(self) -> None:
        args = ["nmcli", "connection", "down", "id", SETUP_PROFILE]
        await self._checked(args, "nmcli connection down", also=UNKNOWN_PROFILE)

    async def set_wifi(self, on: bool, *, join_known: bool = True) -> None:
        # Unmanaged, not ``nmcli radio``: the service has no right to the latter.
        device_set = ["nmcli", "device", "set", WIFI_INTERFACE]
        await self._checked([*device_set, "managed", "yes" if on else "no"], "nmcli device set")
        if not on:
            return
        await self._checked([*device_set, "autoconnect", "yes" if join_known else "no"], "nmcli device set")
        for _ in range(WIFI_READY_TRIES):
            device = (await self._devices()).get(WIFI_INTERFACE)
            if device is not None and device.state not in OFF_STATES:
                return
            await self._sleep(WIFI_READY_POLL_S)

    async def prefer_wifi(self, prefer: bool) -> None:
        if prefer:
            args = ["nmcli", "device", "modify", ETHERNET_INTERFACE]
            args += ["ipv4.route-metric", CABLE_METRIC, "ipv6.route-metric", CABLE_METRIC]
            await self._checked(args, "nmcli device modify")
        else:
            await self._checked(["nmcli", "device", "reapply", ETHERNET_INTERFACE], "nmcli device reapply")
