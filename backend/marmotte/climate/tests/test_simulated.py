from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.climate.utils.sensor import RoomReading
from marmotte.climate.utils.simulated import SimulatedSensor
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation


class TestSimulatedSensor:
    def test_follows_the_simulation_file(self, tmp_path: Path) -> None:
        """The values are those of the file, read again at each reading."""
        # GIVEN
        sensor = SimulatedSensor(tmp_path)
        first = (sensor.room(), sensor.board_c())
        # WHEN
        write_simulation(
            tmp_path,
            replace(read_simulation(tmp_path), room_temperature_c=23.5, room_humidity=71.0, board_temperature_c=81.0),
        )
        # THEN
        assert first == (RoomReading(19.4, 48.0), 52.0)
        assert (sensor.room(), sensor.board_c()) == (RoomReading(23.5, 71.0), 81.0)

    @pytest.mark.parametrize(("temperature", "humidity"), [(None, None), (None, 48.0), (19.0, None), (-45.0, 0.0)])
    def test_no_reading(self, tmp_path: Path, temperature: float | None, humidity: float | None) -> None:
        """A sensor simulated away, or with impossible values as a cut line gives, reads nothing."""
        # GIVEN
        state = read_simulation(tmp_path)
        write_simulation(tmp_path, replace(state, room_temperature_c=temperature, room_humidity=humidity))
        # WHEN / THEN
        assert SimulatedSensor(tmp_path).room() is None

    def test_no_error_comes_out(self, tmp_path: Path) -> None:
        """A run folder that cannot be written gives no reading, not an error."""
        # GIVEN: a file where the run folder should be.
        (tmp_path / "run").write_text("", encoding="utf-8")
        sensor = SimulatedSensor(tmp_path / "run")
        # WHEN / THEN
        assert (sensor.room(), sensor.board_c()) == (None, None)
