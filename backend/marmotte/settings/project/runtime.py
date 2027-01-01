"""Settings for what changes while the babyphone runs: the run folder and the simulation."""

import os
from pathlib import Path

from marmotte.settings import get_config_value
from marmotte.settings import to_bool
from marmotte.settings.project.data import DATA_DIR

SYSTEM_RUN_DIR = Path("/run/marmotte")
"""Run folder of the Pi, in RAM, created at each boot by systemd-tmpfiles (``system/marmotte``): shared by the services
and the programs launched by hand that may write in it."""


def _default_run_dir() -> str:
    """The system run folder if it exists and this user may write in it, else "marmotte" in the user's runtime folder
    (in RAM on Linux), else "run" in the data folder."""
    if SYSTEM_RUN_DIR.is_dir() and os.access(SYSTEM_RUN_DIR, os.W_OK):
        return str(SYSTEM_RUN_DIR)
    xdg_runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    return str(Path(xdg_runtime_dir) / "marmotte") if xdg_runtime_dir.strip() else str(DATA_DIR / "run")


RUN_DIR = get_config_value("MARMOTTE_RUN_DIR", default=_default_run_dir(), cast=Path)
"""Run folder: the files that change all the time and must not wear the SD card (live status of the detection, lock
of the web loop, simulation file). Read it where it is used (``settings.RUN_DIR``), never at the import of a module."""

SIMULATION = get_config_value("MARMOTTE_SIMULATION", default="false", cast=to_bool)
"""Whether the boot clock, the camera and the network are simulated (PC only): their state comes from the simulation
file of ``RUN_DIR``, changed with ``manage.py simulate``. Read it where it is used, like ``RUN_DIR``."""
