"""The test with a noise made by the parent: 5 seconds in which the micro has to hear a sound well above the room."""

import logging
import math
import threading

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicTestState
from marmotte.common.enums import RefusalCode
from marmotte.common.live_status import LiveStatus

logger = logging.getLogger(__name__)

MIC_TEST_DURATION_S = 5.0
"""Length of the test, in seconds of the boot clock."""
MIC_TEST_MARGIN_DB = 12.0
"""How far above the noise floor of the start a hop must rise for the test to pass, in dB (to tune on the Pi)."""
MIC_TEST_MIN_LISTENING_S = 30.0
"""Seconds the detection must have listened before a test can start. During its first 10 s its noise floor takes the
level of the room, then comes down to a quieter one with a time constant of 2 s: a test started sooner would compare
the hops with the floor of a loud room and fail wrongly. 30 s leaves it time to come back down (in simulation, a test
failed at 10 s of listening and passed at 26 s)."""


class MicTester:
    """Runs the noise test, in the memory of the web service.

    ``start`` is called by the API (a request thread) and ``tick`` by the loop of the web service, which may be other
    threads: a lock keeps the state and the start of the test consistent between them. It is held for a few
    assignments only, so it costs nothing.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = MicTestState.IDLE
        self._boot_id = ""
        self._pid = 0
        self._started_s = 0.0
        self._floor_db = 0.0
        self._loudest_db = -math.inf

    @property
    def state(self) -> MicTestState:
        """The state of the test: the last result stays until the next ``start``; ``IDLE`` before the first test."""
        with self._lock:
            return self._state

    def start(self, live: LiveStatus | None, boot: BootReading) -> None:
        """Start the test: remember the boot, the detection process, the instant and the noise floor of the start.

        Raise ``ActionRefused``, in this order, with ``TEST_RUNNING`` if a test is running, with
        ``DETECTION_UNAVAILABLE`` if ``live`` (the fresh live status) is ``None`` (without the detection there is no
        floor to compare with), or with ``DETECTION_STARTING`` if the detection has listened for less than
        ``MIC_TEST_MIN_LISTENING_S``. A refusal changes nothing and writes nothing in the log; a test that starts writes
        one INFO line with the noise floor of the start.
        """
        with self._lock:
            if self._state is MicTestState.RUNNING:
                raise ActionRefused(RefusalCode.TEST_RUNNING, "a noise test is already running")
            if live is None:
                raise ActionRefused(RefusalCode.DETECTION_UNAVAILABLE, "the detection is not running")
            if live.listening_s < MIC_TEST_MIN_LISTENING_S:
                raise ActionRefused(RefusalCode.DETECTION_STARTING, "the detection has just started listening")
            self._boot_id = boot.boot_id
            self._pid = live.pid
            self._started_s = boot.uptime_s
            self._floor_db = live.floor_db
            self._loudest_db = -math.inf
            self._state = MicTestState.RUNNING
        logger.info("Noise test started: floor_db=%.1f", live.floor_db)

    def tick(self, live: LiveStatus | None, boot: BootReading) -> MicTestState | None:
        """Return the result of the test, once, when it is known; ``None`` while it is not.

        ``live`` is the fresh live status (``None`` if the detection is not running). The result is ``UNAVAILABLE``
        if the boot is not the one of the start (a reboot, simulated or not: the uptime started again), if ``live``
        comes from another detection process than the one of the start (it restarted: its history of hops and its noise
        floor started again, so the window can no longer be judged), or, after the end of the window, without ``live``.
        The first two end the test at once, without waiting for the end of the window: waiting would only delay the same
        answer. Otherwise the result is ``PASSED`` if a hop of the window rose ``MIC_TEST_MARGIN_DB`` above the floor
        of the start, ``FAILED`` if not. The hops are those seen by every tick of the test, not only by the last one:
        the history of the live status holds 6 seconds, the window 5, and a result that comes late (a loop held up by a
        busy database) would no longer see a hop of the first moments, so the loudest hop of the window is kept as it
        comes.

        After the end of the window, the test waits for a live status that reaches the end: an older file may lack the
        last hops (a loud one may not be written yet), or come from a detection that died during the window. In the
        second case the file turns stale within a few seconds, and the result is ``UNAVAILABLE``, never ``FAILED``.
        """
        with self._lock:
            if self._state is not MicTestState.RUNNING:
                return None
            if boot.boot_id != self._boot_id or (live is not None and live.pid != self._pid):
                self._state = MicTestState.UNAVAILABLE
                return self._state
            ends_s = self._started_s + MIC_TEST_DURATION_S
            if live is not None:
                self._remember_loudest(live, ends_s)
            if boot.uptime_s < ends_s:
                return None
            if live is None:
                self._state = MicTestState.UNAVAILABLE
            elif live.uptime_s < ends_s:
                return None
            elif self._loudest_db >= self._floor_db + MIC_TEST_MARGIN_DB:
                self._state = MicTestState.PASSED
            else:
                self._state = MicTestState.FAILED
            return self._state

    def remaining_s(self, boot: BootReading) -> float | None:
        """Return the seconds left of the running test, ``None`` if none runs.

        It is zero while the result is awaited, and after a change of boot (the next ``tick`` ends the test).
        """
        with self._lock:
            if self._state is not MicTestState.RUNNING:
                return None
            if boot.boot_id != self._boot_id:
                return 0.0
            return max(0.0, self._started_s + MIC_TEST_DURATION_S - boot.uptime_s)

    def level_db(self, live: LiveStatus | None) -> float | None:
        """Return the level of the sound for the gauge of the app: only during a test, and only if ``live`` is there."""
        with self._lock:
            if self._state is not MicTestState.RUNNING or live is None:
                return None
            return live.level_db

    def _remember_loudest(self, live: LiveStatus, ends_s: float) -> None:
        """Keep the loudest level among the hops of ``live`` inside the window, from the start to ``ends_s``.

        Called with the lock held.
        """
        for uptime_s, level_db in live.recent:
            if self._started_s <= uptime_s <= ends_s:
                self._loudest_db = max(self._loudest_db, level_db)
