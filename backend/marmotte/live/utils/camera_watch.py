"""The camera watcher: the real state of the camera, worked out from go2rtc, and the preload kept in line.

Once a second a task of the web service calls ``CameraWatcher.tick``: it reads the setting of the parents (camera
permanent or on demand), asks go2rtc how the video source does, decides the state of the camera, restarts go2rtc if a
parent watches a camera that stays without an image (``camera_repair``) and otherwise corrects the preload of go2rtc if
it does not match the setting. The views and the loop of the web read the state with ``status``, which
asks nothing. The rules are in the design of lot 5 (« La caméra »).

Only the video counts: the source is judged by its byte counter, which grows when images arrive. go2rtc that cannot be
asked, or that has no stream, gives no image, as a camera that sends nothing does; but a go2rtc that restarts for a few
seconds does not change the state read just before (``CAMERA_STALE_S``).
"""

import logging
import time
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass

from asgiref.sync import sync_to_async

from marmotte.common.enums import CameraStatus
from marmotte.common.log_limit import LogLimiter
from marmotte.live.utils.camera_repair import RelaunchPlan
from marmotte.live.utils.go2rtc import STREAM_NAME
from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.preferences.models import Preferences

logger = logging.getLogger(__name__)

CAMERA_POLL_S = 1.0
"""Seconds between two rounds of the watcher."""

CAMERA_STALE_S = 5.0
"""Seconds after which the last image is no longer recent, and a parent who waits for one without success has seen a
failure. Also how long the state read from go2rtc is kept when it cannot be asked (a restart, a stream not back yet)."""

CAMERA_GRACE_S = 15.0
"""Seconds, from the first round, during which a camera that gave no image is unknown and not yet failed: the Pi starts
go2rtc and the camera after the web service, and the setting that switches the camera to permanent starts it again."""

PRELOAD_RETRY_S = 30.0
"""Seconds a permanent camera stays failed before the preload is put again, and the least time between two of those."""

PRELOAD_GRACE_S = 5.0
"""Seconds the preload stays absent before it is put, and present before it is put again. go2rtc puts its own preload
about one second after its start, and a second request stops the camera the first one started."""

FAILED_NO_IMAGE = f"no image for {CAMERA_STALE_S:g} s"
"""Why a camera that should run is failed: nothing arrived in the last ``CAMERA_STALE_S`` seconds."""

FAILED_UNASKED = "no answer from go2rtc about the stream"
"""Why a camera is failed when go2rtc does not answer (or has no stream) and no image is recent."""

FAILED_OPENING = "the live opened without an image"
"""Why a camera on demand is failed: a parent opened the live and no image came."""


async def read_camera_on_demand() -> bool:
    """Return whether the parents chose the camera on demand; the database is read in a thread, not in the loop."""
    preferences = await sync_to_async(Preferences.load)()
    return preferences.camera_on_demand


@dataclass(frozen=True)
class _Reading:
    """What go2rtc answered in a round: how the stream does, and whether it is preloaded."""

    info: StreamInfo
    """How the stream does; it exists, otherwise there is no reading."""

    preloaded: bool
    """Whether go2rtc keeps the camera on without a viewer."""


