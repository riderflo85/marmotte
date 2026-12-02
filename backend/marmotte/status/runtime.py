"""What the web service holds in memory between two requests: its clocks, its probes, the noise test and the last state.

One ``WebRuntime`` serves the whole process. The requests and the loop of the web (a thread of the same process) share
it: the noise test is started by a request and followed by the loop, and the state built by the loop is read by the
requests and by the event stream.
"""

import threading
from dataclasses import dataclass

from django.conf import settings

from marmotte.common.boot import BootClock
from marmotte.common.boot import BootReading
from marmotte.common.boot import make_boot_clock
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import LiveStatus
from marmotte.common.live_status import fresh_live_status
from marmotte.common.live_status import read_live_status
from marmotte.status.schemas import StateOut
from marmotte.status.utils.mic_test import MicTester
from marmotte.status.utils.probes import CameraProbe
from marmotte.status.utils.probes import NetworkProbe
from marmotte.status.utils.probes import make_probes


@dataclass
class WebRuntime:
    """The clocks, the probes, the noise test and the last state of the web service."""

    boot_clock: BootClock
    """Source of the boot readings: the system's, or the simulated one."""
    camera: CameraProbe
    """Way to know whether the camera works."""
    network: NetworkProbe
    """Way to know whether the network works."""
    tester: MicTester
    """The noise test of the micro."""
    latest_state: StateOut | None = None
    """The last state built by the loop of the web; ``None`` until it has built one."""
    latest_at_s: float | None = None
    """When ``latest_state`` was built, on ``time.monotonic()`` of this process; ``None`` with it."""


_runtime: WebRuntime | None = None
"""The runtime of the process, built at the first ``get_runtime()``."""
_runtime_lock = threading.Lock()
"""Covers the creation and the replacement of ``_runtime``."""


def _create_runtime() -> WebRuntime:
    """Build the runtime of the settings: simulated clock and probes on the PC in simulation, real ones otherwise."""
    camera, network = make_probes(settings.SIMULATION, settings.RUN_DIR)
    return WebRuntime(
        boot_clock=make_boot_clock(settings.SIMULATION, settings.RUN_DIR),
        camera=camera,
        network=network,
        tester=MicTester(),
    )


def get_runtime() -> WebRuntime:
    """Return the runtime of the process, built at the first call from ``settings.SIMULATION`` and ``settings.RUN_DIR``.

    The lock makes two requests that arrive together build it once, so that they share one noise test.
    """
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = _create_runtime()
        return _runtime


def set_runtime(runtime: WebRuntime | None) -> None:
    """Replace the runtime of the process by ``runtime``; ``None`` forgets it, so the next call builds a new one.

    For the tests, which install a runtime of doubles and leave none behind.
    """
    global _runtime
    with _runtime_lock:
        _runtime = runtime


def read_live(runtime: WebRuntime, boot: BootReading) -> LiveStatus | None:
    """Read the live status of the detection from the run folder; ``None`` if the detection is not running.

    Only a status written during this boot, at most ``LIVE_STATUS_MAX_AGE_S`` before ``boot``, counts
    (``fresh_live_status``). The folder is the one of ``settings.RUN_DIR``, read now; ``runtime`` is not used yet, it
    keeps the call the same for every reader of the state.
    """
    return fresh_live_status(read_live_status(settings.RUN_DIR / LIVE_STATUS_FILE_NAME), boot)
