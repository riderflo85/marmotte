"""Test doubles of the climate: a sensor that reads what a test sets."""

from marmotte.climate.utils.sensor import RoomReading

ROOM = RoomReading(19.4, 48.0)
"""What the sensor reads until a test says otherwise."""


class FakeSensor:
    """A sensor that reads what the test sets."""

    def __init__(self) -> None:
        self.room_value: RoomReading | None = ROOM
        self.board_value: float | None = 52.0

    def room(self) -> RoomReading | None:
        return self.room_value

    def board_c(self) -> float | None:
        return self.board_value
