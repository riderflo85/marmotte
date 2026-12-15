import time
from dataclasses import replace
from pathlib import Path

from marmotte.base.tests.linux_only import needs_linux
from marmotte.common.boot import BootReading
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.boot import SystemBootClock
from marmotte.common.boot import make_boot_clock
from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import write_simulation


class _FakeMonotonic:
    """A monotonic clock that moves only when the test says so."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@needs_linux
class TestSystemBootClock:
    def test_reads_boot_id_from_file(self, tmp_path: Path) -> None:
        """The boot identifier is the content of the given file, without its final newline."""
        # GIVEN
        boot_id_path = tmp_path / "boot_id"
        boot_id_path.write_text("0123abcd-0000-4000-8000-000000000000\n", encoding="utf-8")
        # WHEN
        reading = SystemBootClock(boot_id_path).read()
        # THEN
        assert reading.boot_id == "0123abcd-0000-4000-8000-000000000000"

    def test_boot_id_is_read_once(self, tmp_path: Path) -> None:
        """The identifier is kept: changing the file later does not change it."""
        # GIVEN
        boot_id_path = tmp_path / "boot_id"
        boot_id_path.write_text("first\n", encoding="utf-8")
        clock = SystemBootClock(boot_id_path)
        # WHEN
        boot_id_path.write_text("second\n", encoding="utf-8")
        # THEN
        assert clock.read().boot_id == "first"

    def test_uptime_increases(self, tmp_path: Path) -> None:
        """The uptime is the time since the boot, and it grows between two readings."""
        # GIVEN
        boot_id_path = tmp_path / "boot_id"
        boot_id_path.write_text("x\n", encoding="utf-8")
        clock = SystemBootClock(boot_id_path)
        # WHEN
        first = clock.read()
        time.sleep(0.01)
        second = clock.read()
        # THEN
        assert first.uptime_s > 0
        assert second.uptime_s > first.uptime_s


class TestSimulatedBootClock:
    def test_uptime_counts_from_simulated_boot(self, tmp_path: Path) -> None:
        """The uptime is the time elapsed on the monotonic clock since the simulated boot."""
        # GIVEN
        write_simulation(
            tmp_path,
            SimulationState(
                boot_id="b" * 32, boot_monotonic_s=100.0, camera=ComponentStatus.OK, network=ComponentStatus.OK
            ),
        )
        monotonic = _FakeMonotonic(105.0)
        # WHEN
        reading = SimulatedBootClock(tmp_path, monotonic).read()
        # THEN
        assert reading == BootReading(boot_id="b" * 32, uptime_s=5.0)

    def test_reboot_is_seen_at_next_read(self, tmp_path: Path) -> None:
        """A reboot written to the simulation file changes the identifier and restarts the uptime from zero."""
        # GIVEN
        state = SimulationState(
            boot_id="b" * 32, boot_monotonic_s=100.0, camera=ComponentStatus.OK, network=ComponentStatus.OK
        )
        write_simulation(tmp_path, state)
        monotonic = _FakeMonotonic(105.0)
        clock = SimulatedBootClock(tmp_path, monotonic)
        before = clock.read()
        # WHEN: a reboot at 200 s, read 2 s later.
        write_simulation(tmp_path, replace(state, boot_id="c" * 32, boot_monotonic_s=200.0))
        monotonic.now = 202.0
        after = clock.read()
        # THEN
        assert before == BootReading(boot_id="b" * 32, uptime_s=5.0)
        assert after == BootReading(boot_id="c" * 32, uptime_s=2.0)


class TestMakeBootClock:
    def test_simulation_gives_the_simulated_clock(self, tmp_path: Path) -> None:
        """With the simulation on, the clock reads the simulation file of the run folder."""
        # WHEN
        clock = make_boot_clock(simulation=True, run_dir=tmp_path)
        # THEN
        assert isinstance(clock, SimulatedBootClock)

    @needs_linux
    def test_no_simulation_gives_the_system_clock(self, tmp_path: Path) -> None:
        """With the simulation off, the clock reads the system's boot identifier and uptime."""
        # WHEN
        clock = make_boot_clock(simulation=False, run_dir=tmp_path)
        # THEN
        assert isinstance(clock, SystemBootClock)