class CameraWatcher:
    """Follows the camera through go2rtc, round after round, with the monotonic clock ``monotonic``.

    One task runs ``tick`` every ``CAMERA_POLL_S`` seconds; ``status`` may be read from any thread (it reads one
    attribute). ``video_stuck`` reads two attributes that a round sets one after the other, with nothing awaited between
    them: read it from the event loop that runs ``tick``. ``read_on_demand`` reads the setting of the parents, and
    ``monotonic`` is injected so that a test never waits. ``relaunch`` restarts go2rtc, told whether it answers; without
    one, go2rtc is never restarted.
    """

    name = "camera watcher"
    """What the task that runs it calls it in its log."""
    every_s = CAMERA_POLL_S
    """Seconds between two rounds."""

    def __init__(
        self,
        api: Go2rtcApi,
        read_on_demand: Callable[[], Awaitable[bool]],
        monotonic: Callable[[], float] = time.monotonic,
        relaunch: Callable[[bool], Awaitable[None]] | None = None,
    ) -> None:
        self._api = api
        self._relaunch = relaunch
        self._read_on_demand = read_on_demand
        self._monotonic = monotonic
        self._limiter = LogLimiter(clock=monotonic)
        self._status = CameraStatus.UNKNOWN
        self._status_since: float | None = None
        """When the state became what it is, ``None`` before the first round."""
        self._reset_memory()

    def _reset_memory(self) -> None:
        """Forget everything seen so far, the state apart."""
        self._plan = RelaunchPlan()
        """When go2rtc is to be restarted."""
        self._on_demand: bool | None = None
        """The setting at the last round."""
        self._grace_from: float | None = None
        """Where the grace starts: the first round, the first one after ``forget``, a switch to permanent."""
        self._last_bytes: int | None = None
        """The bytes of the video source at the last round that reached go2rtc."""
        self._last_image_at: float | None = None
        """When the bytes of the video source last changed."""
        self._failed_opening = False
        """Whether a viewer waited ``CAMERA_STALE_S`` for an image in vain, and no image came since."""
        self._video_running = False
        """Whether go2rtc ran the video source at the last round; false when that round got no answer."""
        self._viewer_since: float | None = None
        """Since when a viewer is there without a break, on demand only."""
        self._last_kick_at: float | None = None
        """When the preload was last put again, or go2rtc restarted."""
        self._preload_absent_since: float | None = None
        """Since when the preload is missing without a break, counted again from each put."""
        self._preload_present_since: float | None = None
        """Since when the preload is there without a break."""
        self._read_status: CameraStatus | None = None
        """The state of the last round that read go2rtc, if it was ``OK`` or ``STANDBY``; ``None`` otherwise."""
        self._read_at: float | None = None
        """When ``_read_status`` was judged."""

    def status(self) -> CameraStatus:
        """Return the state of the camera as of the last round; ``UNKNOWN`` before the first. No call to go2rtc."""
        return self._status

    def last_image_age_s(self) -> float | None:
        """Return the seconds since the last image of a failed camera; ``None`` if not failed or no image ever came.

        Safe from any thread: each attribute is read once. A read in the middle of a round may at worst see the image
        that just came with the state that has not changed yet, an age near 0.
        """
        last_image_at = self._last_image_at
        if self._status != CameraStatus.FAILED or last_image_at is None:
            return None
        return self._monotonic() - last_image_at

    def video_stuck(self) -> bool:
        """Return whether go2rtc has a video source that runs while the camera is failed, as of the last round.

        That is a camera that stopped sending while go2rtc keeps the dead source in its reconnect loop: it still
        answers an offer with a video track, which never carries an image. False before the first round, while the
        camera is not failed, when the source does not run (go2rtc then answers without video by itself) and when
        go2rtc could not be asked. No call to go2rtc.
        """
        return self._status == CameraStatus.FAILED and self._video_running

    def forget(self) -> None:
        """Forget everything and fall back to ``UNKNOWN``: the grace starts again at the next round.

        For a web service that does not run the loop (any more): what it saw is no longer true.
        """
        self._reset_memory()
        self._set_status(CameraStatus.UNKNOWN, "", self._monotonic())

    async def aclose(self) -> None:
        """Close the connections to go2rtc."""
        await self._api.aclose()

    async def tick(self) -> None:
        """Run one round: read the setting, ask go2rtc, decide the state, restart go2rtc or correct the preload.

        An error of go2rtc or of the relaunch does not come out. A failure to read the setting does: the caller logs it
        and goes on.
        """
        on_demand = await self._read_on_demand()
        now = self._monotonic()
        switched = self._follow_setting(now, on_demand)
        reading = await self._ask_go2rtc()
        self._video_running = reading is not None and reading.info.video_running
        self._look_at_images(now, reading)
        self._look_at_viewer(now, on_demand, reading)
        self._look_at_preload(now, reading)
        status, reason = self._judge(now, on_demand, reading)
        self._remember_reading(now, status, reading)
        self._set_status(status, reason, now)
        # A go2rtc that is being restarted is not asked for its preload.
        if not await self._relaunch_if_due(now, reading) and reading is not None:
            await self._correct_preload(now, on_demand, reading.preloaded, switched=switched)

    # The rules of the round: what was seen, then what it means.

    def _follow_setting(self, now: float, on_demand: bool) -> bool:
        """Start the grace at the first round, and again when the setting goes from on demand to permanent.

        Return whether it is such a switch.
        """
        switched = self._on_demand is True and not on_demand
        if self._grace_from is None or switched:
            self._grace_from = now
        self._on_demand = on_demand
        return switched

    async def _ask_go2rtc(self) -> _Reading | None:
        """Ask go2rtc how the stream does; ``None`` when it cannot be asked or has no stream (nothing is learned)."""
        try:
            info = await self._api.stream()
            if not info.exists:
                self._warn("absent", "go2rtc has no stream %s", STREAM_NAME)
                return None
            return _Reading(info, await self._api.preloaded())
        except (Go2rtcUnavailable, Go2rtcRefused) as error:
            self._warn("ask", "go2rtc could not be asked: %s", error)
            return None

    def _look_at_images(self, now: float, reading: _Reading | None) -> None:
        """Note an image if the bytes of the running video source differ from a count read before (a lower one too).

        The first count read proves nothing: after a restart of the web it may be the one of a frozen image.
        """
        if reading is None:
            return  # the last count is kept: a frozen one must not look new after a round without answer
        info = reading.info
        differs = self._last_bytes is not None and info.video_bytes != self._last_bytes
        if info.video_running and info.video_bytes > 0 and differs:
            self._last_image_at = now
            self._failed_opening = False
        self._last_bytes = info.video_bytes

    def _look_at_viewer(self, now: float, on_demand: bool, reading: _Reading | None) -> None:
        """Note an opening without image: a viewer there for ``CAMERA_STALE_S`` while no image is recent.

        A viewer who leaves first is forgotten, and so is the wait when go2rtc cannot be asked: neither proves anything.
        """
        if reading is None or not on_demand or reading.info.viewers == 0:
            self._viewer_since = None
        elif self._viewer_since is None:
            self._viewer_since = now
        elif now - self._viewer_since >= CAMERA_STALE_S and not self._recent_image(now):
            self._failed_opening = True

    def _look_at_preload(self, now: float, reading: _Reading | None) -> None:
        """Note since when the preload is missing, or there; a round without reading breaks both."""
        if reading is None:
            self._preload_absent_since = self._preload_present_since = None
        elif reading.preloaded:
            self._preload_absent_since = None
            if self._preload_present_since is None:
                self._preload_present_since = now
        else:
            self._preload_present_since = None
            if self._preload_absent_since is None:
                self._preload_absent_since = now

    def _recent_image(self, now: float) -> bool:
        """Whether an image arrived at most ``CAMERA_STALE_S`` seconds ago."""
        return self._last_image_at is not None and now - self._last_image_at <= CAMERA_STALE_S

    def _in_grace(self, now: float) -> bool:
        """Whether the grace is not over."""
        return self._grace_from is not None and now - self._grace_from <= CAMERA_GRACE_S

    def _judge(self, now: float, on_demand: bool, reading: _Reading | None) -> tuple[CameraStatus, str]:
        """Return the state and, when it is a failure, why.

        go2rtc that gave no reading keeps the state of the last one for ``CAMERA_STALE_S`` seconds (``ok`` or
        ``standby``: that is a restart, not a failure); after that it is judged on images alone.
        """
        if reading is None:
            kept = self._kept_status(now, on_demand)
            if kept is not None:
                return kept, ""
            return self._judge_by_images(now, FAILED_UNASKED)
        if not on_demand:
            return self._judge_by_images(now, FAILED_NO_IMAGE)
        if reading.info.viewers > 0:
            return self._judge_on_demand_with_viewer(now)
        return self._judge_on_demand_alone(now, reading.info)

    def _remember_reading(self, now: float, status: CameraStatus, reading: _Reading | None) -> None:
        """Keep the state of a round that read go2rtc when it is ``ok`` or ``standby``; forget it for any other."""
        if reading is None:
            return  # no reading: the one kept stays, and ages
        kept = status in (CameraStatus.OK, CameraStatus.STANDBY)
        self._read_status = status if kept else None
        self._read_at = now if kept else None

    def _kept_status(self, now: float, on_demand: bool) -> CameraStatus | None:
        """Return the state read at most ``CAMERA_STALE_S`` seconds ago, or ``None`` if there is none to keep.

        ``standby`` belongs to the camera on demand: it is not kept once the setting is permanent.
        """
        if self._read_status is None or self._read_at is None or now - self._read_at > CAMERA_STALE_S:
            return None
        if self._read_status == CameraStatus.STANDBY and not on_demand:
            return None
        return self._read_status

    def _judge_by_images(self, now: float, failure: str) -> tuple[CameraStatus, str]:
        """A camera that should run: ok with a recent image, else unknown during the grace and failed after it."""
        if self._recent_image(now):
            return CameraStatus.OK, ""
        if self._in_grace(now):
            return CameraStatus.UNKNOWN, ""
        return CameraStatus.FAILED, failure

    def _judge_on_demand_with_viewer(self, now: float) -> tuple[CameraStatus, str]:
        """A parent watches: ok with a recent image, else failed if an opening gave none, else standby."""
        if self._recent_image(now):
            return CameraStatus.OK, ""
        if self._failed_opening:
            return CameraStatus.FAILED, FAILED_OPENING
        return CameraStatus.STANDBY, ""

    def _judge_on_demand_alone(self, now: float, info: StreamInfo) -> tuple[CameraStatus, str]:
        """Nobody watches: failed if an opening gave no image, ok while the source still sends, else standby."""
        if self._failed_opening:
            return CameraStatus.FAILED, FAILED_OPENING
        if info.video_running and self._recent_image(now):
            return CameraStatus.OK, ""
        return CameraStatus.STANDBY, ""

    # The relaunch.

    async def _relaunch_if_due(self, now: float, reading: _Reading | None) -> bool:
        """Restart go2rtc if the plan says so, and return whether it did; an error of the relaunch is logged."""
        if self._relaunch is None:
            return False
        viewers = None if reading is None else reading.info.viewers
        if not self._plan.due(now, failed=self._status == CameraStatus.FAILED, viewers=viewers):
            return False
        # A kick too: an old failure must not put the preload again while the camera comes back.
        self._last_kick_at = now
        try:
            await self._relaunch(reading is not None)
        except Exception as error:
            self._warn("relaunch", "The camera could not be relaunched: %s", error)
        return True

    # The preload.

    async def _correct_preload(self, now: float, on_demand: bool, preloaded: bool, *, switched: bool) -> None:
        """Make the preload of go2rtc match the setting, and put it again if a permanent camera stays failed.

        Turning off is asked only of a preload that is on (go2rtc refuses otherwise). A missing one is put after
        ``PRELOAD_GRACE_S``, at once when the parents just chose the permanent camera (``switched``). An error of go2rtc
        is logged.
        """
        try:
            if on_demand and preloaded:
                await self._api.set_preload(False)
                logger.info("Camera preload off")
            elif not on_demand and not preloaded:
                if not (switched or self._lasted(self._preload_absent_since, now)):
                    return
                self._last_kick_at = self._preload_absent_since = now
                await self._api.set_preload(True)
                logger.info("Camera preload on")
            elif not on_demand and self._restart_due(now):
                self._last_kick_at = self._preload_absent_since = now
                await self._api.set_preload(False)
                await self._api.set_preload(True)
                logger.info("Camera preload restarted")
        except (Go2rtcUnavailable, Go2rtcRefused) as error:
            self._warn("preload", "The preload of the camera could not be corrected: %s", error)

    def _lasted(self, since: float | None, now: float) -> bool:
        """Whether what started at ``since`` has lasted ``PRELOAD_GRACE_S``."""
        return since is not None and now - since >= PRELOAD_GRACE_S

    def _restart_due(self, now: float) -> bool:
        """Whether the camera is failed for ``PRELOAD_RETRY_S`` and the preload was not put again for as long.

        A preload just back is left alone: go2rtc was restarted, and the camera is coming.

        go2rtc never retries a video source that failed when the preload was put: only a new preload starts it again.
        """
        if self._status != CameraStatus.FAILED or self._status_since is None:
            return False
        if now - self._status_since < PRELOAD_RETRY_S or not self._lasted(self._preload_present_since, now):
            return False
        return self._last_kick_at is None or now - self._last_kick_at >= PRELOAD_RETRY_S

    # The state and the log.

    def _set_status(self, status: CameraStatus, reason: str, now: float) -> None:
        """Keep the state, and log it when it changes (a failure with its reason)."""
        if status == self._status:
            return
        self._status = status
        self._status_since = now
        if status == CameraStatus.FAILED:
            logger.info("Camera failed: %s", reason)
        else:
            logger.info("Camera %s", status.value)

    def _warn(self, key: str, message: str, *args: object) -> None:
        """Log a warning, but once a minute at most for the same ``key``: a round that fails does so every second."""
        if self._limiter.allow(key):
            logger.warning(message, *args)
