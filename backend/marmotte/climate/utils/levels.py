"""The colour of a measure, judged on the value that is shown (design of lot 10, « La température et l'humidité »)."""

from marmotte.common.enums import ClimateLevel

BOARD_HOT_C = 80.0
"""Temperature of the chip from which the Pi slows its processor down, and the parents are warned."""


def temperature_level(value_c: float) -> ClimateLevel:
    """Return the colour of a temperature of the room, rounded to a tenth as it is shown."""
    shown = round(value_c, 1)
    if 18.0 <= shown <= 20.0:
        return ClimateLevel.GREEN
    return ClimateLevel.YELLOW if 16.0 <= shown <= 22.0 else ClimateLevel.ORANGE


def humidity_level(value: int) -> ClimateLevel:
    """Return the colour of a humidity of the room, in whole % as it is shown."""
    if 40 <= value <= 60:
        return ClimateLevel.GREEN
    return ClimateLevel.YELLOW if 30 <= value <= 70 else ClimateLevel.ORANGE
