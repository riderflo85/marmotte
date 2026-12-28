import pytest

from marmotte.climate.utils.levels import BOARD_HOT_C
from marmotte.climate.utils.levels import humidity_level
from marmotte.climate.utils.levels import temperature_level
from marmotte.common.enums import ClimateLevel


class TestTemperatureLevel:
    @pytest.mark.parametrize(
        ("value_c", "level"),
        [
            (15.9, ClimateLevel.ORANGE),
            (16.0, ClimateLevel.YELLOW),
            (17.9, ClimateLevel.YELLOW),
            (18.0, ClimateLevel.GREEN),
            (20.0, ClimateLevel.GREEN),
            (20.1, ClimateLevel.YELLOW),
            (22.0, ClimateLevel.YELLOW),
            (22.1, ClimateLevel.ORANGE),
            # Judged as shown, to the tenth.
            (15.96, ClimateLevel.YELLOW),
            (17.96, ClimateLevel.GREEN),
            (20.04, ClimateLevel.GREEN),
            (22.04, ClimateLevel.YELLOW),
        ],
    )
    def test_level(self, value_c: float, level: ClimateLevel) -> None:
        """Green from 18 to 20 °C, yellow from 16 to 22 °C, orange outside, on the value rounded to a tenth."""
        # WHEN / THEN
        assert temperature_level(value_c) is level


class TestHumidityLevel:
    @pytest.mark.parametrize(
        ("value", "level"),
        [
            (29, ClimateLevel.ORANGE),
            (30, ClimateLevel.YELLOW),
            (39, ClimateLevel.YELLOW),
            (40, ClimateLevel.GREEN),
            (60, ClimateLevel.GREEN),
            (61, ClimateLevel.YELLOW),
            (70, ClimateLevel.YELLOW),
            (71, ClimateLevel.ORANGE),
        ],
    )
    def test_level(self, value: int, level: ClimateLevel) -> None:
        """Green from 40 to 60 %, yellow from 30 to 70 %, orange outside."""
        # WHEN / THEN
        assert humidity_level(value) is level


class TestBoardHot:
    def test_board_is_hot_at_80(self) -> None:
        """The Pi slows its processor down from 80 °C."""
        # WHEN / THEN
        assert BOARD_HOT_C == 80.0
