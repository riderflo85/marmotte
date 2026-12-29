"""The temperature and the humidity of the room (a SHT31-D, through the kernel driver ``sht3x``) and the temperature of
the chip of the Pi, read from the files of Linux.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

DRIVER_NAME = "sht3x"
"""What the ``name`` file of the folder of the sensor says."""

TEMPERATURE_MIN_C = -40.0
"""Lowest temperature the SHT31-D can measure."""

TEMPERATURE_MAX_C = 125.0
"""Highest temperature the SHT31-D can measure."""

HUMIDITY_ABOVE = 0.0
"""A humidity must be above this: a cut data line can read -45 °C and 0 %, without an error of the driver."""

HUMIDITY_MAX = 100.0
"""Highest relative humidity, in %."""


@dataclass(frozen=True)
class RoomReading:
    """One measure of the room."""

    temperature_c: float
    """Temperature in °C, not corrected."""
    humidity: float
    """Relative humidity in %."""


class ClimateSensor(Protocol):
    """What the babyphone measures: the real files, or the simulated values. No error ever comes out."""

    def room(self) -> RoomReading | None:
        """Return the temperature and the humidity of the room; ``None`` without a reading that can be trusted."""
        ...

    def board_c(self) -> float | None:
        """Return the temperature of the chip of the Pi in °C; ``None`` if it cannot be read."""
        ...


def room_reading(temperature_c: float, humidity: float) -> RoomReading | None:
    """Return the measure, or ``None`` if the sensor cannot have measured one of the two values: both are then wrong."""
    if TEMPERATURE_MIN_C <= temperature_c <= TEMPERATURE_MAX_C and HUMIDITY_ABOVE < humidity <= HUMIDITY_MAX:
        return RoomReading(temperature_c, humidity)
    return None


def _read_thousandths(path: Path) -> float | None:
    """Read a file of Linux that holds a whole number of thousandths; ``None`` if it cannot be read or is not one."""
    try:
        return int(path.read_text(encoding="utf-8")) / 1000
    except OSError, ValueError, OverflowError:
        return None


class HwmonSensor:
    """The sensor of the Pi, and its chip."""

    def __init__(
        self,
        hwmon_dir: Path = Path("/sys/class/hwmon"),
        board_file: Path = Path("/sys/class/thermal/thermal_zone0/temp"),
    ) -> None:
        self._hwmon_dir = hwmon_dir
        self._board_file = board_file

    def room(self) -> RoomReading | None:
        # The number of the folder changes from a boot to the next: it is looked for by its name at each reading.
        for folder in self._hwmon_dir.glob("hwmon*"):
            try:
                name = (folder / "name").read_text(encoding="utf-8").strip()
            except OSError, ValueError:
                continue
            if name == DRIVER_NAME:
                temperature_c = _read_thousandths(folder / "temp1_input")
                humidity = _read_thousandths(folder / "humidity1_input")
                if temperature_c is None or humidity is None:
                    return None
                return room_reading(temperature_c, humidity)
        return None

    def board_c(self) -> float | None:
        return _read_thousandths(self._board_file)
