from pytest_django import Settings

from marmotte.common.boot import SimulatedBootClock
from marmotte.common.boot import SystemBootClock
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import read_live
from marmotte.status.runtime import set_runtime
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.probes import AssumedNetworkProbe
from marmotte.status.utils.probes import SimulatedCameraProbe
from marmotte.status.utils.probes import SimulatedNetworkProbe
from marmotte.status.utils.probes import UncheckedCameraProbe


class TestRuntime:
    def test_is_built_once(self) -> None:
        """Every request gets the same runtime: the noise test and the state live in it."""
        # GIVEN
        set_runtime(None)
        # WHEN
        first = get_runtime()
        second = get_runtime()
        # THEN
        assert first is second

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

    def test_real_parts_outside_simulation(self, settings: Settings) -> None:
        """On the Pi, the boot clock is the system's, the camera is not checked yet and the network is taken as ok."""
        # GIVEN
        settings.SIMULATION = False
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SystemBootClock)
        assert isinstance(runtime.camera, UncheckedCameraProbe)
        assert isinstance(runtime.network, AssumedNetworkProbe)
        assert runtime.latest_state is None
        assert runtime.latest_at_s is None

    def test_simulated_parts_in_simulation(self, settings: Settings) -> None:
        """On the PC in simulation, the boot clock, the camera and the network follow the simulation file."""
        # GIVEN
        settings.SIMULATION = True
        set_runtime(None)
        # WHEN
        runtime = get_runtime()
        # THEN
        assert isinstance(runtime.boot_clock, SimulatedBootClock)
        assert isinstance(runtime.camera, SimulatedCameraProbe)
        assert isinstance(runtime.network, SimulatedNetworkProbe)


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
