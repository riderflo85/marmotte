"""The restart of the babyphone that a parent asks for: when it is allowed, and how it is done."""

from collections.abc import Awaitable
from collections.abc import Callable
from functools import partial
from pathlib import Path

from marmotte.common.enums import FailureNotice
from marmotte.common.enums import Mode
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import WatchedPart
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.network.utils.command import RunCommand
from marmotte.status.utils.failure_watch import FailureWatch
from marmotte.status.utils.systemctl import systemctl

REBOOT_ONCE_S = 60.0
"""Seconds after an accepted request during which another one of the same boot is accepted without a second command:
logind refuses a reboot while one is under way, and the parent would be told to unplug the Pi during its shutdown."""

REPAIRED_BY_A_REBOOT = (WatchedPart.DETECTION, WatchedPart.SENDING, WatchedPart.MIC)
"""The parts whose failure a reboot may repair; not the camera. ``MIC`` only fails for a silent micro."""


def reboot_refusal(mode: Mode, failures: FailureWatch) -> RefusalCode | None:
    """Why the parents may not restart the babyphone now; ``None`` when they may."""
    if mode == Mode.MAINTENANCE:
        return RefusalCode.MAINTENANCE
    if all(failures.warning(part) == FailureNotice.NONE for part in REPAIRED_BY_A_REBOOT):
        return RefusalCode.REBOOT_NOT_NEEDED
    return None


def make_reboot(simulation: bool, run_dir: Path, run: RunCommand) -> Callable[[], Awaitable[None]]:
    """Return the way to reboot: ``systemctl reboot`` through ``run``, or a new simulated boot in simulation."""
    if not simulation:
        return partial(systemctl, run, "reboot")

    async def simulated() -> None:
        write_simulation(run_dir, new_boot(read_simulation(run_dir)))

    return simulated
