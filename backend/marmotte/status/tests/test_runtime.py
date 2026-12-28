import asyncio
import logging
import time
from collections.abc import Iterable
from collections.abc import Mapping
from collections.abc import Sequence
from dataclasses import replace
from itertools import chain
from itertools import repeat
from pathlib import Path

import pytest
from asgiref.sync import sync_to_async
from django.db import OperationalError
from django.utils import timezone
from pytest_django import Settings

from marmotte.base.tests.linux_only import needs_linux
from marmotte.climate.utils.sensor import HwmonSensor
from marmotte.climate.utils.simulated import SimulatedSensor
from marmotte.climate.utils.watcher import ClimateWatcher
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.boot import SystemBootClock
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.ircut import PinctrlIrCutFilter
from marmotte.live.utils.ircut import SimulatedIrCutFilter
from marmotte.live.utils.live_sessions import LiveSessions
from marmotte.modes.tests.factories import set_mode_state
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.naming.utils.name_watch import NameWatcher
from marmotte.nest.models import Nest
from marmotte.nest.utils.button_watch import RESET_HOLD_READINGS
from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.simulated import SimulatedInternetProbe
from marmotte.network.utils.simulated import SimulatedNetworkControl
from marmotte.network.utils.watcher import NetworkWatcher
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.status import runtime as runtime_module
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import make_name_watcher
from marmotte.status.runtime import make_network_watcher
from marmotte.status.runtime import make_reset_button
from marmotte.status.runtime import read_in_service
from marmotte.status.runtime import read_live
from marmotte.status.runtime import read_probe_hosts
from marmotte.status.runtime import set_runtime
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live


class TestRuntime:
    @needs_linux
    def test_is_built_once(self) -> None:
        """Every request gets the same runtime: the noise test and the state live in it."""
        # GIVEN
        set_runtime(None)
        # WHEN
        first = get_runtime()
        second = get_runtime()
        # THEN
        assert first is second

    @needs_linux
    def test_set_runtime_replaces_it_and_none_resets_it(self) -> None:
        """A test installs its own runtime; ``None`` makes the next call build a new one."""
        # GIVEN
        fake = make_runtime()
        # WHEN
        set_runtime(fake)
        installed = get_runtime()
        set_runtime(None)
        rebuilt = get_runtime()
        # THEN
        assert installed is fake
        assert rebuilt is not fake

    @needs_linux
    def test_real_parts_outside_simulation(self, settings: Settings) -> None:
        """On the Pi, the clock, the IR-cut filter and the certificate are real ones, and the network is watched."""
        # GIVEN
        settings.SIMULATION = False
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SystemBootClock)
        assert isinstance(runtime.network_watcher, NetworkWatcher)
        assert runtime.network is runtime.network_watcher
        assert isinstance(runtime.ircut, PinctrlIrCutFilter)
        assert isinstance(runtime.certificate_watcher, CertificateWatcher)
        assert runtime.name_watcher is None
        assert runtime.applied_day_night is None
        assert isinstance(runtime.climate, ClimateWatcher)
        assert isinstance(runtime.climate.sensor, HwmonSensor)
        assert runtime.climate.every_s == 55.0
        assert runtime.latest_state is None
        assert runtime.latest_at_s is None

    def test_simulated_parts_in_simulation(self, settings: Settings) -> None:
        """In simulation, the clock, the network, the filter, the certificate and the sensor are simulated ones."""
        # GIVEN
        settings.SIMULATION = True
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SimulatedBootClock)
        assert isinstance(runtime.network_watcher, NetworkWatcher)
        assert runtime.network is runtime.network_watcher
        assert isinstance(runtime.ircut, SimulatedIrCutFilter)
        assert isinstance(runtime.certificate_watcher, CertificateWatcher)
        assert runtime.name_watcher is None
        assert isinstance(runtime.climate, ClimateWatcher)
        assert isinstance(runtime.climate.sensor, SimulatedSensor)
        assert runtime.climate.every_s == 1.0

    @pytest.mark.parametrize("simulation", [pytest.param(False, marks=needs_linux), True])
    def test_runtime_uses_the_watcher_with_and_without_simulation(self, settings: Settings, simulation: bool) -> None:
        """The camera is the watcher of go2rtc, simulation or not: the fake camera of the PC lives behind go2rtc."""
        # GIVEN
        settings.SIMULATION = simulation
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.camera_watcher, CameraWatcher)
        assert runtime.camera is runtime.camera_watcher
        assert isinstance(runtime.go2rtc, Go2rtcClient)

    @needs_linux
    def test_runtime_keeps_the_name_when_there_is_a_zone(self, settings: Settings) -> None:
        """With a DNS zone outside simulation, the runtime holds the watcher of the name."""
        # GIVEN
        settings.SIMULATION = False
        settings.DNS_ZONE = "marmotte.example"
        settings.APP_URL = "https://sentinelle.marmotte.example"
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.name_watcher, NameWatcher)


