"""The cut of the live of a removed device: its image and sound go straight from go2rtc, only a restart stops them."""

import threading
from collections.abc import Iterable

from marmotte.live.utils.go2rtc import Go2rtcApi


class LiveSessions:
    """The devices that may have a live open, and the restart of go2rtc that cuts them.

    Run by a task of the web service (a ``Watcher``): ``note`` and ``cut`` are called from any thread, ``tick`` alone
    talks to go2rtc.
    """

    name = "live cutter"
    """What the task that runs it calls it in its log."""
    every_s = 1.0
    """Seconds between two rounds."""

    def __init__(self, api: Go2rtcApi) -> None:
        self._api = api
        self._lock = threading.Lock()
        # The devices answered since the last restart; ``None`` until the first one: any device may have a live.
        self._noted: set[int] | None = None
        # shortcut: in memory, a restart still asked is lost if the web service stops; accepted.
        self._restart_asked = False

    def note(self, phone_id: int) -> None:
        """Remember that ``phone_id`` may have a live open."""
        with self._lock:
            if self._noted is not None:
                self._noted.add(phone_id)

    def cut(self, phone_ids: Iterable[int]) -> None:
        """Ask for a restart of go2rtc if one of ``phone_ids`` may have a live open."""
        with self._lock:
            if self._noted is None or not self._noted.isdisjoint(phone_ids):
                self._restart_asked = True

    async def tick(self) -> None:
        """Restart go2rtc if it was asked; a restart that fails is asked again at the next round."""
        with self._lock:
            if not self._restart_asked:
                return
            self._restart_asked = False
            # Emptied before the wait: a device answered during the restart is noted again.
            self._noted = set()
        try:
            await self._api.restart()
        except BaseException:
            with self._lock:
                self._restart_asked = True
            raise

    def forget(self) -> None:
        """Forget who was noted; a restart already asked stays asked."""
        with self._lock:
            self._noted = None

    async def aclose(self) -> None:
        """Nothing is held open: the client of go2rtc is closed by the camera watcher."""
