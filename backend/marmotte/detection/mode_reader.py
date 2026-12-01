"""What the detection reads from the database: the mode state and the settings, kept in memory by a reader thread.

The loop of the micro never waits for the database. A thread reads the two rows every second and replaces a snapshot
in memory; the loop only reads that snapshot: it computes the mode from it and from the boot clock (so a countdown
ends on time without a new read), and it applies new settings between two hops. If the database does not answer, the
last snapshot stays; before any snapshot, the mode is the safe one, `sieste`.

The Django models are imported inside ``load_inputs_from_db``, so that this module (and the command line with
``--print``, and the bench) loads no Django.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from marmotte.common.boot import BootClock
from marmotte.common.enums import Mode
from marmotte.common.enums import Sensitivity
from marmotte.common.log_limit import LogLimiter
from marmotte.detection.pipeline import DetectionConfig
from marmotte.detection.pipeline import DetectionPipeline
from marmotte.modes.utils.machine import ModeSnapshot
from marmotte.modes.utils.machine import effective_mode

logger = logging.getLogger(__name__)

READ_EVERY_S = 1.0
"""Seconds between two reads of the database by the reader thread."""
THREAD_NAME = "detection-mode-reader"
"""Name of the reader thread."""


@dataclass(frozen=True)
class DetectionInputs:
    """What the detection needs from the database."""

    mode: ModeSnapshot
    """The fields the mode is computed from."""
    sensitivity: Sensitivity
    """Sensitivity of the detection chosen in the app."""
    pause_s: float
    """Anti-burst pause chosen in the app, in seconds."""


def load_inputs_from_db() -> DetectionInputs:
    """Read the mode state and the settings; close the connection of the calling thread when done.

    Django opens one connection per thread and never closes it by itself: the reader thread gives its own back after
    each read, so a thread that ends (or a test) never leaves one open.
    """
    # Imported here: they load Django, which `--print` and the bench must not.
    from django.db import connection

    from marmotte.modes.models import ModeState
    from marmotte.preferences.models import Preferences

    try:
        state = ModeState.load()
        preferences = Preferences.load()
        return DetectionInputs(
            mode=state.snapshot(),
            sensitivity=Sensitivity(preferences.sensitivity),
            pause_s=float(preferences.anti_burst_pause_s),
        )
    finally:
        connection.close()


class ModeReader:
    """Keep the last inputs read from the database, refreshed by a thread of its own.

    ``inputs`` is replaced as a whole (never changed in place): the loop of the micro, which reads it, needs no lock.
    """

    def __init__(self, load: Callable[[], DetectionInputs], every_s: float = READ_EVERY_S) -> None:
        self._load = load
        self._every_s = every_s
        self._inputs: DetectionInputs | None = None
        self._log_limiter = LogLimiter()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def inputs(self) -> DetectionInputs | None:
        """The last inputs read, or ``None`` while no read has worked."""
        return self._inputs

    def refresh(self) -> None:
        """Read the inputs once; if that fails, whatever the error, keep the previous ones and log it once a minute."""
        try:
            self._inputs = self._load()
        except Exception as error:
            # Any error, not only the database's: the thread must never die, nor the loop of the micro stop.
            self.log_failure("read", "Cannot read the mode and the settings; keeping the last ones", error)

    def log_failure(self, key: str, message: str, error: Exception) -> None:
        """Log ``message`` as a warning, with the traceback of ``error``, at most once a minute for each ``key``.

        The limiter belongs to the reader, not to the module: two readers (two tests) never hide each other's logs.
        """
        if self._log_limiter.allow(key):
            logger.warning(message, exc_info=error)

    def start(self) -> None:
        """Start the thread that calls ``refresh`` every ``every_s`` seconds until ``stop``."""
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the thread and wait for it; does nothing if it never started."""
        self._stopped.set()
        if self._thread is not None:
            self._thread.join()

    def _run(self) -> None:
        while not self._stopped.wait(self._every_s):
            self.refresh()


def current_mode(reader: ModeReader, boot_clock: BootClock) -> Mode:
    """Return the mode now: computed from the inputs in memory and the boot clock, `sieste` before any inputs.

    The loop of the micro calls it at every hop: whatever goes wrong while the mode is computed (the boot clock, the
    simulation file), the mode is `sieste`, the safe one, as without inputs, and the error is logged once a minute.
    """
    inputs = reader.inputs
    if inputs is None:
        return Mode.SIESTE
    try:
        return effective_mode(inputs.mode, boot_clock.read())
    except Exception as error:
        reader.log_failure("mode", "Cannot compute the mode; taking sieste", error)
        return Mode.SIESTE


def follow_preferences(
    pipeline: DetectionPipeline, reader: ModeReader, starting: DetectionConfig
) -> Callable[[], None]:
    """Return a function that gives the pipeline the settings of the reader whenever they differ from what it runs on.

    ``starting`` is the config the pipeline was built with, passed explicitly: what the reader holds when this is
    called may be newer (a read can land between the building of the pipeline and now), and it must still reach the
    pipeline. The command line builds the pipeline from the first read, or from its own options if that read failed:
    the first read that works then applies, if it differs.
    """
    applied = (starting.sensitivity, starting.pause_s)

    def follow() -> None:
        nonlocal applied
        inputs = reader.inputs
        if inputs is None:
            return
        wanted = (inputs.sensitivity, inputs.pause_s)
        if wanted != applied:
            pipeline.reconfigure(*wanted)
            applied = wanted

    return follow
