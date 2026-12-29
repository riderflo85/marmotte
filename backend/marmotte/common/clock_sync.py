"""Whether the time of day of the babyphone can be trusted.

The Pi has no clock that keeps the time while it is off: after a start without internet, its time of day is wrong until
it synchronises. A notification then holds no time at all.
"""

from pathlib import Path

from django.conf import settings

from marmotte.common.simulation import read_simulation

TIMESYNC_DIR = Path("/run/systemd/timesync")
"""Folder of ``systemd-timesyncd``, which creates the file ``synchronized`` in it at the first synchronisation of the
boot."""


def clock_synced() -> bool:
    """Whether the clock of the day was set since the boot; in simulation, what the simulation file says.

    Without the folder of ``systemd-timesyncd``, the machine sets its clock another way: it is taken as set.
    """
    if settings.SIMULATION:
        return read_simulation(settings.RUN_DIR).clock_synced
    return (TIMESYNC_DIR / "synchronized").exists() or not TIMESYNC_DIR.is_dir()
