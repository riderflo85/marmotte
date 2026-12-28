"""The sensor of the PC: the values of the simulation file, changed with ``manage.py simulate climate|board``."""

from pathlib import Path

from marmotte.climate.utils.sensor import RoomReading
from marmotte.climate.utils.sensor import room_reading
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import read_simulation


class SimulatedSensor:
    """A sensor that reads the simulation file of ``run_dir`` at each reading."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir

    def _state(self) -> SimulationState | None:
        """The simulation; ``None`` if the run folder cannot be written (a missing file is written when read)."""
        try:
            return read_simulation(self._run_dir)
        except OSError:
            return None

    def room(self) -> RoomReading | None:
        state = self._state()
        if state is None or state.room_temperature_c is None or state.room_humidity is None:
            return None
        return room_reading(state.room_temperature_c, state.room_humidity)

    def board_c(self) -> float | None:
        state = self._state()
        return None if state is None else state.board_temperature_c
