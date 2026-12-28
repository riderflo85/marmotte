import asyncio
import logging
import threading

import pytest
from asgiref.sync import sync_to_async

from marmotte.climate.utils.sensor import RoomReading
from marmotte.climate.utils.watcher import CLIMATE_POLL_S
from marmotte.climate.utils.watcher import MEASURE_MAX_AGE_S
from marmotte.climate.utils.watcher import ClimateWatcher
from marmotte.status.tests.fakes import FakeBootClock

ROOM = RoomReading(19.4, 48.0)


class FakeSensor:
    """A sensor that reads what the test sets."""

    def __init__(self) -> None:
        self.room_value: RoomReading | None = ROOM
        self.board_value: float | None = 52.0

    def room(self) -> RoomReading | None:
        return self.room_value

    def board_c(self) -> float | None:
        return self.board_value


class TestClimateWatcher:
    def test_every_minute(self) -> None:
        """A measure a little more often than once a minute, forgotten after two minutes."""
        # GIVEN
        watcher = ClimateWatcher(FakeSensor(), FakeBootClock())
        # WHEN / THEN
        assert (watcher.name, watcher.every_s, MEASURE_MAX_AGE_S) == ("climate watcher", 55.0, 120.0)

    def test_nothing_before_the_first_round(self) -> None:
        """Without a round there is no measure."""
        # GIVEN
        watcher = ClimateWatcher(FakeSensor(), FakeBootClock())
        # WHEN / THEN
        assert (watcher.room(), watcher.board_c()) == (None, None)

    def test_gives_the_measure_and_its_age(self) -> None:
        """The room comes with the seconds since it was measured."""
        # GIVEN
        clock = FakeBootClock(uptime_s=1000.0)
        watcher = ClimateWatcher(FakeSensor(), clock)
        # WHEN
        asyncio.run(watcher.tick())
        clock.uptime_s = 1042.0
        # THEN
        assert watcher.room() == (ROOM, 42.0)
        assert watcher.board_c() == 52.0

    def test_a_missed_measure_keeps_the_previous_one(self) -> None:
        """A failed reading leaves the last good value until it is 120 s old, each value with its own time."""
        # GIVEN: the room read at 0 s, the board again at 60 s.
        clock = FakeBootClock()
        sensor = FakeSensor()
        watcher = ClimateWatcher(sensor, clock)
        asyncio.run(watcher.tick())
        sensor.room_value = None
        clock.uptime_s = 60.0
        asyncio.run(watcher.tick())
        sensor.board_value = None
        # WHEN
        clock.uptime_s = 120.0
        asyncio.run(watcher.tick())
        kept = (watcher.room(), watcher.board_c())
        clock.uptime_s = 120.1
        old = (watcher.room(), watcher.board_c())
        clock.uptime_s = 180.1
        # THEN
        assert kept == ((ROOM, 120.0), 52.0)
        assert old == (None, 52.0)
        assert watcher.board_c() is None

    def test_one_missed_measure_never_shows(self) -> None:
        """Two rounds and their readings fit under the maximum age: only two misses in a row lose the value."""
        # GIVEN: readings of 1 s, and the values as seen at the end of each, just before the round stores it.
        clock = FakeBootClock()
        seen: list[tuple[bool, bool]] = []

        class SlowSensor(FakeSensor):
            def room(self) -> RoomReading | None:
                clock.uptime_s += 1.0
                seen.append((watcher.room() is not None, watcher.board_c() is not None))
                return self.room_value

        sensor = SlowSensor()
        watcher = ClimateWatcher(sensor, clock)

        def run_round(*, missed: bool) -> None:
            sensor.room_value, sensor.board_value = (None, None) if missed else (ROOM, 52.0)
            asyncio.run(watcher.tick())
            clock.uptime_s += CLIMATE_POLL_S

        # WHEN
        for missed in (False, True, False, True, True, False):
            run_round(missed=missed)
        # THEN: nothing before the first round; lost only at the round that follows two misses.
        assert seen == [(False, False), (True, True), (True, True), (True, True), (True, True), (False, False)]

    def test_a_new_boot_forgets_both(self) -> None:
        """The seconds of another boot say nothing of the age of a measure."""
        # GIVEN
        clock = FakeBootClock(uptime_s=50.0)
        watcher = ClimateWatcher(FakeSensor(), clock)
        asyncio.run(watcher.tick())
        # WHEN
        clock.boot_id = "other"
        # THEN
        assert (watcher.room(), watcher.board_c()) == (None, None)

    def test_forget(self) -> None:
        """A web service that does not run the loop forgets the measures."""
        # GIVEN
        watcher = ClimateWatcher(FakeSensor(), FakeBootClock())
        asyncio.run(watcher.tick())
        # WHEN
        watcher.forget()
        # THEN
        assert (watcher.room(), watcher.board_c()) == (None, None)

    def test_a_lost_sensor_is_logged_once_and_once_back(self, caplog: pytest.LogCaptureFixture) -> None:
        """The log says a sensor is lost, then back, not one line a minute."""
        # GIVEN
        caplog.set_level(logging.INFO, logger="marmotte.climate")
        sensor = FakeSensor()
        watcher = ClimateWatcher(sensor, FakeBootClock())
        asyncio.run(watcher.tick())
        sensor.room_value, sensor.board_value = None, None
        # WHEN
        asyncio.run(watcher.tick())
        asyncio.run(watcher.tick())
        sensor.room_value, sensor.board_value = ROOM, 52.0
        asyncio.run(watcher.tick())
        asyncio.run(watcher.tick())
        # THEN
        assert [(record.levelno, record.message) for record in caplog.records] == [
            (logging.WARNING, "The room sensor gives no reading"),
            (logging.WARNING, "The sensor of the chip gives no reading"),
            (logging.INFO, "The room sensor is back"),
            (logging.INFO, "The sensor of the chip is back"),
        ]

    def test_a_reading_does_not_hold_the_thread_of_the_database(self) -> None:
        """The driver waits for the measure: the reading must not hold the thread the database work shares."""
        # GIVEN: a reading that ends only once a thread-sensitive call has run.
        released = threading.Event()

        class WaitingSensor(FakeSensor):
            def room(self) -> RoomReading | None:
                return ROOM if released.wait(2.0) else None

        watcher = ClimateWatcher(WaitingSensor(), FakeBootClock())

        async def scenario() -> None:
            await asyncio.gather(watcher.tick(), sync_to_async(released.set)())

        # WHEN
        asyncio.run(scenario())
        # THEN
        assert watcher.room() == (ROOM, 0.0)
