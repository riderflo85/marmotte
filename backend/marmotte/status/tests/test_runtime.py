import pytest
from pytest_django import Settings

from marmotte.base.tests.linux_only import needs_linux
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.boot import SystemBootClock
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.ircut import PinctrlIrCutFilter
from marmotte.live.utils.ircut import SimulatedIrCutFilter
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.status.runtime import get_runtime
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
