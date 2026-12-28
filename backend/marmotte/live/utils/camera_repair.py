"""The relaunch of go2rtc when a watched camera stays without an image: when it is due, and how it is done.

Putting the preload again does not bring back an image while a parent watches: only a restart of go2rtc does. But go2rtc
sends the sound too, so a camera that is unplugged must not be relaunched all the time: the waits grow.
"""

import logging
from collections.abc import Awaitable
from collections.abc import Callable

from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable

logger = logging.getLogger(__name__)

RELAUNCH_AFTER_S = 10.0
"""Seconds a failure with a viewer (or with a silent go2rtc) lasts without a break before a relaunch."""

RELAUNCH_WAITS_S = (120.0, 600.0, 1800.0)
"""Least seconds since the previous relaunch, from the second relaunch on; the last one repeats."""

IMAGE_STEADY_S = 600.0
"""Seconds without failure after which the waits start again: a frozen image came back every 1 to 3 minutes."""

NO_VIEWER_S = 120.0
"""Seconds seen without any viewer, without a break, after which the waits start again; a relaunch itself drops the
viewers for a moment."""


class RelaunchPlan:
    """Says when the next relaunch is due, from what it is told at each round. No clock, no log, no go2rtc."""

    def __init__(self) -> None:
        self._done = 0
        """Relaunches since the waits last started again."""
        self._last_at = 0.0
        """When the last relaunch was due; means nothing while ``_done`` is 0."""
        self._failed_since: float | None = None
        """Since when the camera is failed with a viewer (or a silent go2rtc) without a break."""
        self._well_since: float | None = None
        """Since when the camera is not failed without a break."""
        self._alone_since: float | None = None
        """Since when go2rtc says, round after round, that nobody watches."""

    def due(self, now: float, *, failed: bool, viewers: int | None) -> bool:
        """Return whether to relaunch now; ``viewers`` is ``None`` when go2rtc does not answer.

        A ``True`` counts as a relaunch done. A silent go2rtc counts towards a relaunch, but not as time without viewer.
        """
        if failed:
            self._well_since = None
        elif self._well_since is None:
            self._well_since = now
        # A round without answer breaks it: a go2rtc back for a second says "nobody", and the waits must not start
        # again for that.
        if viewers != 0:
            self._alone_since = None
        elif self._alone_since is None:
            self._alone_since = now
        steady = self._well_since is not None and now - self._well_since >= IMAGE_STEADY_S
        deserted = self._alone_since is not None and now - self._alone_since >= NO_VIEWER_S
        if steady or deserted:
            self._done = 0
        if not failed or viewers == 0:
            self._failed_since = None
            return False
        if self._failed_since is None:
            self._failed_since = now
        if now - self._failed_since < RELAUNCH_AFTER_S:
            return False
        if self._done and now - self._last_at < RELAUNCH_WAITS_S[min(self._done, len(RELAUNCH_WAITS_S)) - 1]:
            return False
        self._done += 1
        self._last_at = now
        return True


def make_relaunch(
    api: Go2rtcApi, restart_service: Callable[[], Awaitable[None]], *, simulation: bool
) -> Callable[[bool], Awaitable[None]]:
    """Return the relaunch of go2rtc, told whether go2rtc answers.

    One that answers is asked to exit (systemd starts it again); ``restart_service`` is for one that is silent, refuses
    or does not exit in time. An error of ``restart_service`` comes out. In simulation nothing would start go2rtc again:
    the relaunch is only logged.
    """

    async def relaunch(answers: bool) -> None:
        if simulation:
            logger.info("The camera stayed without an image: go2rtc would be restarted, not in simulation")
            return
        why = "it does not answer"
        if answers:
            try:
                await api.restart()
            except (Go2rtcRefused, Go2rtcUnavailable) as error:
                why = str(error)
            else:
                logger.warning("The camera stayed without an image: go2rtc restarted through its API")
                return
        # Said before the call: the reason is kept even if systemctl fails too.
        logger.warning("The camera stayed without an image: restarting go2rtc with systemctl (%s)", why)
        await restart_service()

    return relaunch
