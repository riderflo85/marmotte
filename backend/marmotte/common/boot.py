"""Clock of the boot: which boot this is, and the time since the Pi was switched on.

The Pi has no clock that keeps the time while it is off: its time of day is wrong until it is synchronised, then it
jumps. Delays are therefore measured since the boot (``CLOCK_BOOTTIME``), which the time of day never moves, and a
delay written down is tied to the identifier of its boot.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from marmotte.common.simulation import read_simulation


@dataclass(frozen=True)
class BootReading:
    """What the boot clock says at one moment."""

    boot_id: str
    """Identifier of the current boot."""
    uptime_s: float
    """Seconds since the boot (``CLOCK_BOOTTIME``, not moved by the clock of the day)."""


class BootClock(Protocol):
    """A source of boot readings: the system's, or the simulated one."""

    def read(self) -> BootReading:
        """Return the identifier of the current boot and the seconds since it started."""
        ...


class SystemBootClock:
    """The real boot clock: the kernel's boot identifier (read once) and ``CLOCK_BOOTTIME``."""

    def __init__(self, boot_id_path: Path = Path("/proc/sys/kernel/random/boot_id")) -> None:
        self._boot_id = boot_id_path.read_text(encoding="utf-8").strip()

    def read(self) -> BootReading:
        return BootReading(boot_id=self._boot_id, uptime_s=time.clock_gettime(time.CLOCK_BOOTTIME))


class SimulatedBootClock:
    """A boot clock for the PC: the identifier and the instant of the boot come from the simulation file.

    The file is read again at each reading, so a reboot simulated by ``manage.py simulate reboot`` is seen at once,
    by every process. ``monotonic`` is injected so that a test never waits.
    """

    def __init__(self, run_dir: Path, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._run_dir = run_dir
        self._monotonic = monotonic

    def read(self) -> BootReading:
        state = read_simulation(self._run_dir)
        return BootReading(boot_id=state.boot_id, uptime_s=self._monotonic() - state.boot_monotonic_s)


def make_boot_clock(simulation: bool, run_dir: Path) -> BootClock:
    """Return the simulated boot clock when ``simulation`` is on, the system's otherwise."""
    return SimulatedBootClock(run_dir) if simulation else SystemBootClock()
