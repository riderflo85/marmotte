import asyncio
import logging
from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.common.enums import WifiBand
from marmotte.common.simulation import SIMULATION_FILE_NAME
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import WifiKind
from marmotte.network.utils.nearby import group_access_points
from marmotte.network.utils.simulated import SimulatedInternetProbe
from marmotte.network.utils.simulated import SimulatedNetworkControl


def _set(run_dir: Path, **changes: object) -> None:
    """Change fields of the simulation file."""
    write_simulation(run_dir, replace(read_simulation(run_dir), **changes))


def _read(control: SimulatedNetworkControl) -> NetworkReading:
    return asyncio.run(control.read())


def _saved(control: SimulatedNetworkControl) -> list[str]:
    return [network.ssid for network in asyncio.run(control.saved())]


def _join(control: SimulatedNetworkControl, ssid: str, password: str | None = None) -> JoinReason | None:
    """Add ``ssid`` without proving it, then try it."""

    async def attempt() -> JoinReason | None:
        profiles = await control.create(ssid, password, hidden=False, proven=False)
        return await control.activate(profiles, 60.0)

    return asyncio.run(attempt())


class TestSimulatedNetworkControl:
    def test_starts_at_home(self, tmp_path: Path) -> None:
        """At first the cable has internet and the Wi-Fi has joined the home network by itself."""
        # WHEN
        reading = _read(SimulatedNetworkControl(tmp_path))
        # THEN
        assert reading == NetworkReading(True, WifiState.CONNECTED, "Maison", WifiBand.GHZ_5, True)

    def test_read_follows_the_file(self, tmp_path: Path) -> None:
        """An unplugged cable and an absent home Wi-Fi are seen at the next reading."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        _read(control)
        # WHEN
        _set(tmp_path, cable="unplugged", home_wifi=False)
        reading = _read(control)
        # THEN
        assert reading == NetworkReading(False, WifiState.SEARCHING, None, None, True)

    def test_scan(self, tmp_path: Path) -> None:
        """The networks around, the home one only while it is there."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        # WHEN
        networks = group_access_points(asyncio.run(control.scan(rescan=True)), ())
        _set(tmp_path, home_wifi=False)
        away = group_access_points(asyncio.run(control.scan(rescan=True)), ())
        # THEN
        kinds = {network.ssid: network.kind for network in networks}
        assert kinds == {
            "Maison": WifiKind.PASSWORD,
            "Livebox-1234": WifiKind.PASSWORD,
            "Voisins": WifiKind.PASSWORD,
            "Cave": WifiKind.PASSWORD,
            "Café": WifiKind.OPEN,
            "Bureau": WifiKind.UNSUPPORTED,
        }
        assert [network.ssid for network in networks if not network.has_5ghz] == ["Voisins"]
        assert "Maison" not in [network.ssid for network in away]

    @pytest.mark.parametrize(
        ("ssid", "password", "reason"),
        [
            ("Maison", "anything-goes", None),
            ("Livebox-1234", "marmotte-test", None),
            ("Livebox-1234", " marmotte-test", JoinReason.WRONG_PASSWORD),
            ("Voisins", "marmotte-test", JoinReason.WRONG_PASSWORD),
            ("Cave", "marmotte-test", JoinReason.NOT_FOUND),
            ("Inconnu", "marmotte-test", JoinReason.NOT_FOUND),
            ("Café", None, None),
            ("Bureau", "marmotte-test", JoinReason.FAILED),
        ],
    )
    def test_each_network_gives_its_reason(
        self, tmp_path: Path, ssid: str, password: str | None, reason: JoinReason | None
    ) -> None:
        """Each network of the simulation is joined, or refused with its own reason."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        # WHEN
        result = _join(control, ssid, password)
        # THEN
        assert result is reason
        assert (_read(control).ssid == ssid) is (reason is None)

    def test_unproven_then_proven(self, tmp_path: Path) -> None:
        """A network that is not proven yet is neither saved nor in the file until it is proven."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        # WHEN
        profiles = asyncio.run(control.create("Café", None, hidden=False, proven=False))
        unproven = asyncio.run(control.unproven())
        before = _saved(control)
        asyncio.run(control.prove(profiles))
        # THEN
        assert unproven == list(profiles)
        assert all(profile.startswith("marmotte ") for profile in profiles)
        assert before == ["Maison"]
        assert _saved(control) == ["Maison", "Café"]
        assert read_simulation(tmp_path).saved_wifi == ("Maison", "Café")
        assert asyncio.run(control.unproven()) == []

    def test_new_password_replaces_the_old_profiles(self, tmp_path: Path) -> None:
        """Proving new profiles of a saved name then deleting the old ones keeps the network saved."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        [old] = asyncio.run(control.saved())
        # WHEN
        new = asyncio.run(control.create("Maison", "another-one", hidden=True, proven=False))
        asyncio.run(control.prove(new))
        asyncio.run(control.delete(old.profiles))
        # THEN
        [network] = asyncio.run(control.saved())
        assert (network.profiles, network.hidden) == (new, True)

    def test_delete(self, tmp_path: Path) -> None:
        """A deleted network is no longer saved nor joined."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        [network] = asyncio.run(control.saved())
        # WHEN
        asyncio.run(control.delete(network.profiles))
        # THEN
        assert _saved(control) == []
        assert read_simulation(tmp_path).saved_wifi == ()
        assert _read(control).wifi is WifiState.SEARCHING

    def test_password_is_never_written_nor_logged(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """The password stays in the memory of the object: not in the simulation file, not in the logs."""
        # GIVEN
        caplog.set_level(logging.DEBUG)
        control = SimulatedNetworkControl(tmp_path)
        # WHEN
        asyncio.run(control.create("Livebox-1234", "top-secret-word", hidden=False, proven=True))
        # THEN
        assert "top-secret-word" not in (tmp_path / SIMULATION_FILE_NAME).read_text(encoding="utf-8")
        assert "top-secret-word" not in caplog.text

    def test_wifi_off_and_without_joining(self, tmp_path: Path) -> None:
        """An off Wi-Fi sees nothing; without the right to join alone it stays searching, until the next call."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        # WHEN
        asyncio.run(control.set_wifi(False))
        off = _read(control).wifi
        seen_off = asyncio.run(control.scan(rescan=True))
        asyncio.run(control.set_wifi(True, join_known=False))
        alone = _read(control).wifi
        asyncio.run(control.set_wifi(True))
        # THEN
        assert (off, seen_off, alone) == (WifiState.OFF, [], WifiState.SEARCHING)
        assert _read(control).wifi is WifiState.CONNECTED

    def test_setup_wifi_and_reboot(self, tmp_path: Path) -> None:
        """The setup Wi-Fi counts its phone; a reboot closes it and forgets the unproven profiles."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        _set(tmp_path, setup_phones=1)
        closed = asyncio.run(control.phones())
        asyncio.run(control.create("Café", None, hidden=False, proven=False))
        # WHEN
        asyncio.run(control.open_setup())
        opened = (_read(control).wifi, asyncio.run(control.phones()))
        write_simulation(tmp_path, new_boot(read_simulation(tmp_path)))
        # THEN
        assert closed == 0
        assert opened == (WifiState.SETUP, 1)
        assert _read(control).wifi is WifiState.CONNECTED
        assert asyncio.run(control.unproven()) == []

    def test_activate_and_open_setup_keep_the_contract(self, tmp_path: Path) -> None:
        """No join with the setup Wi-Fi open or without profile, no setup Wi-Fi with the Wi-Fi off."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        profiles = asyncio.run(control.create("Café", None, hidden=False, proven=False))
        # WHEN
        asyncio.run(control.open_setup())
        with_setup = asyncio.run(control.activate(profiles, 60.0))
        still = _read(control).wifi
        asyncio.run(control.close_setup())
        gone = asyncio.run(control.activate(["marmotte Parti"], 60.0))
        asyncio.run(control.set_wifi(False))
        # THEN
        assert (with_setup, still, gone) == (JoinReason.FAILED, WifiState.SETUP, JoinReason.FAILED)
        with pytest.raises(NetworkUnavailable):
            asyncio.run(control.open_setup())


class TestSimulatedInternetProbe:
    def test_cable_and_wifi(self, tmp_path: Path) -> None:
        """The cable has internet when "online"; the Wi-Fi has it unless it is on the open café network."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        probe = SimulatedInternetProbe(tmp_path)

        def reachable(interface: str) -> bool:
            return asyncio.run(probe.reachable(interface))

        # WHEN
        _read(control)
        at_home = (reachable("eth0"), reachable("wlan0"))
        _set(tmp_path, cable="offline")
        _join(control, "Café")
        # THEN
        assert at_home == (True, True)
        assert (reachable("eth0"), reachable("wlan0")) == (False, False)

    def test_answers_for_the_wifi_of_now(self, tmp_path: Path) -> None:
        """The Wi-Fi answer is the current one, without any reading of the network in between."""
        # GIVEN
        control = SimulatedNetworkControl(tmp_path)
        probe = SimulatedInternetProbe(tmp_path)

        def reachable() -> bool:
            return asyncio.run(probe.reachable("wlan0"))

        # WHEN
        first = reachable()
        asyncio.run(control.set_wifi(False))
        off = reachable()
        asyncio.run(control.set_wifi(True))
        asyncio.run(control.open_setup())
        setup = reachable()
        asyncio.run(control.close_setup())
        [network] = asyncio.run(control.saved())
        asyncio.run(control.delete(network.profiles))
        deleted = reachable()
        _set(tmp_path, saved_wifi=("Maison",))
        added = reachable()
        _set(tmp_path, home_wifi=False)
        away = reachable()
        # THEN
        assert (first, off, setup, deleted, added, away) == (True, False, False, False, True, False)

    def test_wifi_internet_off_leaves_the_cable(self, tmp_path: Path) -> None:
        """``wifi_internet`` cuts the internet of the Wi-Fi only."""
        # GIVEN
        write_simulation(tmp_path, replace(read_simulation(tmp_path), wifi_internet=False))
        probe = SimulatedInternetProbe(tmp_path)

        async def scenario() -> None:
            # WHEN / THEN
            assert await probe.reachable("eth0")
            assert not await probe.reachable("wlan0")

        asyncio.run(scenario())