class TestMakeNameWatcher:
    def test_none_without_a_zone(self, settings: Settings) -> None:
        """Without a DNS zone there is no name to keep: no watcher."""
        # GIVEN
        settings.DNS_ZONE = ""
        # WHEN / THEN
        assert make_name_watcher(FakeGo2rtc()) is None

    def test_none_in_simulation(self, settings: Settings) -> None:
        """In simulation, even with a zone, nothing writes the name of a PC: no watcher."""
        # GIVEN
        settings.SIMULATION = True
        settings.DNS_ZONE = "marmotte.example"
        settings.APP_URL = "https://sentinelle.marmotte.example"
        # WHEN / THEN
        assert make_name_watcher(FakeGo2rtc()) is None

    def test_keeps_the_name_of_the_app_in_its_zone(self, settings: Settings) -> None:
        """With a zone, the watcher keeps the name of the app relative to the zone, port apart."""
        # GIVEN
        settings.DNS_ZONE = "marmotte.example"
        settings.APP_URL = "https://sentinelle.marmotte.example:8443"
        # WHEN
        watcher = make_name_watcher(FakeGo2rtc())
        # THEN
        assert isinstance(watcher, NameWatcher)
        assert watcher.source == "sentinelle"
        assert watcher.host == "sentinelle.marmotte.example"


