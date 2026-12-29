"""The failures of the watched parts, followed round after round in the memory of the web service.

The rules of one part are pure and live in ``failures.py``; here is what they need around them: when a failure counts,
what each part looks like now, and the last one repaired.
"""

from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import WatchedPart
from marmotte.modes.utils.machine import STARTUP_MAX_S
from marmotte.status.utils.failures import FailureMemory
from marmotte.status.utils.failures import observe
from marmotte.status.utils.failures import warning

WEB_GRACE_S = 30.0
"""Seconds, from the first observation of a boot, during which a web service counts and warns of nothing."""

REPAIRED_SHOWN_S = 43_200.0
"""Seconds a repaired failure is still told by the app: twelve hours."""


class FailureWatch:
    """Follows the four watched parts; written by the loop of the web, read by the requests and the queue rescue."""

    def __init__(self) -> None:
        self._reset("")

    def _reset(self, boot_id: str) -> None:
        """Forget everything: nothing of another boot says anything about this one."""
        self._boot_id = boot_id
        self._uptime_s = 0.0
        self._memories = {part: FailureMemory() for part in WatchedPart}
        self._statuses = dict.fromkeys(WatchedPart, ComponentStatus.UNKNOWN)
        self._repaired: tuple[WatchedPart, float] | None = None
        self._detection_seen = False
        self.image_seen = False
        """Whether an image came since the last failure of the camera: a sleeping camera works, it proves nothing."""
        self._counts = False
        self.first_observed_s = 0.0
        """Uptime of the first observation of this boot."""
        self.starting = True
        """Whether the babyphone still loads: a part that is absent is not yet a failure."""

    def observe(
        self,
        boot: BootReading,
        *,
        boot_done: bool,
        maintenance: bool,
        detection: bool,
        sending: bool,
        camera: CameraStatus,
        mic: MicStatus,
    ) -> None:
        """Note one round: ``boot_done`` says that the start-up of this boot is done, ``detection`` and ``sending`` that
        they work."""
        if boot.boot_id != self._boot_id:
            self._reset(boot.boot_id)
            self.first_observed_s = boot.uptime_s
        self._uptime_s = boot.uptime_s
        if camera in (CameraStatus.OK, CameraStatus.FAILED):
            self.image_seen = camera == CameraStatus.OK
        self._detection_seen = self._detection_seen or detection
        # Never from the mode: the silent watch is not ``starting``, and a card that refuses writes would stay so.
        self.starting = boot.uptime_s < STARTUP_MAX_S and not (boot_done and self._detection_seen)
        self._counts = not self.starting and not maintenance and boot.uptime_s - self.first_observed_s >= WEB_GRACE_S
        absent = ComponentStatus.UNKNOWN if self.starting else ComponentStatus.FAILED
        self._statuses = {
            WatchedPart.DETECTION: ComponentStatus.OK if detection else absent,
            WatchedPart.SENDING: ComponentStatus.OK if sending else absent,
            WatchedPart.CAMERA: _status_of(camera == CameraStatus.FAILED, camera == CameraStatus.UNKNOWN),
            WatchedPart.MIC: _status_of(mic == MicStatus.SILENT, mic == MicStatus.UNKNOWN),
        }
        failed = {
            WatchedPart.DETECTION: not detection,
            WatchedPart.SENDING: not sending,
            WatchedPart.CAMERA: camera == CameraStatus.FAILED,
            WatchedPart.MIC: mic == MicStatus.SILENT,
        }
        for part, old in self._memories.items():
            new = observe(old, failed[part], boot.uptime_s, counts=self._counts)
            self._memories[part] = new
            # Only a failure that counted when it started is a repair: each switch-on would show one otherwise.
            if part != WatchedPart.MIC and new.failed_since_s is None and old.failed_since_s in old.failures:
                self._repaired = (part, boot.uptime_s)

    def status(self, part: WatchedPart) -> ComponentStatus:
        """What ``part`` looks like at the last observation."""
        return self._statuses[part]

    def warning(self, part: WatchedPart) -> FailureNotice:
        """What is to be said of ``part`` now; nothing while failures do not count."""
        if not self._counts:
            return FailureNotice.NONE
        return warning(self._memories[part], self._uptime_s)

    def memory(self, part: WatchedPart) -> FailureMemory:
        """What is remembered of ``part``."""
        return self._memories[part]

    def last_repaired(self, uptime_s: float) -> tuple[WatchedPart, float] | None:
        """The part repaired last and the seconds since, ``REPAIRED_SHOWN_S`` at most; never the micro."""
        # Read once: the loop may replace or forget it meanwhile.
        repaired = self._repaired
        if repaired is None or uptime_s - repaired[1] > REPAIRED_SHOWN_S:
            return None
        # ``uptime_s`` may be older than the repair: read just before it, or before a simulated reboot.
        return repaired[0], max(0.0, uptime_s - repaired[1])


def _status_of(failed: bool, unknown: bool) -> ComponentStatus:
    """The status of a part that says itself when it cannot be judged."""
    if failed:
        return ComponentStatus.FAILED
    return ComponentStatus.UNKNOWN if unknown else ComponentStatus.OK
