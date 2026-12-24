import asyncio
import logging
import time
from dataclasses import replace

import pytest
from pytest_django import Settings

from marmotte.base.tests.linux_only import needs_linux
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.boot import SystemBootClock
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
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.status import runtime as runtime_module
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import make_name_watcher
from marmotte.status.runtime import make_reset_button
from marmotte.status.runtime import read_live
from marmotte.status.runtime import set_runtime
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.probes import AssumedNetworkProbe
from marmotte.status.utils.probes import SimulatedNetworkProbe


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
        """On the Pi, the clock, the IR-cut filter and the certificate are real ones, and the network is taken as ok."""
        # GIVEN
        settings.SIMULATION = False
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SystemBootClock)
        assert isinstance(runtime.network, AssumedNetworkProbe)
        assert isinstance(runtime.ircut, PinctrlIrCutFilter)
        assert isinstance(runtime.certificate_watcher, CertificateWatcher)
        assert runtime.name_watcher is None
        assert runtime.applied_day_night is None
        assert runtime.latest_state is None
        assert runtime.latest_at_s is None

    def test_simulated_parts_in_simulation(self, settings: Settings) -> None:
        """On the PC in simulation, the clock, the network, the IR-cut filter and the certificate are simulated ones."""
        # GIVEN
        settings.SIMULATION = True
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SimulatedBootClock)
        assert isinstance(runtime.network, SimulatedNetworkProbe)
        assert isinstance(runtime.ircut, SimulatedIrCutFilter)
        assert isinstance(runtime.certificate_watcher, CertificateWatcher)
        assert runtime.name_watcher is None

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
