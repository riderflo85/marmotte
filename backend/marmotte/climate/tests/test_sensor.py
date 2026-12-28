from pathlib import Path

import pytest

from marmotte.climate.utils.sensor import HwmonSensor
from marmotte.climate.utils.sensor import RoomReading


def _add_sensor(hwmon: Path, folder: str, name: str, temperature: str = "19412", humidity: str = "48230") -> Path:
    """Write a fake hwmon folder ``folder`` of the driver ``name``."""
    path = hwmon / folder
    path.mkdir(parents=True)
    (path / "name").write_text(f"{name}\n", encoding="utf-8")
    (path / "temp1_input").write_text(f"{temperature}\n", encoding="utf-8")
    (path / "humidity1_input").write_text(f"{humidity}\n", encoding="utf-8")
    return path


def _sensor(tmp_path: Path) -> HwmonSensor:
    """The sensor on the fake folders of the test."""
    return HwmonSensor(tmp_path / "hwmon", tmp_path / "board")


class TestHwmonSensor:
    def test_reads_thousandths(self, tmp_path: Path) -> None:
        """The files of the driver and of the chip hold thousandths."""
        # GIVEN
        _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x")
        (tmp_path / "board").write_text("52582\n", encoding="utf-8")
        # WHEN
        sensor = _sensor(tmp_path)
        # THEN
        assert sensor.room() == RoomReading(19.412, 48.23)
        assert sensor.board_c() == 52.582

    def test_sensor_is_found_by_name_at_each_reading(self, tmp_path: Path) -> None:
        """The number of the folder changes from a boot, or a replug, to the next: the name finds it."""
        # GIVEN
        _add_sensor(tmp_path / "hwmon", "hwmon0", "cpu_thermal", "45000")
        first = _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x")
        sensor = _sensor(tmp_path)
        before = sensor.room()
        # WHEN
        first.rename(tmp_path / "hwmon" / "hwmon3")
        _add_sensor(tmp_path / "hwmon", "hwmon2", "rpi_volt", "1000")
        # THEN
        assert before == RoomReading(19.412, 48.23)
        assert sensor.room() == before

    def test_a_folder_without_a_name_is_passed_over(self, tmp_path: Path) -> None:
        """A folder that cannot be read does not hide the sensor."""
        # GIVEN
        (tmp_path / "hwmon" / "hwmon0").mkdir(parents=True)
        _add_sensor(tmp_path / "hwmon", "hwmon1", "sht3x")
        # WHEN / THEN
        assert _sensor(tmp_path).room() == RoomReading(19.412, 48.23)

    def test_no_sensor(self, tmp_path: Path) -> None:
        """Without the folder of the driver, or without any hwmon folder or board file, there is no reading."""
        # GIVEN
        sensor = _sensor(tmp_path)
        nothing = (sensor.room(), sensor.board_c())
        # WHEN
        _add_sensor(tmp_path / "hwmon", "hwmon0", "cpu_thermal")
        # THEN
        assert nothing == (None, None)
        assert sensor.room() is None

    def test_read_error(self, tmp_path: Path) -> None:
        """A value that cannot be read (``OSError``) gives no reading, and no error comes out."""
        # GIVEN: folders where the files of the values should be.
        path = _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x")
        (path / "temp1_input").unlink()
        (path / "temp1_input").mkdir()
        (tmp_path / "board").mkdir()
        # WHEN
        sensor = _sensor(tmp_path)
        # THEN
        assert sensor.room() is None
        assert sensor.board_c() is None

    @pytest.mark.parametrize(("temperature", "humidity"), [("-45000", "0"), ("-45000", "48230"), ("19412", "0")])
    def test_silent_sensor(self, tmp_path: Path, temperature: str, humidity: str) -> None:
        """A cut data line reads -45 °C and 0 % without an error: one impossible value refuses the whole reading."""
        # GIVEN
        _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x", temperature, humidity)
        # WHEN / THEN
        assert _sensor(tmp_path).room() is None

    @pytest.mark.parametrize(
        ("temperature", "humidity"),
        [
            ("-40100", "48000"),
            ("125100", "48000"),
            ("19000", "-1000"),
            ("19000", "101000"),
            ("warm", "48000"),
            ("19000", "48.5"),
            ("19000", ""),
            ("9" * 400, "48000"),
        ],
    )
    def test_impossible_values(self, tmp_path: Path, temperature: str, humidity: str) -> None:
        """A value outside what the sensor can measure, or that is not a whole number, refuses the reading."""
        # GIVEN
        _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x", temperature, humidity)
        # WHEN / THEN
        assert _sensor(tmp_path).room() is None

    @pytest.mark.parametrize(("temperature", "humidity"), [("-40000", "1"), ("125000", "100000")])
    def test_possible_bounds(self, tmp_path: Path, temperature: str, humidity: str) -> None:
        """The ends of the ranges are possible values."""
        # GIVEN
        _add_sensor(tmp_path / "hwmon", "hwmon2", "sht3x", temperature, humidity)
        # WHEN / THEN
        assert _sensor(tmp_path).room() == RoomReading(int(temperature) / 1000, int(humidity) / 1000)

    def test_board_without_room_sensor(self, tmp_path: Path) -> None:
        """The chip of the Pi is read with no sensor plugged in; a text is no temperature."""
        # GIVEN
        sensor = _sensor(tmp_path)
        (tmp_path / "board").write_text("46835\n", encoding="utf-8")
        read = (sensor.room(), sensor.board_c())
        # WHEN
        (tmp_path / "board").write_text("hot\n", encoding="utf-8")
        # THEN
        assert read == (None, 46.835)
        assert sensor.board_c() is None

    @pytest.mark.hardware
    def test_real_sensor(self) -> None:
        """The sensor plugged in the Pi reads a temperature of a room, and the chip its own."""
        # GIVEN
        sensor = HwmonSensor()
        # WHEN
        reading, board_c = sensor.room(), sensor.board_c()
        # THEN
        assert reading is not None
        assert 0 <= reading.temperature_c <= 50
        assert board_c is not None
        assert 0 < board_c < 100
