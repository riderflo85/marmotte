"""One round of the loop of the web service: the failures, the start-up, the micro, the camera, the IR-cut filter and
the state.

The loop runs one round every ``LOOP_EVERY_S`` seconds (the task that waits and runs it is in ``loop_task.py``); a
round is a plain synchronous function, so it is tested without ``asyncio``.
"""

import logging
import time
from collections.abc import Callable
from datetime import datetime

from django.utils import timezone

from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import MicStatus
from marmotte.common.enums import MicTestState
from marmotte.common.enums import WatchedPart
from marmotte.common.log_limit import LogLimiter
from marmotte.live.utils.ircut import IrCutError
from marmotte.modes.models import ModeState
from marmotte.modes.utils.actions import start_boot
from marmotte.modes.utils.machine import STARTUP_MAX_S
from marmotte.modes.utils.machine import effective_mode
from marmotte.preferences.models import Preferences
from marmotte.status.runtime import WebRuntime
from marmotte.status.runtime import is_sending_working
from marmotte.status.runtime import read_live
from marmotte.status.schemas import StateOut
from marmotte.status.utils.failure_notices import failed_at
from marmotte.status.utils.failure_notices import tell_failures
from marmotte.status.utils.failures import FAILED_AFTER_S
from marmotte.status.utils.mic import mic_status
from marmotte.status.utils.mic_incidents import MicIncidentTracker
from marmotte.status.utils.state import build_state

logger = logging.getLogger(__name__)

LOOP_EVERY_S = 0.5
"""Seconds between two rounds of the loop of the web service."""

STARTUP_EXTRA_S = 60.0
"""Seconds the start-up may still wait for the detection and the micro, after ``STARTUP_MAX_S`` and after the first
round of the web: it always ends."""


def is_ready(mic: MicStatus, camera: CameraStatus, network: ComponentStatus) -> bool:
    """Whether the micro, the camera and the network all work: the wait after the boot can end before two minutes.

    A camera on demand that sleeps (``standby``) counts as working: it is checked only when the live opens (D61).
    """
    return mic == MicStatus.OK and camera in (CameraStatus.OK, CameraStatus.STANDBY) and network == ComponentStatus.OK


def _save_flag(row: ModeState, field: str, value: bool) -> None:
    """Write the one flag ``field`` of ``row``, and nothing else: the API may have changed another field meanwhile."""
    setattr(row, field, value)
    row.save(update_fields=[field, "updated_at"])


def _log_test_result(result: MicTestState) -> None:
    """Write the result of the noise test in the log, once: the tester gives each result one time, to one round."""
    match result:
        case MicTestState.PASSED:
            logger.info("Noise test passed")
        case MicTestState.FAILED:
            logger.warning("Noise test failed: the micro is out of order until a passing test")
        case MicTestState.UNAVAILABLE:
            logger.info("Noise test unavailable: it could not be judged")