class TestMakeResetButton:
    def test_none_without_simulation_nor_pinctrl(
        self, settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Where there is no ``pinctrl`` outside simulation, there is no button to watch, and the log says it."""
        # GIVEN
        settings.SIMULATION = False
        monkeypatch.setattr(runtime_module.shutil, "which", lambda name: None)
        # WHEN
        watcher = make_reset_button(FakeBootClock(), LiveSessions(FakeGo2rtc()))
        # THEN
        assert watcher is None
        assert [(record.levelno, "pinctrl" in record.message) for record in caplog.records] == [(logging.WARNING, True)]

    def test_reads_pinctrl_on_the_pi(self, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
        """With ``pinctrl`` and no simulation, the watcher reads the pin."""
        # GIVEN
        settings.SIMULATION = False
        monkeypatch.setattr(runtime_module.shutil, "which", lambda name: f"/usr/bin/{name}")
        reads: list[None] = []
        monkeypatch.setattr(runtime_module, "read_reset_button", lambda: reads.append(None) or False)
        # WHEN
        watcher = make_reset_button(FakeBootClock(), LiveSessions(FakeGo2rtc()))
        assert watcher is not None
        asyncio.run(watcher.tick())
        # THEN
        assert reads == [None]

    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize("maintenance", [False, True])
    def test_a_held_button_wipes_the_nest_and_cuts_the_live(
        self, settings: Settings, caplog: pytest.LogCaptureFixture, maintenance: bool
    ) -> None:
        """Held ten rounds, the simulated button erases the nest and restarts go2rtc; not during a maintenance."""
        # GIVEN
        settings.SIMULATION = True
        Nest.objects.create(name="Test burrow", security_code_hash="hash")
        make_phone(person=make_person(is_admin=True))
        set_mode_state(maintenance=maintenance)
        go2rtc = FakeGo2rtc()
        live_sessions = LiveSessions(go2rtc)
        watcher = make_reset_button(FakeBootClock(), live_sessions)
        assert watcher is not None

        async def scenario() -> None:
            await watcher.tick()
            state = read_simulation(settings.RUN_DIR)
            write_simulation(settings.RUN_DIR, replace(state, reset_button_until_s=time.monotonic() + 60.0))
            for _ in range(10):
                await watcher.tick()
            await live_sessions.tick()

        # WHEN
        asyncio.run(scenario())
        # THEN
        assert Nest.objects.exists() is maintenance
        assert go2rtc.restarts == (0 if maintenance else 1)
        assert ("maintenance" in caplog.text) is maintenance

    @pytest.mark.django_db(transaction=True)
    def test_a_held_button_without_a_nest_cuts_nothing(self, settings: Settings) -> None:
        """With nothing to erase, go2rtc is not restarted, even before any device was noted."""
        # GIVEN
        settings.SIMULATION = True
        go2rtc = FakeGo2rtc()
        live_sessions = LiveSessions(go2rtc)
        watcher = make_reset_button(FakeBootClock(), live_sessions)
        assert watcher is not None

        async def scenario() -> None:
            await watcher.tick()
            state = read_simulation(settings.RUN_DIR)
            write_simulation(settings.RUN_DIR, replace(state, reset_button_until_s=time.monotonic() + 60.0))
            for _ in range(10):
                await watcher.tick()
            await live_sessions.tick()

        # WHEN
        asyncio.run(scenario())
        # THEN
        assert go2rtc.restarts == 0


class TestMakeNetworkWatcher:
    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize(("simulation", "link"), [(True, NetworkLink.ETHERNET), (False, NetworkLink.NONE)])
    def test_reads_the_simulation_or_nmcli(self, tmp_path: Path, simulation: bool, link: NetworkLink) -> None:
        """In simulation the network follows the file; outside, ``nmcli`` is asked, and stays ``unknown`` without it."""
        # GIVEN
        watcher = make_network_watcher(simulation, tmp_path, FakeBootClock())
        # WHEN
        asyncio.run(watcher.tick())
        # THEN
        assert watcher.status().link == link
        assert (watcher.status().status == ComponentStatus.UNKNOWN) is not simulation

    @pytest.mark.django_db(transaction=True)
    @pytest.mark.parametrize(
        ("service", "expected"), [(Service.NONE, False), (Service.SIESTE, True), (Service.SILENT, True)]
    )
    def test_in_service_follows_what_was_launched(self, service: Service, expected: bool) -> None:
        """The watcher is in service during a Sieste, its countdown included, and a silent watch."""
        # GIVEN
        set_mode_state(service, countdown_ends_at_s=500.0 if service == Service.SIESTE else None)
        # WHEN / THEN
        assert asyncio.run(read_in_service()) is expected


class RecordingSessions(LiveSessions):
    """Live sessions that note the cut in the journal of the test."""

    def __init__(self, journal: list[str]) -> None:
        super().__init__(FakeGo2rtc())
        self._journal = journal

    def cut(self, phone_ids: Iterable[int]) -> None:
        self._journal.append("cut")


class RecordingNetworkWatcher(NetworkWatcher):
    """A network watcher that only notes the wipe in the journal of the test."""

    def __init__(self, journal: list[str], clock: FakeBootClock) -> None:
        control = SimulatedNetworkControl(Path("unused"))
        super().__init__(control, SimulatedInternetProbe(Path("unused")), clock, Path("unused"), read_in_service)
        self._journal = journal

    async def wipe(self) -> None:
        self._journal.append("wipe")


@pytest.mark.django_db(transaction=True)
class TestReset:
    """What the held button does to the nest, the lives and the networks, in order."""

    @pytest.fixture(autouse=True)
    def _button(self, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
        """A button released at its first reading, held afterwards."""
        settings.SIMULATION = False
        readings = chain([False], repeat(True))
        monkeypatch.setattr(runtime_module.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(runtime_module, "read_reset_button", lambda: next(readings))
        self.journal: list[str] = []
        self.clock = FakeBootClock(uptime_s=1000.0)
        self.sent_after_s: float | None = None
        """Seconds of waiting after which the farewells have left; ``None`` when they never do."""

    async def _sleep(self, seconds: float) -> None:
        self.clock.uptime_s += seconds
        self.journal.append("sleep")
        if self.sent_after_s is not None and self.clock.uptime_s - 1000.0 >= self.sent_after_s:
            await sync_to_async(Delivery.objects.update)(status=DeliveryStatus.SENT)

    def _hold(self) -> None:
        watcher = make_reset_button(
            self.clock,
            RecordingSessions(self.journal),
            RecordingNetworkWatcher(self.journal, self.clock),
            self._sleep,
        )
        assert watcher is not None

        async def scenario() -> None:
            for _ in range(RESET_HOLD_READINGS + 1):
                await watcher.tick()

        asyncio.run(scenario())

    def _nest(self) -> None:
        Nest.objects.create(name="Test burrow", security_code_hash="hash")
        make_phone(person=make_person(is_admin=True))

    def test_lives_are_cut_before_the_wait(self) -> None:
        """A removed device loses its live at once, not after the farewells."""
        # GIVEN
        self._nest()
        self.sent_after_s = 2.0
        # WHEN
        self._hold()
        # THEN
        assert self.journal[:2] == ["cut", "sleep"]

    def test_farewells_leave_before_the_wipe(self) -> None:
        """The networks are wiped only once the goodbyes are sent."""
        # GIVEN
        self._nest()
        self.sent_after_s = 3.0
        # WHEN
        self._hold()
        # THEN
        assert self.journal == ["cut", "sleep", "sleep", "sleep", "wipe"]

    def test_wipe_does_not_wait_more_than_twenty_seconds(self) -> None:
        """Goodbyes that never leave do not keep the networks."""
        # GIVEN
        self._nest()
        # WHEN
        self._hold()
        # THEN
        assert self.clock.uptime_s == 1020.0
        assert self.journal[-1] == "wipe"

    def test_a_database_error_during_the_wait_does_not_skip_the_wipe(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Goodbyes that cannot be looked at are waited for as long as ever, logged once, and the networks go."""
        # GIVEN
        self._nest()

        def locked(kind: NotificationKind) -> bool:
            raise OperationalError("database is locked")

        monkeypatch.setattr(runtime_module, "is_sending", locked)
        # WHEN
        self._hold()
        # THEN
        assert self.clock.uptime_s == 1020.0
        assert self.journal[-1] == "wipe"
        assert [record.levelno for record in caplog.records if "goodbyes" in record.message] == [logging.ERROR]

    def test_without_a_nest_the_networks_are_wiped(self) -> None:
        """With no nest there is nobody to tell and no live to cut, but the networks are still erased."""
        # WHEN
        self._hold()
        # THEN
        assert self.journal == ["wipe"]

    @pytest.mark.parametrize("nest", [False, True])
    def test_nothing_happens_during_a_maintenance(self, nest: bool) -> None:
        """During an update the button does nothing, with a nest or without."""
        # GIVEN
        if nest:
            self._nest()
        set_mode_state(maintenance=True)
        # WHEN
        self._hold()
        # THEN
        assert self.journal == []
        assert Nest.objects.exists() is nest


class TestReadLive:
    def test_fresh_status_is_given(self, settings: Settings) -> None:
        """A status written during this boot, less than 3 s ago, is given as it is."""
        # GIVEN
        clock = FakeBootClock(uptime_s=100.0)
        live = make_live(99.0)
        write_live(settings.RUN_DIR, live)
        # WHEN
        result = read_live(make_runtime(clock), clock.read())
        # THEN
        assert result == live

    def test_no_file_is_none(self) -> None:
        """Without the file, the detection is not running."""
        # GIVEN
        clock = FakeBootClock(uptime_s=100.0)
        # WHEN / THEN
        assert read_live(make_runtime(clock), clock.read()) is None

    def test_old_status_is_none(self, settings: Settings) -> None:
        """A status more than 3 s old no longer proves that the detection runs."""
        # GIVEN
        clock = FakeBootClock(uptime_s=104.0)
        write_live(settings.RUN_DIR, make_live(100.0))
        # WHEN / THEN
        assert read_live(make_runtime(clock), clock.read()) is None

    def test_status_of_another_boot_is_none(self, settings: Settings) -> None:
        """A status left by a previous boot is not the detection of this one."""
        # GIVEN
        clock = FakeBootClock(boot_id="b", uptime_s=100.0)
        write_live(settings.RUN_DIR, make_live(100.0, boot_id="other"))
        # WHEN / THEN
        assert read_live(make_runtime(clock), clock.read()) is None


@pytest.mark.django_db(transaction=True)
class TestReadProbeHosts:
    def test_the_hosts_of_the_valid_subscriptions_and_of_the_zone(self, settings: Settings) -> None:
        """One name per push service; Infomaniak's only with a zone; refused and removed ones are left out."""
        # GIVEN
        settings.DNS_ZONE = ""
        make_phone(name="a", endpoint="https://push.example/one")
        make_phone(name="b", endpoint="https://push.example/two")
        refused = make_phone(name="c", endpoint="https://refused.example/x")
        PushSubscription.objects.filter(phone=refused).update(invalid_at=timezone.now())
        removed = make_phone(name="d", endpoint="https://removed.example/x")
        Phone.all_objects.filter(pk=removed.pk).update(revoked_at=timezone.now())
        # WHEN / THEN
        assert asyncio.run(read_probe_hosts()) == ["push.example"]
        settings.DNS_ZONE = "marmotte.example"
        assert asyncio.run(read_probe_hosts()) == ["api.infomaniak.com", "push.example"]


class TestCameraRelaunch:
    @pytest.mark.parametrize(
        ("simulation", "expected"), [(False, [["systemctl", "restart", "--no-block", "go2rtc.service"]]), (True, [])]
    )
    def test_the_watcher_of_the_runtime_restarts_go2rtc_by_systemd(
        self, simulation: bool, expected: list[list[str]], settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A silent go2rtc is restarted by ``systemctl`` outside simulation, and by nothing in simulation."""
        # GIVEN
        commands: list[list[str]] = []

        async def run(args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
            commands.append(list(args))
            return CommandResult(0, "", "")

        monkeypatch.setattr(runtime_module, "run_command", run)
        # The clock of the system can only be read on Linux.
        monkeypatch.setattr(runtime_module, "make_boot_clock", lambda simulation, run_dir: FakeBootClock())
        settings.SIMULATION = simulation
        set_runtime(None)
        watcher = get_runtime().camera_watcher
        assert watcher is not None
        relaunch = watcher._relaunch
        assert relaunch is not None
        # WHEN
        asyncio.run(relaunch(False))
        # THEN
        assert commands == expected
