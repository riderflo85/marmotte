"""The task of the web service that measures the room and the chip of the Pi about once a minute. Nothing is kept on
disk.
"""

import logging

from asgiref.sync import sync_to_async

from marmotte.climate.utils.sensor import ClimateSensor
from marmotte.climate.utils.sensor import RoomReading
from marmotte.common.boot import BootClock
from marmotte.common.boot import BootReading

logger = logging.getLogger(__name__)

CLIMATE_POLL_S = 55.0
"""Seconds between two rounds, counted from the end of a reading. Two rounds and their readings must fit under
``MEASURE_MAX_AGE_S``, so that one missed measure does not make the value vanish until the next one."""

SIMULATED_POLL_S = 1.0
"""Seconds between two readings of the simulated sensor: a change made with ``simulate`` shows at once."""

MEASURE_MAX_AGE_S = 120.0
"""Seconds after which the last good measure says nothing any more."""


class ClimateWatcher:
    """Measures round after round, and gives the last good measure of the room and of the chip, each with its time.

    ``room`` and ``board_c`` may be read from any thread: ``tick`` and ``forget`` replace a whole tuple in one
    attribute, never change it, and a reader takes the attribute once.
    """

    name = "climate watcher"
    """What the task that runs it calls it in its log."""

    def __init__(self, sensor: ClimateSensor, boot_clock: BootClock, *, every_s: float = CLIMATE_POLL_S) -> None:
        self.every_s = every_s
        """Seconds between two rounds."""
        self.sensor = sensor
        """What is measured: the sensor of the Pi, or the simulated one."""
        self._boot_clock = boot_clock
        self._room: tuple[RoomReading, BootReading] | None = None
        self._board: tuple[float, BootReading] | None = None
        self._lost: set[str] = set()
        """The sensors whose last reading gave nothing, so that the log says it once."""

    def room(self) -> tuple[RoomReading, float] | None:
        """Return the last good measure of the room and its age in seconds; ``None`` if none is recent enough."""
        measure = self._room
        if measure is None:
            return None
        age_s = self._age_s(measure[1])
        return None if age_s is None else (measure[0], age_s)

    def board_c(self) -> float | None:
        """Return the last good temperature of the chip in °C; ``None`` if none is recent enough."""
        measure = self._board
        return None if measure is None or self._age_s(measure[1]) is None else measure[0]

    def forget(self) -> None:
        """Forget both measures: for a web service that does not run the loop (any more)."""
        self._room = None
        self._board = None

    async def aclose(self) -> None:
        """Nothing to close: each reading closes its files."""

    async def tick(self) -> None:
        """Run one round: measure both; a reading that gives nothing leaves the previous measure to grow old."""
        # The driver waits for the sensor to measure: in a thread of its own, not the one the database work shares.
        room, board_c, now = await sync_to_async(self._read, thread_sensitive=False)()
        if room is not None:
            self._room = (room, now)
        if board_c is not None:
            self._board = (board_c, now)
        self._log_change("room sensor", room is None)
        self._log_change("sensor of the chip", board_c is None)

    def _read(self) -> tuple[RoomReading | None, float | None, BootReading]:
        """Read both sensors, then the time of the boot."""
        return self.sensor.room(), self.sensor.board_c(), self._boot_clock.read()

    def _age_s(self, measured: BootReading) -> float | None:
        """Seconds since ``measured``; ``None`` past ``MEASURE_MAX_AGE_S``, or for a measure of another boot."""
        now = self._boot_clock.read()
        age_s = now.uptime_s - measured.uptime_s
        return age_s if now.boot_id == measured.boot_id and age_s <= MEASURE_MAX_AGE_S else None

    def _log_change(self, what: str, lost: bool) -> None:
        """Log ``what`` when it is lost and when it is back, not at every round."""
        if lost and what not in self._lost:
            self._lost.add(what)
            logger.warning("The %s gives no reading", what)
        elif not lost and what in self._lost:
            self._lost.remove(what)
            logger.info("The %s is back", what)
