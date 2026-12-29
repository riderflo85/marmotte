import asyncio
import logging
from collections.abc import Callable
from collections.abc import Coroutine
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import WifiBand
from marmotte.network.tests.fakes import FakeClock
from marmotte.network.tests.fakes import FakeInternetProbe
from marmotte.network.tests.fakes import FakeNetworkControl
from marmotte.network.tests.fakes import FakeProfile
from marmotte.network.tests.fakes import Hold
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.decide import NetworkMemory
from marmotte.network.utils.internet import TcpInternetProbe
from marmotte.network.utils.memory import read_memory
from marmotte.network.utils.memory import write_memory
from marmotte.network.utils.nearby import network_id
from marmotte.network.utils.watcher import JoinFailure
from marmotte.network.utils.watcher import NetworkStatus
from marmotte.network.utils.watcher import NetworkWatcher

HOME = "Maison"
BOX = "Livebox-1234"
OTHERS = "Voisins"
PASSWORD = ' s3cr"et #\\ '  # noqa: S105 (a fictitious password)


class Rig:
    """A watcher on the fake network."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.clock = FakeClock()
        self.control = FakeNetworkControl()
        self.probe = FakeInternetProbe(self.control)
        self.in_service = False
        self.watcher = self.new_watcher()

    def new_watcher(self) -> NetworkWatcher:
        """A watcher as a restarted web service makes it."""

        async def in_service() -> bool:
            return self.in_service

        self.watcher = NetworkWatcher(self.control, self.probe, self.clock, self.run_dir, in_service, self.clock.sleep)
        return self.watcher

    async def idle(self) -> None:
        """Wait for the running operation."""
        while (operation := self.watcher._operation) is not None:
            await asyncio.wait({operation})

    async def round(self) -> None:
        await self.watcher.tick()
        await self.idle()

    async def rounds(self, seconds: float) -> None:
        """One round every 5 seconds for ``seconds``."""
        end = self.clock.uptime_s + seconds
        while self.clock.uptime_s < end:
            await self.round()
            self.clock.uptime_s += 5

    async def until(self, done: Callable[[], object], limit_s: float = 3000) -> float:
        """Run rounds until ``done``; return the instant."""
        end = self.clock.uptime_s + limit_s
        while not done():
            assert self.clock.uptime_s < end, self.control.names()
            await self.rounds(5)
        return self.clock.uptime_s

    async def open_setup(self) -> None:
        """A Pi that has nothing to join opens its Wi-Fi."""
        await self.until(lambda: self.control.setup)
        self.control.calls.clear()

    async def start(self) -> None:
        """The preparation, then a first round that decides."""
        await self.round()
        await self.round()
        self.control.calls.clear()


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def run(scenario: Callable[[], Coroutine[Any, Any, None]]) -> None:
    async def limited() -> None:
        await asyncio.wait_for(scenario(), 5)

    asyncio.run(limited())


def refusal_of(error: pytest.ExceptionInfo[ActionRefused]) -> RefusalCode:
    return error.value.code


def last_set_wifi(control: FakeNetworkControl) -> tuple[object, ...]:
    return [call for call in control.calls if call[0] == "set_wifi"][-1]


def hide_a_saved_network(rig: Rig) -> None:
    """A search cannot tell whether it is around: the setup Wi-Fi closes to try it."""
    rig.control.save(HOME)
    rig.control.hidden.add(HOME)


class TestNetworkWatcherState:
    def test_unknown_before_the_first_reading(self, rig: Rig) -> None:
        """Nothing is known, and nothing is accepted, before a first round."""

        async def scenario() -> None:
            # WHEN
            status = rig.watcher.status()
            with pytest.raises(ActionRefused) as choice:
                await rig.watcher.choose(BOX, None)
            with pytest.raises(ActionRefused) as removal:
                await rig.watcher.remove(network_id(BOX))
            with pytest.raises(ActionRefused) as search:
                rig.watcher.scan()
            await rig.watcher.wipe()
            # THEN
            assert status == NetworkStatus(ComponentStatus.UNKNOWN, NetworkLink.NONE, None, None)
            assert {refusal_of(choice), refusal_of(removal), refusal_of(search)} == {RefusalCode.NETWORK_UNAVAILABLE}
            assert rig.control.calls == []

        run(scenario)

    @pytest.mark.parametrize(
        ("cable", "cable_online", "wifi", "wifi_online", "link", "status"),
        [
            (True, True, False, False, NetworkLink.ETHERNET, ComponentStatus.OK),
            (True, True, True, True, NetworkLink.ETHERNET, ComponentStatus.OK),
            (True, False, True, True, NetworkLink.WIFI, ComponentStatus.OK),
            (True, False, True, False, NetworkLink.ETHERNET, ComponentStatus.OK),
            (False, False, True, False, NetworkLink.WIFI, ComponentStatus.OK),
            (False, False, False, False, NetworkLink.NONE, ComponentStatus.FAILED),
        ],
    )
    def test_status_and_link(
        self,
        rig: Rig,
        cable: bool,
        cable_online: bool,
        wifi: bool,
        wifi_online: bool,
        link: NetworkLink,
        status: ComponentStatus,
    ) -> None:
        """The link says how the Pi is reached; the Wi-Fi joined is named whatever the link."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = cable, cable_online
        if wifi:
            rig.control.add(HOME, saved=True)
        if wifi_online:
            rig.probe.online.add(HOME)

        async def scenario() -> None:
            # WHEN
            await rig.start()
            seen = rig.watcher.status()
            # THEN
            band = WifiBand.GHZ_5 if wifi else None
            assert seen == NetworkStatus(status, link, HOME if wifi else None, band)

        run(scenario)

    def test_the_setup_wifi_wins_over_the_cable(self, rig: Rig) -> None:
        """With the setup Wi-Fi open the link is ``setup`` and the status failed, even with a cable."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            # WHEN
            await rig.open_setup()
            # THEN
            status = rig.watcher.status()
            assert (status.link, status.status, rig.watcher.setup_open) == (
                NetworkLink.SETUP,
                ComponentStatus.FAILED,
                True,
            )

        run(scenario)

    def test_forget_cancels_and_falls_back_to_unknown(self, rig: Rig) -> None:
        """A web service that loses its lock stops its operation without cleaning, and knows nothing."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            await rig.watcher.choose(BOX, PASSWORD)
            await held.entered.wait()
            rig.control.calls.clear()
            # WHEN
            rig.watcher.forget()
            await rig.idle()
            # THEN
            assert rig.watcher.status().status == ComponentStatus.UNKNOWN
            assert rig.watcher.joining is None
            assert rig.control.calls == []
            with pytest.raises(ActionRefused):
                rig.watcher.scan()

        run(scenario)

    def test_unavailable_network_is_unknown_and_logged_once_a_minute(
        self, rig: Rig, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A NetworkManager that does not answer: unknown, one line a minute, and the next round tries again."""

        async def scenario() -> None:
            await rig.start()
            rig.control.failing.add("read")
            # WHEN
            await rig.rounds(60)
            unknown = rig.watcher.status().status
            first_minute = len(caplog.records)
            await rig.rounds(5)
            rig.control.failing.clear()
            await rig.rounds(5)
            # THEN
            assert unknown == ComponentStatus.UNKNOWN
            assert (first_minute, len(caplog.records)) == (1, 2)
            assert rig.watcher.status().status == ComponentStatus.FAILED

        run(scenario)

    def test_an_unexpected_error_is_logged_and_frees_the_place(
        self, rig: Rig, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A bug in an operation is logged with its traceback, and another operation may start."""

        async def broken(*, rescan: bool) -> list[Any]:
            raise RuntimeError("bug")

        async def scenario() -> None:
            await rig.start()
            rig.control.scan = broken
            # WHEN
            rig.watcher.scan()
            await rig.idle()
            # THEN
            assert [record.exc_info is not None for record in caplog.records] == [True]
            assert not rig.watcher.scanning

        run(scenario)


class TestNetworkWatcherRound:
    def test_without_the_setup_profile_nothing_changes(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """A PC under Linux, or a Pi badly prepared, keeps its network, cable included."""
        # GIVEN
        rig.control.setup_ready = False
        rig.control.cable = True
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            # WHEN
            await rig.rounds(1200)
            await rig.watcher.wipe()
            # THEN
            assert rig.control.names() == []
            assert len(caplog.records) == 1
            assert rig.watcher.status().status == ComponentStatus.OK
            for action in (
                lambda: rig.watcher.choose(BOX, None),
                lambda: rig.watcher.remove(network_id(HOME)),
            ):
                with pytest.raises(ActionRefused) as error:
                    await action()
                assert refusal_of(error) == RefusalCode.NETWORK_UNAVAILABLE
            with pytest.raises(ActionRefused):
                rig.watcher.scan()

        run(scenario)

    def test_start_removes_unproven_profiles(self, rig: Rig) -> None:
        """What a web service stopped during a try left is deleted, then the Wi-Fi is given back."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.profiles["marmotte Voisins"] = FakeProfile(OTHERS, "x", proven=False)

        async def scenario() -> None:
            # WHEN
            await rig.round()
            # THEN
            assert rig.control.names() == ["delete", "set_wifi"]
            assert list(rig.control.profiles) == [f"marmotte {HOME}"]
            assert last_set_wifi(rig.control) == ("set_wifi", True, True)

        run(scenario)

    def test_failed_preparation_is_done_again_and_blocks_a_choice(self, rig: Rig) -> None:
        """The preparation is an operation: busy meanwhile, redone at the next round if it failed."""

        async def scenario() -> None:
            held = rig.control.hold("delete")
            rig.control.failing.add("set_wifi")
            await rig.watcher.tick()
            await held.entered.wait()
            with pytest.raises(ActionRefused) as error:
                await rig.watcher.choose(BOX, None)
            assert refusal_of(error) == RefusalCode.NETWORK_BUSY
            held.release.set()
            await rig.idle()
            rig.control.failing.clear()
            rig.control.holds.clear()
            rig.control.calls.clear()
            # WHEN
            await rig.round()
            # THEN
            assert rig.control.names() == ["delete", "set_wifi"]

        run(scenario)

    def test_a_delete_that_always_fails_does_not_stop_the_preparation(
        self, rig: Rig, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Leftovers that cannot be deleted are logged, and the setup Wi-Fi still opens."""
        # GIVEN
        rig.control.failing.add("delete")

        async def scenario() -> None:
            # WHEN
            await rig.until(lambda: rig.control.setup, limit_s=100)
            # THEN
            assert rig.control.names().count("delete") == 1
            assert "delete refused" in caplog.text

        run(scenario)

    def test_a_refused_route_is_a_failed_test_in_a_round(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """The state stays known, decisions go on, and the refusal is logged once a minute."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)
        rig.control.failing.add("prefer_wifi")

        async def scenario() -> None:
            # WHEN
            await rig.rounds(60)
            # THEN
            assert rig.watcher.status().link == NetworkLink.ETHERNET
            assert ("test", "wlan0") not in rig.control.calls
            assert caplog.text.count("prefer_wifi refused") == 1
            await rig.until(lambda: rig.control.setup)

        run(scenario)

    def test_a_reading_older_than_an_operation_is_not_the_state(self, rig: Rig) -> None:
        """A round reads, an operation starts and ends, the reading comes back: the state is the operation's."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("read")
            stale = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            rig.control.holds.clear()
            await rig.watcher.wipe()
            # WHEN
            held.release.set()
            await stale
            # THEN
            assert rig.watcher.status().link == NetworkLink.SETUP

        run(scenario)

    def test_a_test_across_an_operation_is_thrown_away(self, rig: Rig) -> None:
        """A choice during the test through the Wi-Fi: its answer is not noted."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            await rig.start()
            rig.control.add(HOME, saved=True)
            rig.probe.online.add(HOME)
            held = rig.control.hold("test")
            round_ = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            assert rig.control.calls[-1] == ("test", "wlan0")
            await rig.watcher.choose(BOX, PASSWORD)
            # WHEN
            held.release.set()
            await round_
            # THEN
            assert rig.watcher.status().link == NetworkLink.ETHERNET

        run(scenario)

    @pytest.mark.parametrize("first_online", [False, True])
    def test_another_network_is_tested_again_at_once(self, rig: Rig, first_online: bool) -> None:
        """The answer of the network left behind says nothing about the one joined now."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME if first_online else BOX)

        async def scenario() -> None:
            await rig.start()
            rig.control.calls.clear()
            # WHEN
            rig.control.add(BOX, saved=True)
            rig.control.joined = BOX
            await rig.round()
            # THEN
            assert ("test", "wlan0") in rig.control.calls
            expected = NetworkLink.ETHERNET if first_online else NetworkLink.WIFI
            assert rig.watcher.status().link == expected

        run(scenario)

    def test_a_restart_does_not_cut_a_parent_who_types(self, rig: Rig) -> None:
        """The restart counts as a gesture: in service, the setup Wi-Fi stays 10 more minutes."""
        # GIVEN
        rig.in_service = True
        rig.control.phone_count = 1
        hide_a_saved_network(rig)

        async def scenario() -> None:
            await rig.open_setup()
            rig.clock.uptime_s += 500
            rig.new_watcher()
            restart = rig.clock.uptime_s
            # WHEN
            closed_at = await rig.until(lambda: not rig.control.setup)
            # THEN
            assert 600 <= closed_at - restart <= 610

        run(scenario)

    def test_a_touch_keeps_the_setup_wifi_open(self, rig: Rig) -> None:
        """In service, only a gesture of a parent keeps the setup Wi-Fi open past 10 minutes."""
        # GIVEN
        rig.in_service = True
        rig.control.phone_count = 1
        hide_a_saved_network(rig)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.rounds(400)
            rig.watcher.touch()
            touched = rig.clock.uptime_s
            # WHEN
            closed_at = await rig.until(lambda: not rig.control.setup)
            # THEN
            assert 600 <= closed_at - touched <= 610

        run(scenario)

    def test_a_phone_keeps_the_setup_wifi_open(self, rig: Rig) -> None:
        """Nothing in service, a connected phone keeps the setup Wi-Fi open; 5 minutes after it left, it closes."""
        # GIVEN
        rig.control.phone_count = 1
        hide_a_saved_network(rig)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.rounds(1200)
            assert rig.control.setup
            rig.control.phone_count = 0
            left = rig.clock.uptime_s
            # WHEN
            closed_at = await rig.until(lambda: not rig.control.setup)
            # THEN
            assert 295 <= closed_at - left <= 305

        run(scenario)

    def test_memory_is_written_only_when_it_changes(self, rig: Rig) -> None:
        """A round that learns nothing leaves the file alone."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.rounds(100)
            path = rig.run_dir / "network.json"
            before = path.stat().st_mtime_ns
            # WHEN
            await rig.rounds(100)
            # THEN
            assert path.stat().st_mtime_ns == before
            assert read_memory(rig.run_dir, "boot").connected_once

        run(scenario)

    def test_cable_online_turns_the_wifi_off(self, rig: Rig) -> None:
        """After a minute of internet by the cable: the route back to the cable, then the radio off."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.start()
            # WHEN
            await rig.until(lambda: not rig.control.on)
            # THEN
            changes = [call for call in rig.control.calls if call[0] != "test"]
            changes = [call for call in changes if call[0] in ("prefer_wifi", "set_wifi")]
            assert changes == [("prefer_wifi", False), ("set_wifi", False, True)]

        run(scenario)

    def test_internet_is_tested_every_30_seconds(self, rig: Rig) -> None:
        """The cable and the Wi-Fi are tested at once, then every 30 s, the route put by the Wi-Fi each time."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            await rig.round()
            assert [call for call in rig.control.calls if call[0] == "test"] == [("test", "eth0"), ("test", "wlan0")]
            await rig.round()
            rig.control.calls.clear()
            # WHEN
            await rig.rounds(95)
            # THEN
            names = [call for call in rig.control.calls if call[0] in ("test", "prefer_wifi")]
            assert names.count(("test", "eth0")) == 3
            assert names.count(("test", "wlan0")) == 3
            assert names.index(("prefer_wifi", True)) < names.index(("test", "wlan0"))
            assert names.count(("prefer_wifi", True)) == 3

        run(scenario)

    def test_failed_test_keeps_the_route(self, rig: Rig) -> None:
        """A Wi-Fi without internet does not give the route back to the cable."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            # WHEN
            await rig.rounds(900)
            # THEN
            assert ("test", "wlan0") in rig.control.calls
            assert ("prefer_wifi", False) not in rig.control.calls

        run(scenario)

    def test_box_without_internet_does_not_prevent_the_opening(self, rig: Rig) -> None:
        """Cable and known Wi-Fi without internet: the page is open less than 7 minutes after the loss."""
        # GIVEN
        rig.control.cable = True
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            await rig.rounds(600)
            rig.probe.cable_online = False
            rig.probe.online.clear()
            lost = rig.clock.uptime_s
            # WHEN
            opened_at = await rig.until(lambda: rig.control.setup)
            # THEN
            assert opened_at - lost <= 420

        run(scenario)

    def test_round_with_a_stale_reading_decides_nothing(self, rig: Rig) -> None:
        """A choice that starts and ends during the test of a round: the round throws its decision away."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.watcher._stop(rig.watcher._start(rig.control.close_setup))
            rig.control.setup = False
            rig.control.cable, rig.probe.cable_online = True, False
            rig.clock.uptime_s += 3000
            held = rig.control.hold("test")
            stale = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            rig.control.holds.clear()
            await rig.watcher.choose(HOME, None)
            await rig.idle()
            rig.control.calls.clear()
            # WHEN
            held.release.set()
            await stale
            # THEN
            assert rig.watcher._operation is None
            assert rig.control.names() == []

        run(scenario)

    def test_box_seen_while_opening(self, rig: Rig) -> None:
        """A known Wi-Fi joined during the search that precedes the opening: nothing opens."""

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("scan")
            rig.clock.uptime_s = 50
            await rig.watcher.tick()
            await held.entered.wait()
            # WHEN
            rig.control.add(HOME, saved=True)
            held.release.set()
            await rig.idle()
            # THEN
            assert "open_setup" not in rig.control.names()
            assert rig.watcher.status().ssid == HOME

        run(scenario)

    def test_restart_with_the_wifi_off(self, rig: Rig) -> None:
        """Web restarted, cable unplugged meanwhile: the Wi-Fi comes back, then the rule of the cable goes on."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            rig.control.cable = False
            rig.new_watcher()
            # WHEN
            await rig.round()
            back = rig.control.on
            lost = rig.clock.uptime_s
            opened_at = await rig.until(lambda: rig.control.setup)
            # THEN
            assert back
            assert 300 <= opened_at - lost <= 315

        run(scenario)

    def test_a_simulated_reboot_starts_over(self, rig: Rig) -> None:
        """Another boot: new memory, preparation again."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            rig.watcher.touch()
            rig.clock.boot_id, rig.clock.uptime_s = "other", 0
            # WHEN
            await rig.round()
            # THEN: the Wi-Fi alone is tested, as the cable is, before the preparation.
            assert rig.control.names() == ["test", "delete", "set_wifi"]
            assert rig.watcher._memory == NetworkMemory("other")

        run(scenario)

    def test_a_lost_known_wifi_is_searched_again(self, rig: Rig) -> None:
        """Once connected, a missing Wi-Fi is searched every 2 minutes, without opening the setup Wi-Fi."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            del rig.control.around[HOME]
            rig.control.joined = None
            # WHEN
            await rig.rounds(300)
            # THEN
            assert rig.control.names().count("scan") == 2
            assert "open_setup" not in rig.control.names()

        run(scenario)


class TestNetworkWatcherOpening:
    def test_the_steps_follow_each_other(self, rig: Rig) -> None:
        """Wi-Fi on, a search, then the setup Wi-Fi; its time counts from the real opening."""

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("scan")
            rig.clock.uptime_s = 50
            # WHEN
            await rig.watcher.tick()
            await held.entered.wait()
            noted = read_memory(rig.run_dir, "boot").phase_since_s
            rig.clock.uptime_s = 62
            held.release.set()
            await rig.idle()
            # THEN
            assert rig.control.names() == ["set_wifi", "scan", "open_setup"]
            assert (noted, read_memory(rig.run_dir, "boot").phase_since_s) == (50, 62)
            assert rig.watcher.setup_open

        run(scenario)

    def test_a_connection_being_made_is_waited_for_45_seconds(self, rig: Rig) -> None:
        """An opening waits for the outcome of a connection, 45 s at most."""

        async def scenario() -> None:
            await rig.start()
            rig.control.connecting = True
            rig.clock.uptime_s = 90
            # WHEN
            await rig.round()
            # THEN
            assert rig.control.setup
            assert rig.clock.uptime_s == 135

        run(scenario)

    def test_failed_opening_is_tried_again_60_seconds_later(self, rig: Rig) -> None:
        """The opening is noted first: the alternation redoes it."""

        async def scenario() -> None:
            await rig.start()
            rig.control.failing.add("open_setup")
            rig.clock.uptime_s = 50
            await rig.round()
            rig.control.failing.clear()
            # WHEN
            opened_at = await rig.until(lambda: rig.control.setup)
            # THEN
            assert 110 <= opened_at <= 120

        run(scenario)

    @pytest.mark.parametrize("box_online", [False, True])
    def test_a_box_joined_while_opening_is_tested_before_deciding(self, rig: Rig, box_online: bool) -> None:
        """Cable without internet: the Wi-Fi just joined is tested first; only one without internet lets it open."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        if box_online:
            rig.probe.online.add(HOME)

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("scan")
            rig.watcher._start(rig.watcher._open)
            await held.entered.wait()
            rig.control.add(HOME, saved=True)
            # WHEN
            held.release.set()
            await rig.idle()
            # THEN
            assert ("test", "wlan0") in rig.control.calls
            assert rig.control.setup is not box_online

        run(scenario)

    def test_a_reopening_is_noted_before_it_is_tried(self, rig: Rig) -> None:
        """After a failed choice, a reopening that fails too is redone 60 s after it, not after the first opening."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.failing.add("scan")
            rig.clock.uptime_s += 100
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert read_memory(rig.run_dir, "boot").phase_since_s == rig.clock.uptime_s

        run(scenario)


class TestNetworkWatcherSearch:
    def test_search_goes_on_to_the_network_with_internet(self, rig: Rig) -> None:
        """Two known networks, the strongest without internet: the other one is kept."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, signal=90, saved=True)
        rig.control.add(BOX, signal=40, saved=True)
        rig.probe.online.add(BOX)

        async def scenario() -> None:
            await rig.start()
            # WHEN
            await rig.until(lambda: rig.control.joined == BOX)
            await rig.rounds(900)
            # THEN
            assert rig.control.joined == BOX
            assert [call for call in rig.control.calls if call[0] == "activate"] == [
                ("activate", (f"marmotte {BOX}",), 30.0)
            ]
            assert not rig.control.setup

        run(scenario)

    def test_tries_stop_after_two_minutes(self, rig: Rig) -> None:
        """Each known network has 30 s, all of them 2 minutes at most."""
        # GIVEN
        for index in range(6):
            rig.control.add(f"{HOME} {index}", signal=90 - index, saved=True)
        rig.control.passwords = dict.fromkeys(rig.control.passwords, "changed")
        activate = rig.control.activate

        async def slow(profiles: Sequence[str], timeout_s: float) -> JoinReason | None:
            rig.clock.uptime_s += 28
            return await activate(profiles, timeout_s)

        async def scenario() -> None:
            await rig.start()
            rig.control.activate = slow
            # WHEN
            rig.watcher._start(rig.watcher._search)
            await rig.idle()
            # THEN
            timeouts = [call[2] for call in rig.control.calls if call[0] == "activate"]
            assert timeouts == [30.0, 30.0, 30.0, 30.0, 8.0]

        run(scenario)

    def test_search_closes_the_setup_wifi_and_does_not_reopen(self, rig: Rig) -> None:
        """A search closes the setup Wi-Fi, and leaves the reopening to the decision."""

        async def scenario() -> None:
            await rig.open_setup()
            rig.clock.uptime_s += 300
            # WHEN
            await rig.round()
            # THEN
            assert rig.control.names() == ["close_setup", "set_wifi", "scan"]

        run(scenario)

    def test_choice_during_a_search_is_busy(self, rig: Rig) -> None:
        """A search of the alternation is not interrupted."""

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("scan")
            rig.clock.uptime_s += 300
            await rig.watcher.tick()
            await held.entered.wait()
            # WHEN
            with pytest.raises(ActionRefused) as choice:
                await rig.watcher.choose(BOX, None)
            with pytest.raises(ActionRefused) as search:
                rig.watcher.scan()
            # THEN
            assert refusal_of(choice) == refusal_of(search) == RefusalCode.NETWORK_BUSY
            assert not rig.watcher.scanning
            held.release.set()
            await rig.idle()

        run(scenario)


class TestNetworkWatcherChoice:
    def test_the_answer_comes_before_the_try(self, rig: Rig) -> None:
        """On the setup Wi-Fi: answered at once, then 2 s, close, search, create, try, prove."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            start = rig.clock.uptime_s
            # WHEN
            joining = await rig.watcher.choose(BOX, PASSWORD)
            answered = (rig.watcher.joining, list(rig.control.calls))
            await rig.idle()
            # THEN
            assert joining is True
            assert answered == (BOX, [])
            assert rig.control.names() == ["close_setup", "scan", "create", "activate", "prove", "delete"]
            assert rig.control.calls[[call[0] for call in rig.control.calls].index("activate")][2] == 60.0
            assert rig.clock.uptime_s == start + 2
            assert (rig.watcher.joining, rig.watcher.last_failure, rig.watcher.status().ssid) == (None, None, BOX)
            assert [network.saved for network in rig.watcher.nearby()] == [True]

        run(scenario)

    def test_wrong_password_keeps_the_saved_network(self, rig: Rig) -> None:
        """The new profiles go, the old one stays, and the setup Wi-Fi opens again with the reason."""
        # GIVEN
        rig.control.add(BOX, "right")
        rig.control.save(BOX, "older")

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert list(rig.control.profiles) == [f"marmotte {BOX}"]
            assert rig.watcher.last_failure == JoinFailure(BOX, JoinReason.WRONG_PASSWORD)
            assert rig.control.setup
            assert rig.control.names().count("scan") == 1

        run(scenario)

    def test_right_password_replaces_every_old_profile(self, rig: Rig) -> None:
        """Once the new profiles work, every old one of this name is deleted."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)
        rig.control.save(BOX, "old")
        rig.control.profiles["by hand"] = FakeProfile(BOX, "older", proven=True)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert list(rig.control.profiles) == [f"marmotte {BOX} 5 GHz #1", f"marmotte {BOX} #1"]
            assert all(profile.proven for profile in rig.control.profiles.values())

        run(scenario)

    def test_a_saved_network_is_tried_with_its_profiles(self, rig: Rig) -> None:
        """Without a password, a known network is not created again."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.save(BOX)
            # WHEN
            await rig.watcher.choose(BOX, None)
            await rig.idle()
            # THEN
            assert "create" not in rig.control.names()
            assert rig.control.joined == BOX

        run(scenario)

    def test_a_second_choice_is_refused_while_one_runs(self, rig: Rig) -> None:
        """Two phones, or a double tap: one try only."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            results = await asyncio.gather(
                rig.watcher.choose(BOX, PASSWORD), rig.watcher.choose(OTHERS, None), return_exceptions=True
            )
            await rig.idle()
            # THEN
            assert results[0] is True
            assert isinstance(results[1], ActionRefused)
            assert results[1].code == RefusalCode.NETWORK_BUSY
            assert rig.control.names().count("activate") == 1

        run(scenario)

    def test_two_choices_during_a_scan_start_one_try(self, rig: Rig) -> None:
        """Both cancel the search; one joins, the other is told the network is busy."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("scan")
            rig.watcher.scan()
            await held.entered.wait()
            rig.control.holds.clear()
            # WHEN
            results = await asyncio.gather(
                rig.watcher.choose(BOX, PASSWORD), rig.watcher.choose(OTHERS, None), return_exceptions=True
            )
            await rig.idle()
            # THEN
            assert results[0] is True
            assert isinstance(results[1], ActionRefused)
            assert results[1].code == RefusalCode.NETWORK_BUSY
            assert rig.control.names().count("activate") == 1

        run(scenario)

    def test_a_refused_route_is_no_internet_for_a_choice(self, rig: Rig) -> None:
        """In an operation too: the network is kept, and the page says it has no internet."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(BOX, PASSWORD)
        rig.probe.online.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.failing.add("prefer_wifi")
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert rig.watcher.last_failure == JoinFailure(BOX, JoinReason.NO_INTERNET)
            assert rig.control.setup

        run(scenario)

    def test_cable_plugged_during_a_try_is_not_a_success(self, rig: Rig) -> None:
        """Only the answer of the try counts."""
        # GIVEN
        rig.control.add(BOX, "right")

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            await rig.watcher.choose(BOX, PASSWORD)
            await held.entered.wait()
            # WHEN
            rig.control.cable = True
            held.release.set()
            await rig.idle()
            # THEN
            assert rig.watcher.last_failure == JoinFailure(BOX, JoinReason.WRONG_PASSWORD)
            assert rig.control.profiles == {}

        run(scenario)

    def test_without_internet_and_cable_offline_the_network_is_kept_and_setup_reopens(self, rig: Rig) -> None:
        """The cable has no internet either: the network is saved, the page says why and comes back."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert rig.watcher.last_failure == JoinFailure(BOX, JoinReason.NO_INTERNET)
            assert rig.control.setup
            assert len(rig.control.profiles) == 2

        run(scenario)

    def test_old_answer_does_not_reopen_after_a_good_choice(self, rig: Rig) -> None:
        """The old Wi-Fi had no internet, the one just chosen has: the setup Wi-Fi stays closed."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.control.add(BOX, PASSWORD, signal=10)
        rig.probe.online.add(BOX)

        async def scenario() -> None:
            await rig.until(lambda: rig.control.setup)
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            rig.control.calls.clear()
            await rig.rounds(900)
            # THEN
            assert rig.watcher.last_failure is None
            assert "open_setup" not in rig.control.names()
            assert rig.watcher.status().link == NetworkLink.WIFI

        run(scenario)

    def test_unavailable_during_a_try_is_a_failure(self, rig: Rig) -> None:
        """What was created is deleted, and the setup Wi-Fi opens again."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.failing.add("activate")
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert rig.watcher.last_failure == JoinFailure(BOX, JoinReason.FAILED)
            assert rig.control.profiles == {}
            assert rig.control.setup

        run(scenario)

    def test_last_failure_goes_at_the_next_choice_or_connection(self, rig: Rig) -> None:
        """The reason stays until another choice, or until the Pi is connected."""
        # GIVEN
        rig.control.add(BOX, "right")

        async def scenario() -> None:
            await rig.open_setup()
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            await rig.rounds(30)
            assert rig.watcher.last_failure is not None
            await rig.watcher.choose(BOX, PASSWORD)
            cleared = rig.watcher.last_failure
            await rig.idle()
            # WHEN
            rig.control.cable = True
            await rig.rounds(120)
            # THEN
            assert cleared is None
            assert rig.watcher.last_failure is None

        run(scenario)

    def test_setup_closed_only_saves(self, rig: Rig) -> None:
        """Off the setup Wi-Fi, a choice saves the network and nothing else."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            # WHEN
            joining = await rig.watcher.choose(BOX, PASSWORD)
            # THEN
            assert joining is False
            assert rig.control.names() == ["create"]
            assert ("create", BOX, True) in rig.control.calls
            with pytest.raises(ActionRefused) as known:
                await rig.watcher.choose(HOME, PASSWORD)
            assert refusal_of(known) == RefusalCode.NETWORK_KNOWN
            rig.control.failing.add("create")
            with pytest.raises(ActionRefused) as broken:
                await rig.watcher.choose(OTHERS, PASSWORD)
            assert refusal_of(broken) == RefusalCode.NETWORK_UNAVAILABLE

        run(scenario)

    def test_a_phone_that_leaves_does_not_interrupt(self, rig: Rig) -> None:
        """The caller is cancelled, the operation goes on."""

        async def scenario() -> None:
            rig.control.add(HOME, saved=True)
            await rig.start()
            held = rig.control.hold("create")
            caller = asyncio.create_task(rig.watcher.choose(BOX, PASSWORD))
            await held.entered.wait()
            # WHEN
            caller.cancel()
            await asyncio.wait({caller})
            held.release.set()
            await rig.idle()
            # THEN
            assert caller.cancelled()
            assert len(rig.control.profiles) == 3

        run(scenario)

    def test_stop_cancels_the_attempt(self, rig: Rig) -> None:
        """The web service stops in the middle of a try: no wait of 60 s, and nothing is cleaned."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            await rig.watcher.choose(BOX, PASSWORD)
            await held.entered.wait()
            rig.control.calls.clear()
            # WHEN
            await rig.watcher.aclose()
            # THEN
            assert rig.watcher._operation is None
            assert rig.control.calls == []
            assert len(rig.control.profiles) == 2

        run(scenario)

    def test_no_password_in_the_log(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """A success, a refusal and an error: the password appears nowhere."""
        # GIVEN
        caplog.set_level(logging.DEBUG)
        rig.control.add(BOX, PASSWORD)
        rig.control.add(OTHERS, "other")

        async def scenario() -> None:
            await rig.open_setup()
            await rig.watcher.choose(OTHERS, PASSWORD)
            await rig.idle()
            rig.control.failing.add("activate")
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            rig.control.failing.clear()
            # WHEN
            await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert rig.control.joined == BOX
            assert caplog.records
            assert "s3cr" not in caplog.text

        run(scenario)


class TestNetworkWatcherScan:
    def test_scan_on_the_cable_is_not_cut_by_the_round(self, rig: Rig) -> None:
        """Wi-Fi off: on without joining, search, off; the rounds meanwhile do nothing."""
        # GIVEN
        rig.control.cable = True
        rig.control.add(HOME)

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            rig.control.calls.clear()
            held = rig.control.hold("scan")
            # WHEN
            rig.watcher.scan()
            rig.watcher.scan()
            await held.entered.wait()
            for _ in range(5):
                rig.clock.uptime_s += 5
                await rig.watcher.tick()
            during = (rig.watcher.scanning, [call for call in rig.control.calls if call[0] == "set_wifi"])
            held.release.set()
            await rig.idle()
            # THEN
            assert during == (True, [("set_wifi", True, False)])
            assert last_set_wifi(rig.control) == ("set_wifi", False, True)
            assert rig.control.names().count("scan") == 1
            assert [network.ssid for network in rig.watcher.nearby()] == [HOME]
            assert not rig.watcher.scanning

        run(scenario)

    def test_a_choice_does_not_cut_the_restore_of_the_radio(self, rig: Rig) -> None:
        """The search is over and the Wi-Fi is being turned off again: the choice waits for it."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            scan = rig.control.hold("scan")
            rig.watcher.scan()
            await scan.entered.wait()
            restore = rig.control.hold("set_wifi")
            scan.release.set()
            await restore.entered.wait()
            # WHEN
            choice = asyncio.create_task(rig.watcher.choose(BOX, PASSWORD))
            await asyncio.sleep(0)
            restore.release.set()
            joining = await choice
            # THEN
            assert joining is False
            assert (rig.control.on, rig.control.join_known) == (False, True)

        run(scenario)

    def test_a_second_cancel_does_not_cut_the_restore_either(self, rig: Rig) -> None:
        """A search cancelled by a choice restores the radio, whoever else cancels meanwhile."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            scan = rig.control.hold("scan")
            rig.watcher.scan()
            await scan.entered.wait()
            restore = rig.control.hold("set_wifi")
            # The restore is the only ``set_wifi`` from here: the choice cancels the search, which starts it.
            choice = asyncio.create_task(rig.watcher.choose(BOX, PASSWORD))
            await restore.entered.wait()
            # WHEN
            stop = asyncio.create_task(rig.watcher.aclose())
            await asyncio.sleep(0)
            restore.release.set()
            await stop
            await asyncio.wait({choice})
            # THEN
            assert (rig.control.on, rig.control.join_known) == (False, True)

        run(scenario)

    def test_scan_on_the_setup_wifi_does_not_close_it(self, rig: Rig) -> None:
        """One search, at once, the setup Wi-Fi open all along."""

        async def scenario() -> None:
            await rig.open_setup()
            phase = read_memory(rig.run_dir, "boot").phase_since_s
            rig.clock.uptime_s += 30
            start = rig.clock.uptime_s
            # WHEN
            rig.watcher.scan()
            await rig.idle()
            # THEN
            assert rig.control.names() == ["scan"]
            assert rig.clock.uptime_s == start
            assert rig.control.setup
            assert read_memory(rig.run_dir, "boot").phase_since_s == phase

        run(scenario)

    def test_failed_scan_leaves_the_setup_wifi_open(self, rig: Rig) -> None:
        """A search that fails does not close the page."""

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.failing.add("scan")
            # WHEN
            rig.watcher.scan()
            await rig.idle()
            # THEN
            assert rig.control.names() == ["scan"]
            assert rig.watcher.setup_open

        run(scenario)

    def test_choice_during_a_scan_is_accepted(self, rig: Rig) -> None:
        """The choice cancels the search and is tried from the setup Wi-Fi."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("scan")
            rig.watcher.scan()
            await held.entered.wait()
            await rig.watcher.tick()
            rig.control.holds.clear()
            rig.control.calls.clear()
            # WHEN
            joining = await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert joining is True
            assert rig.control.names() == ["close_setup", "scan", "create", "activate", "prove", "delete"]
            assert rig.control.joined == BOX

        run(scenario)


async def background_search(rig: Rig) -> Hold:
    """Start the search that the watcher makes by itself on its open setup Wi-Fi, and hold it."""
    held = rig.control.hold("scan")
    rig.clock.uptime_s += 60
    await rig.watcher.tick()
    await held.entered.wait()
    return held


class TestNetworkWatcherSetupSearch:
    def test_searches_every_minute_without_closing(self, rig: Rig) -> None:
        """One search a minute; the page is not shown searching, and no time of the decision moves."""

        async def scenario() -> None:
            await rig.open_setup()
            memory = read_memory(rig.run_dir, "boot")
            # WHEN
            await rig.rounds(200)
            # THEN
            assert rig.control.names() == ["scan"] * 3
            assert read_memory(rig.run_dir, "boot") == memory
            held = await background_search(rig)
            assert not rig.watcher.scanning
            held.release.set()
            await rig.idle()

        run(scenario)

    def test_closes_only_once_a_known_network_is_seen(self, rig: Rig) -> None:
        """Deserted for long, the setup Wi-Fi stays open until a search sees a saved network."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.add(OTHERS)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.rounds(1800)
            assert "close_setup" not in rig.control.names()
            # WHEN
            rig.control.add(HOME)
            start = rig.clock.uptime_s
            await rig.until(lambda: rig.control.joined == HOME)
            # THEN
            assert rig.clock.uptime_s - start <= 70

        run(scenario)

    @pytest.mark.parametrize("touched", [False, True])
    def test_a_known_network_appearing_with_a_phone_on(self, rig: Rig, touched: bool) -> None:
        """Nothing in service, a phone on: a saved network that appears is joined, unless a parent uses the screen."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.add(OTHERS)
        rig.control.phone_count = 1

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.add(HOME)
            # WHEN
            for _ in range(6):
                if touched:
                    rig.watcher.touch()
                await rig.rounds(300)
            # THEN
            assert ("close_setup" in rig.control.names()) is not touched
            assert rig.control.joined == (None if touched else HOME)

        run(scenario)

    def test_a_hidden_saved_network_does_not_hide_the_one_seen(self, rig: Rig) -> None:
        """One saved network hidden and another seen, a phone on, nothing in service: the seen one is joined."""
        # GIVEN
        hide_a_saved_network(rig)
        rig.control.save(BOX)
        rig.control.add(OTHERS)
        rig.control.phone_count = 1

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.add(BOX)
            # WHEN / THEN
            await rig.until(lambda: rig.control.joined == BOX, 700)

        run(scenario)

    def test_its_own_search_fills_an_empty_list(self, rig: Rig) -> None:
        """A restarted web service has no list: its own search gives one."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            rig.new_watcher()
            await rig.round()
            assert rig.watcher.nearby() == []
            # WHEN
            await rig.rounds(200)
            # THEN
            assert [network.ssid for network in rig.watcher.nearby()] == [BOX]

        run(scenario)

    def test_says_what_keeps_the_setup_wifi_open_once_per_change(
        self, rig: Rig, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The log follows the phones counted and what the searches say, with no name and no address."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.add(OTHERS)

        async def scenario() -> None:
            await rig.open_setup()
            caplog.clear()
            # WHEN
            await rig.rounds(200)
            rig.control.phone_count = 1
            await rig.rounds(100)
            # THEN
            said = [record for record in caplog.records if record.message.startswith("Setup Wi-Fi:")]
            assert [record.message for record in said] == [
                "Setup Wi-Fi: phones connected: 0, known network seen: None",
                "Setup Wi-Fi: phones connected: 0, known network seen: False",
                "Setup Wi-Fi: phones connected: 1, known network seen: False",
            ]
            # Under Uvicorn, nothing below a warning reaches the journal.
            assert {record.levelno for record in said} == {logging.WARNING}
            assert HOME not in caplog.text
            assert OTHERS not in caplog.text

        run(scenario)

    def test_hidden_saved_network_keeps_the_alternation(self, rig: Rig) -> None:
        """A search does not show a hidden network: the setup Wi-Fi still closes to try."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.hidden.add(HOME)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN / THEN
            await rig.until(lambda: not rig.control.setup, 400)

        run(scenario)

    def test_failed_searches_go_on_and_log_once(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """A search that fails does not stop the following ones, nor fill the log."""

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.failing.add("scan")
            # WHEN
            await rig.rounds(200)
            # THEN
            assert rig.control.names() == ["scan"] * 3
            assert len([record for record in caplog.records if "setup Wi-Fi open failed" in record.message]) == 1

        run(scenario)

    def test_a_failed_search_forgets_what_was_seen(self, rig: Rig) -> None:
        """A search that fails forgets what the one before saw: the present rules apply again."""
        # GIVEN
        rig.control.save(HOME)
        rig.control.add(OTHERS)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.rounds(400)
            assert "close_setup" not in rig.control.names()
            rig.control.calls.clear()
            rig.control.failing.add("scan")
            # WHEN
            await rig.until(lambda: not rig.control.setup, 200)
            # THEN
            assert rig.control.names() == ["scan", "close_setup", "set_wifi", "scan"]

        run(scenario)

    @pytest.mark.parametrize(("failing", "listed"), [("saved", [OTHERS]), ("scan", [BOX])])
    def test_a_parent_search_that_fails_in_part(self, rig: Rig, failing: str, listed: list[str]) -> None:
        """The networks found are shown though the saved ones cannot be read; with no search, the old list stays."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.around = {OTHERS: 50}
            rig.control.failing.add(failing)
            # WHEN
            rig.watcher.scan()
            await rig.idle()
            # THEN
            assert [network.ssid for network in rig.watcher.nearby()] == listed

        run(scenario)

    def test_an_empty_search_says_nothing(self, rig: Rig) -> None:
        """No access point at all is not told apart from a search that was not made."""
        # GIVEN
        rig.control.save(HOME)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN / THEN
            await rig.until(lambda: not rig.control.setup, 400)

        run(scenario)

    def test_its_own_search_leaves_the_list_as_it_is(self, rig: Rig) -> None:
        """The list the parent is looking at only changes when they ask."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            listed = rig.watcher.nearby()
            rig.control.around = {OTHERS: 50}
            # WHEN
            await rig.rounds(200)
            # THEN
            assert "scan" in rig.control.names()
            assert rig.watcher.nearby() == listed

        run(scenario)

    @pytest.mark.parametrize("held_call", ["scan", "read"])
    def test_a_search_taken_over_publishes_the_list(self, rig: Rig, held_call: str) -> None:
        """Asked while the watcher searches, or just after its points were read: the parent gets them."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            rig.control.around = {OTHERS: 50}
            held = await background_search(rig)
            if held_call == "read":
                # The reading that ends the operation, after the search.
                after = rig.control.hold("read")
                held.release.set()
                await after.entered.wait()
                held = after
            # WHEN
            rig.watcher.scan()
            held.release.set()
            await rig.idle()
            # THEN
            assert [network.ssid for network in rig.watcher.nearby()] == [OTHERS]

        run(scenario)

    def test_a_new_opening_forgets_what_was_seen(self, rig: Rig) -> None:
        """Nothing is known of what is around until the first search of the new opening."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            await rig.rounds(70)
            assert rig.watcher._known_seen is False
            # WHEN: a failed choice reopens the setup Wi-Fi
            await rig.watcher.choose(BOX, "wrong")
            await rig.idle()
            # THEN
            assert rig.control.setup
            assert rig.watcher._known_seen is None

        run(scenario)

    def test_choice_during_the_search_is_accepted(self, rig: Rig) -> None:
        """A parent is neither refused nor delayed by the search of the watcher."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            await background_search(rig)
            rig.control.holds.clear()
            rig.control.calls.clear()
            start = rig.clock.uptime_s
            # WHEN
            joining = await rig.watcher.choose(BOX, PASSWORD)
            await rig.idle()
            # THEN
            assert joining is True
            assert rig.clock.uptime_s == start + 2
            assert rig.control.joined == BOX

        run(scenario)

    def test_scan_during_the_search_takes_it_over(self, rig: Rig) -> None:
        """The parent's search is the one that runs: shown as theirs, not started twice."""

        async def scenario() -> None:
            await rig.open_setup()
            held = await background_search(rig)
            # WHEN
            rig.watcher.scan()
            # THEN
            assert rig.watcher.scanning
            held.release.set()
            await rig.idle()
            assert rig.control.names() == ["scan"]
            assert not rig.watcher.scanning

        run(scenario)

    def test_removal_during_the_search_is_accepted(self, rig: Rig) -> None:
        """A removal cancels the search."""
        # GIVEN
        rig.control.save(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            await background_search(rig)
            # WHEN / THEN
            assert await rig.watcher.remove(network_id(BOX))

        run(scenario)


class TestNetworkWatcherRemove:
    def test_removes_a_saved_network(self, rig: Rig) -> None:
        """The profiles of the network go; the one in use and an unknown one are not touched."""
        # GIVEN
        rig.control.add(HOME, saved=True)
        rig.control.save(BOX)

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("scan")
            rig.watcher.scan()
            await held.entered.wait()
            # WHEN
            unknown = await rig.watcher.remove(network_id(OTHERS))
            with pytest.raises(ActionRefused) as used:
                await rig.watcher.remove(network_id(HOME))
            still_scanning = rig.watcher.scanning
            removed = await rig.watcher.remove(network_id(BOX))
            # THEN
            assert (unknown, still_scanning, removed) == (False, True, True)
            assert refusal_of(used) == RefusalCode.NETWORK_IN_USE
            assert list(rig.control.profiles) == [f"marmotte {HOME}"]
            assert [network.ssid for network in await rig.watcher.saved()] == [HOME]

        run(scenario)


class TestNetworkWatcherWipe:
    def test_wipe_with_the_wifi_off(self, rig: Rig) -> None:
        """Cable without internet, Wi-Fi off: it comes back and opens."""
        # GIVEN
        rig.control.cable = True

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            rig.probe.cable_online = False
            await rig.rounds(35)
            assert not rig.control.on
            # WHEN
            await rig.watcher.wipe()
            # THEN
            assert rig.control.on
            assert rig.control.setup

        run(scenario)

    def test_wipe_after_a_failed_round_still_deletes(self, rig: Rig) -> None:
        """A network unknown for a moment: the passwords go all the same."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            rig.control.failing.add("read")
            await rig.round()
            rig.control.failing.clear()
            # WHEN
            await rig.watcher.wipe()
            # THEN
            assert rig.control.profiles == {}

        run(scenario)

    def test_wipe_that_cannot_read_is_logged(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """The button does not fail, and the log says the networks stay."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.start()
            rig.control.failing.add("read")
            await rig.round()
            # WHEN
            await rig.watcher.wipe()
            # THEN
            assert "could not be wiped" in caplog.text
            assert rig.control.profiles

        run(scenario)

    def test_wipe_with_an_online_cable_does_not_open(self, rig: Rig) -> None:
        """Every saved and unproven profile is deleted, and that is all."""
        # GIVEN
        rig.control.cable = True
        rig.control.save(HOME)

        async def scenario() -> None:
            await rig.start()
            rig.control.profiles["left"] = FakeProfile(BOX, "x", proven=False)
            # WHEN
            await rig.watcher.wipe()
            # THEN
            assert rig.control.profiles == {}
            assert rig.control.names() == ["delete"]

        run(scenario)

    def test_wipe_during_an_attempt_leaves_no_profile(self, rig: Rig) -> None:
        """The try is cancelled, and what it had created is deleted too."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            await rig.watcher.choose(BOX, PASSWORD)
            await held.entered.wait()
            # WHEN
            await rig.watcher.wipe()
            # THEN
            assert rig.control.profiles == {}
            assert rig.control.setup

        run(scenario)

    @pytest.mark.parametrize(
        ("failing", "cable", "wifi_off"),
        [("scan", False, False), ("open_setup", False, False), ("delete", True, True), ("delete", True, False)],
    )
    def test_failed_opening_after_the_wipe_is_tried_again(
        self, rig: Rig, failing: str, cable: bool, wifi_off: bool
    ) -> None:
        """The opening is noted before the deletion: a failure does not lose it, and the button does not fail."""
        # GIVEN
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            rig.control.cable = cable
            await rig.start()
            if wifi_off:
                await rig.until(lambda: not rig.control.on)
            rig.probe.cable_online = False
            await rig.rounds(35)
            rig.control.failing.add(failing)
            await rig.watcher.wipe()
            assert not rig.control.setup
            rig.control.failing.clear()
            wiped = rig.clock.uptime_s
            # WHEN
            opened_at = await rig.until(lambda: rig.control.setup)
            # THEN
            assert opened_at - wiped <= 200

        run(scenario)


class TestNetworkWatcherWifiAlone:
    @pytest.mark.parametrize(
        ("failing", "cancelled"),
        [(None, False), ("activate", False), ("scan", False), (None, True)],
    )
    def test_wifi_may_join_alone_after_every_operation(self, rig: Rig, failing: str | None, cancelled: bool) -> None:
        """Success, failure or cancellation: a Wi-Fi left on may join the known networks."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)
        rig.control.cable = True

        async def scenario() -> None:
            await rig.until(lambda: not rig.control.on)
            if failing:
                rig.control.failing.add(failing)
            held = rig.control.hold("scan") if cancelled else None
            # WHEN: a scan with the radio off, then an opening after the wipe without the cable
            rig.watcher.scan()
            if held:
                await held.entered.wait()
                await rig.watcher.aclose()
                rig.control.holds.clear()
            await rig.idle()
            assert last_set_wifi(rig.control)[2] is True
            rig.control.cable = False
            await rig.rounds(10)
            await rig.watcher.wipe()
            if rig.control.setup:
                await rig.watcher.choose(BOX, PASSWORD)
                await rig.idle()
            # THEN
            assert rig.control.on
            assert last_set_wifi(rig.control) == ("set_wifi", True, True)
            assert rig.control.join_known

        run(scenario)

    def test_memory_of_a_restart_is_kept(self, rig: Rig) -> None:
        """A web service restarted after a connection does not open the setup Wi-Fi."""
        # GIVEN
        write_memory(rig.run_dir, NetworkMemory("boot", connected_once=True))

        async def scenario() -> None:
            # WHEN
            await rig.rounds(600)
            # THEN
            assert "open_setup" not in rig.control.names()

        run(scenario)


def internet_lost(rig: Rig) -> bool:
    return rig.watcher.status().internet_lost


def times_tested(rig: Rig, interface: str) -> int:
    return rig.control.calls.count(("test", interface))


def join_a_wifi_without_internet(rig: Rig) -> None:
    """A Pi on the Wi-Fi alone, on a network without internet."""
    rig.control.add(HOME, saved=True)


class TestNetworkWatcherInternet:
    def test_wifi_alone_is_tested_without_touching_the_routes(self, rig: Rig) -> None:
        """Without a cable the joined Wi-Fi is tested every 30 s, and no route is moved."""
        # GIVEN
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            # WHEN
            await rig.rounds(95)
            # THEN
            assert (times_tested(rig, "wlan0"), times_tested(rig, "eth0")) == (4, 0)
            assert "prefer_wifi" not in rig.control.names()
            assert not internet_lost(rig)

        run(scenario)

    def test_lost_after_three_failures(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """Two failed tests say nothing, the third says it, in one warning without the name of the network."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.rounds(60)
            assert (times_tested(rig, "wlan0"), internet_lost(rig)) == (2, False)
            # WHEN
            await rig.rounds(300)
            # THEN
            assert internet_lost(rig)
            assert [record.levelname for record in caplog.records] == ["WARNING"]
            assert HOME not in caplog.text

        run(scenario)

    def test_back_at_the_first_success(self, rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
        """One successful test is enough, said once, in a warning: nothing below reaches the journal."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            failed = times_tested(rig, "wlan0")
            # WHEN
            rig.probe.online.add(HOME)
            await rig.until(lambda: not internet_lost(rig))
            # THEN
            assert times_tested(rig, "wlan0") == failed + 1
            await rig.rounds(100)
            assert [record.levelname for record in caplog.records] == ["WARNING", "WARNING"]
            assert HOME not in caplog.text

        run(scenario)

    def test_only_failures_in_a_row_count(self, rig: Rig) -> None:
        """A success between two runs of two failures starts the count again."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            # WHEN
            await rig.rounds(60)
            rig.probe.online.add(HOME)
            await rig.rounds(30)
            rig.probe.online.clear()
            await rig.rounds(60)
            # THEN
            assert times_tested(rig, "wlan0") == 5
            assert not internet_lost(rig)

        run(scenario)

    def test_cable_offline_with_a_good_wifi_is_not_lost(self, rig: Rig) -> None:
        """The link used is the Wi-Fi: the failures of the cable say nothing."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            # WHEN
            await rig.rounds(300)
            # THEN
            assert rig.watcher.status().link == NetworkLink.WIFI
            assert not internet_lost(rig)

        run(scenario)

    def test_both_without_internet_counts_the_cable_alone(self, rig: Rig) -> None:
        """The link used is the cable: two of its tests are not three, whatever the Wi-Fi tests add."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)

        async def scenario() -> None:
            await rig.rounds(60)
            assert (times_tested(rig, "eth0"), times_tested(rig, "wlan0"), internet_lost(rig)) == (2, 2, False)
            # WHEN
            await rig.rounds(30)
            # THEN
            assert rig.watcher.status().link == NetworkLink.ETHERNET
            assert internet_lost(rig)

        run(scenario)

    def test_a_wifi_that_dies_under_a_dead_cable_counts_from_its_first_test(self, rig: Rig) -> None:
        """The link moves to the cable in the round of the failure: that round already counts."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            await rig.rounds(60)
            rig.probe.online.clear()
            rig.control.calls.clear()
            # WHEN
            await rig.until(lambda: internet_lost(rig))
            # THEN
            assert times_tested(rig, "eth0") == 3

        run(scenario)

    def test_nothing_said_without_a_server(self, rig: Rig) -> None:
        """A nest without a server to test cannot tell that the internet is missing."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def no_host() -> list[str]:
            return []

        rig.watcher = NetworkWatcher(
            rig.control,
            TcpInternetProbe(no_host),
            rig.clock,
            rig.run_dir,
            lambda: asyncio.sleep(0, result=False),
            rig.clock.sleep,
        )

        async def scenario() -> None:
            # WHEN
            await rig.rounds(300)
            # THEN
            assert rig.watcher.status().link == NetworkLink.WIFI
            assert not internet_lost(rig)

        run(scenario)

    @pytest.mark.parametrize("in_service", [False, True])
    def test_wifi_without_internet_does_not_open_the_setup_wifi(self, rig: Rig, in_service: bool) -> None:
        """On the Wi-Fi alone the failed test changes nothing to the network: no opening, no search, no leaving."""
        # GIVEN
        rig.in_service = in_service
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.start()
            # WHEN
            await rig.rounds(3600)
            # THEN
            assert set(rig.control.names()) == {"test"}
            assert rig.control.joined == HOME
            status = rig.watcher.status()
            assert (status.link, status.status) == (NetworkLink.WIFI, ComponentStatus.OK)

        run(scenario)

    def test_dead_cable_moves_the_route_to_the_wifi_at_once(self, rig: Rig) -> None:
        """The result of the Wi-Fi alone is forgotten when a cable appears: tested again, route moved, same round."""
        # GIVEN
        rig.control.add(HOME, saved=True)
        rig.probe.online.add(HOME)

        async def scenario() -> None:
            await rig.rounds(10)
            rig.control.calls.clear()
            rig.control.cable, rig.probe.cable_online = True, False
            held = rig.control.hold("test")
            # WHEN
            round_ = asyncio.create_task(rig.round())
            await held.entered.wait()
            # Not through the Wi-Fi on the word of a test made before the cable.
            assert rig.watcher.status().link == NetworkLink.ETHERNET
            held.release.set()
            await round_
            # THEN
            assert ("prefer_wifi", True) in rig.control.calls
            assert times_tested(rig, "wlan0") == 1
            assert rig.watcher.status().link == NetworkLink.WIFI

        run(scenario)

    @pytest.mark.parametrize("change", ["network", "no_link", "cable"])
    def test_a_change_starts_the_count_again(self, rig: Rig, change: str) -> None:
        """Another network, no link or another link: not lost, then three more failures."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            # WHEN
            match change:
                case "network":
                    rig.control.add(BOX, saved=True)
                    rig.control.joined = BOX
                case "no_link":
                    rig.control.around.clear()
                    rig.control.joined = None
                case "cable":
                    rig.control.cable, rig.probe.cable_online = True, False
            await rig.round()
            # THEN
            assert not internet_lost(rig)
            rig.control.add(HOME, saved=True)
            rig.clock.uptime_s += 5
            await rig.rounds(40)
            assert not internet_lost(rig)
            await rig.rounds(60)
            assert internet_lost(rig)

        run(scenario)

    def test_an_unknown_moment_erases_nothing(self, rig: Rig) -> None:
        """Not lost while the network is unknown; neither the link nor its network changed, so lost again after."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            tested = times_tested(rig, "wlan0")
            rig.control.failing.add("read")
            # WHEN
            await rig.round()
            unknown = internet_lost(rig)
            rig.control.failing.clear()
            await rig.round()
            # THEN
            assert not unknown
            assert internet_lost(rig)
            assert times_tested(rig, "wlan0") == tested

        run(scenario)

    def test_a_test_that_ends_on_an_unknown_network_erases_nothing(self, rig: Rig) -> None:
        """A search of a parent cannot read the network while the cable is tested: still lost at the next reading."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            held = rig.control.hold("test")
            rig.clock.uptime_s += 30
            round_ = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            rig.control.failing.add("read")
            rig.watcher.scan()
            await rig.idle()
            rig.control.failing.clear()
            # WHEN
            held.release.set()
            await round_
            # THEN
            assert internet_lost(rig)

        run(scenario)

    def test_a_success_that_ends_on_an_unknown_network_counts(self, rig: Rig) -> None:
        """The test of the link followed succeeds while the network cannot be read: not lost any more."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            held = rig.control.hold("test")
            rig.clock.uptime_s += 30
            round_ = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            rig.control.failing.add("read")
            rig.watcher.scan()
            await rig.idle()
            rig.control.failing.clear()
            # WHEN
            rig.probe.cable_online = True
            held.release.set()
            await round_
            # THEN
            assert not internet_lost(rig)

        run(scenario)

    def test_another_network_after_an_unknown_moment_starts_the_count_again(self, rig: Rig) -> None:
        """What was counted on one network says nothing about the one found after."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            rig.control.failing.add("read")
            await rig.round()
            rig.control.failing.clear()
            rig.control.add(BOX, saved=True)
            rig.control.joined = BOX
            # WHEN
            await rig.round()
            # THEN
            assert not internet_lost(rig)

        run(scenario)

    def test_no_test_on_the_wifi_alone_while_an_operation_runs(self, rig: Rig) -> None:
        """The radio belongs to the operation that runs."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.start()
            held = rig.control.hold("scan")
            rig.watcher.scan()
            await held.entered.wait()
            rig.control.calls.clear()
            # WHEN
            for _ in range(40):
                rig.clock.uptime_s += 5
                await rig.watcher.tick()
            # THEN
            assert times_tested(rig, "wlan0") == 0
            assert not internet_lost(rig)
            held.release.set()
            await rig.idle()

        run(scenario)

    def test_a_test_crossed_by_an_operation_does_not_count(self, rig: Rig) -> None:
        """An operation that starts and ends during the third test leaves its answer unknown."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.rounds(60)
            held = rig.control.hold("test")
            round_ = asyncio.create_task(rig.watcher.tick())
            await held.entered.wait()
            rig.watcher.scan()
            await rig.idle()
            # WHEN
            held.release.set()
            await round_
            # THEN
            assert times_tested(rig, "wlan0") == 3
            assert not internet_lost(rig)

        run(scenario)

    def test_not_lost_on_the_setup_wifi(self, rig: Rig) -> None:
        """A dead cable is lost until the setup Wi-Fi opens: the phone is then on the babyphone itself."""
        # GIVEN
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            # WHEN
            await rig.until(lambda: rig.control.setup)
            # THEN
            assert not internet_lost(rig)

        run(scenario)

    def test_never_lost_without_the_setup_profile(self, rig: Rig) -> None:
        """Where the watcher only reads, nothing is tested; a profile that goes away takes the warning with it."""
        # GIVEN
        join_a_wifi_without_internet(rig)

        async def scenario() -> None:
            await rig.until(lambda: internet_lost(rig))
            # WHEN
            rig.control.setup_ready = False
            rig.control.calls.clear()
            await rig.rounds(200)
            # THEN
            assert rig.control.names() == []
            assert not internet_lost(rig)

        run(scenario)

    @pytest.mark.parametrize("lost", [False, True])
    def test_an_operation_keeps_what_is_known(self, rig: Rig, lost: bool) -> None:
        """While an operation runs, no test counts: the value stays as it was."""
        # GIVEN: a cable alone, tested even while an operation runs.
        rig.control.cable, rig.probe.cable_online = True, False

        async def scenario() -> None:
            await rig.start()
            if lost:
                await rig.rounds(90)
            held = rig.control.hold("scan")
            rig.watcher.scan()
            await held.entered.wait()
            rig.probe.cable_online = lost
            # WHEN
            for _ in range(40):
                rig.clock.uptime_s += 5
                await rig.watcher.tick()
            # THEN
            assert internet_lost(rig) is lost
            held.release.set()
            await rig.idle()

        run(scenario)