class WebLoop:
    """The rounds of the web service: the one object that follows the micro and the start-up over time."""

    def __init__(
        self,
        runtime: WebRuntime,
        clock: Callable[[], datetime] = timezone.now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """``clock`` gives the time of the day, for the notifications; ``monotonic`` dates the state kept in memory.

        ``monotonic`` also spaces the error lines about the IR-cut filter by a minute.
        """
        self._runtime = runtime
        self._clock = clock
        self._monotonic = monotonic
        self._incidents = MicIncidentTracker()
        self._log_limiter = LogLimiter(clock=monotonic)

    def run_once(self) -> StateOut:
        """Run one round and return the state it built, which is also kept in ``runtime.latest_state``.

        The boot clock, the time of the day, the row of the mode, the live status, the camera, the network and the last
        round of the notifications service are read once, at the start. The failures of the watched parts are noted
        next, before anything is written: a card that refuses writes fails every round at its first write. Then, in
        order:

        1. the start-up of this boot, if it is not done and the micro, the camera and the network work, or if the wait
           is over (``_is_start_over``);
        2. the end of the noise test, if it is due: a failed test puts the micro out of order, a passed one back in
           order, a test that could not be judged changes nothing;
        3. the incidents of the micro (``MicIncidentTracker``), with the state of the micro after the test;
        4. the failures to announce, and the returns (``tell_failures``);
        5. the failure of the camera accepted by a parent, forgotten once the camera works again;
        6. the position of the IR-cut filter: the choice of the parents is set on the filter when it differs from the
           position set last (the first round of a web service sets it, whatever it is). A filter that fails does not
           stop the round: the error is written at most once a minute and the next round tries again.

        A round writes in the log only what happened in it: the start-up, the result of the noise test, a micro incident
        told, an accepted failure of the camera forgotten, a position of the filter set or refused. A round with nothing
        to do writes nothing.

        The round writes only the fields it owns (``mic_test_failed``, ``mic_failure_notified``,
        ``camera_failure_accepted``, the three ``*_notice``, and what ``start_boot`` writes in its own transaction),
        never the whole row read at the start: an action of the parents may have changed the mode since, and a
        whole-row save would undo it.
        """
        runtime = self._runtime
        now = self._clock()
        boot = runtime.boot_clock.read()
        row = ModeState.load()
        live = read_live(runtime, boot)
        camera = runtime.camera.status()
        network = runtime.network.status().status
        mic = mic_status(live, row.mic_test_failed)
        failures = runtime.failures
        failures.observe(
            boot,
            boot_done=row.boot_id == boot.boot_id,
            maintenance=row.maintenance,
            detection=live is not None,
            sending=is_sending_working(boot),
            camera=camera,
            # Without the noise test: a failed test must not hide a micro that is silent.
            mic=mic_status(live, False),
        )

        if row.boot_id != boot.boot_id and (
            is_ready(mic, camera, network) or self._is_start_over(boot, live is not None, mic)
        ):
            detection_failed_at = None
            if live is None:
                detection_failed_at = failed_at(failures.memory(WatchedPart.DETECTION), boot, now)
            start_boot(boot, mic, detection_failed_at=detection_failed_at, now=now)
            row = ModeState.load()

        result = runtime.tester.tick(live, boot)
        match result:
            case MicTestState.FAILED if not row.mic_test_failed:
                _save_flag(row, "mic_test_failed", True)
            case MicTestState.PASSED if row.mic_test_failed:
                _save_flag(row, "mic_test_failed", False)
        if result is not None:
            _log_test_result(result)
        mic = mic_status(live, row.mic_test_failed)

        mode = effective_mode(row.snapshot(), boot)
        self._incidents.step(row, mode, mic, boot, now, detection_running=live is not None)
        tell_failures(failures, row, mode, mic, boot, now)

        if camera == CameraStatus.OK and row.camera_failure_accepted:
            _save_flag(row, "camera_failure_accepted", False)
            logger.info("Accepted camera failure cleared: the camera is back")

        self._apply_day_night()

        state = build_state(runtime)
        # The state first: a reader that sees the new instant finds the new state, never an old one behind it.
        runtime.latest_state = state
        runtime.latest_at_s = self._monotonic()
        return state

    def _is_start_over(self, boot: BootReading, detection: bool, mic: MicStatus) -> bool:
        """Whether the start-up stops waiting for the babyphone to be ready.

        Not before ``STARTUP_MAX_S``. Then at the first of: the detection failed for ``FAILED_AFTER_S``; the detection
        runs and the micro is judged; ``STARTUP_EXTRA_S`` after the later of ``STARTUP_MAX_S`` and the first round of
        this web service. A web restarted around the second minute thus does not announce a detection that comes back.
        """
        if boot.uptime_s < STARTUP_MAX_S:
            return False
        failures = self._runtime.failures
        since_s = failures.memory(WatchedPart.DETECTION).failed_since_s
        if since_s is not None and boot.uptime_s - since_s >= FAILED_AFTER_S:
            return True
        if detection and mic != MicStatus.UNKNOWN:
            return True
        return boot.uptime_s >= max(STARTUP_MAX_S, failures.first_observed_s) + STARTUP_EXTRA_S

    def _apply_day_night(self) -> None:
        """Set the choice of the parents on the IR-cut filter if it is not the position set last (step 6 of a round)."""
        runtime = self._runtime
        wanted = DayNight(Preferences.load().day_night)
        if wanted == runtime.applied_day_night:
            return
        try:
            runtime.ircut.apply(wanted)
        except IrCutError as error:
            # The position stays unknown or old: nothing is recorded, so the next round asks again.
            if self._log_limiter.allow("ircut"):
                logger.error("IR-cut filter could not be set to %s: %s", wanted.value, error)
            return
        runtime.applied_day_night = wanted
        logger.info("IR-cut filter set to %s", wanted.value)
