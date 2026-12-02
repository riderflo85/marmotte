"""Writing of the live status of the micro, called at every hop of the detection loop."""

import logging
import os
from collections import deque
from pathlib import Path

from marmotte.common.boot import BootClock
from marmotte.common.live_status import LiveStatus
from marmotte.common.live_status import write_live_status
from marmotte.common.log_limit import LogLimiter
from marmotte.detection.pipeline import PipelineStats

logger = logging.getLogger(__name__)

RECENT_S = 6.0
"""Seconds of hops kept in the status, for the level meter and the test with a noise."""


class LiveStatusWriter:
    """Write the live status file at each hop, without ever stopping the loop that calls it.

    The detection must not wait for anything but the micro: an update that fails, whatever the error (full or missing
    folder, broken clock), is logged at most once a minute, and the next hop tries again. No Django here, so no
    database either.
    """

    def __init__(self, path: Path, boot_clock: BootClock, pid: int | None = None) -> None:
        self._path = path
        self._boot_clock = boot_clock
        self._pid = os.getpid() if pid is None else pid
        self._recent: deque[tuple[float, float]] = deque()
        self._boot_id: str | None = None
        self._first_uptime_s = 0.0
        self._log_limiter = LogLimiter()

    def on_hop(self, stats: PipelineStats) -> None:
        """Add the hop to the history, forget what is older than ``RECENT_S`` seconds and write the file.

        The history and the listening time start again when the boot id changes.
        """
        try:
            # One reading per hop: it dates the status and the new slice of the history alike.
            reading = self._boot_clock.read()
            if reading.boot_id != self._boot_id:
                # First hop, or another boot (a simulated reboot: the uptime started again): the history and the
                # listening time begin anew, so that two boots are never mixed in the file.
                self._boot_id = reading.boot_id
                self._recent.clear()
                self._first_uptime_s = reading.uptime_s
            self._recent.append((reading.uptime_s, stats.level_db))
            while reading.uptime_s - self._recent[0][0] >= RECENT_S:
                self._recent.popleft()
            write_live_status(
                self._path,
                LiveStatus(
                    pid=self._pid,
                    boot_id=reading.boot_id,
                    uptime_s=reading.uptime_s,
                    listening_s=reading.uptime_s - self._first_uptime_s,
                    level_db=stats.level_db,
                    floor_db=stats.floor_db,
                    mic_silent=stats.mic_silent,
                    recent=tuple(self._recent),
                ),
            )
        except Exception:
            # Any error, not only the disk's: the alerts must never stop because of this file.
            if self._log_limiter.allow("live status"):
                logger.warning("Cannot update the live status %s", self._path, exc_info=True)
