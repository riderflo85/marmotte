from typing import Self

from django.core.validators import MaxValueValidator
from django.core.validators import MinValueValidator
from django.db import models

from marmotte.common.enums import DayNight
from marmotte.common.enums import Sensitivity

SINGLETON_PK = 1
"""Primary key of the only ``Preferences`` row."""

COUNTDOWN_MIN_S = 5
"""Shortest countdown before a Sieste starts, in seconds."""

COUNTDOWN_MAX_S = 300
"""Longest countdown before a Sieste starts, in seconds."""

ANTI_BURST_PAUSE_MIN_S = 30
"""Shortest pause between two alerts, in seconds."""

ANTI_BURST_PAUSE_MAX_S = 600
"""Longest pause between two alerts, in seconds."""

TEMPERATURE_OFFSET_MIN_C = -5.0
"""Lowest correction applied to the temperature read by the sensor, in degrees Celsius."""

TEMPERATURE_OFFSET_MAX_C = 5.0
"""Highest correction applied to the temperature read by the sensor, in degrees Celsius."""


class Preferences(models.Model):
    """The single row of the settings the parents change in the app."""

    sensitivity = models.CharField(
        max_length=10,
        choices=[(sensitivity.value, sensitivity.value) for sensitivity in Sensitivity],
        default=Sensitivity.MEDIUM.value,
        help_text="Sensitivity of the cry detection (read by the detection at once).",
    )
    anti_burst_pause_s = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(ANTI_BURST_PAUSE_MIN_S), MaxValueValidator(ANTI_BURST_PAUSE_MAX_S)],
        help_text="Pause after an alert before the next one can be sent, in seconds (read by the detection at once).",
    )
    camera_on_demand = models.BooleanField(
        default=False, help_text="The camera sleeps until a parent opens the live (used from lot 5)."
    )
    day_night = models.CharField(
        max_length=5,
        choices=[(day_night.value, day_night.value) for day_night in DayNight],
        default=DayNight.DAY.value,
        help_text=(
            "Position of the IR-cut filter chosen by the parents: day (filter in, colour) or night "
            "(filter out, black and white in the app)."
        ),
    )
    temperature_offset_c = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(TEMPERATURE_OFFSET_MIN_C), MaxValueValidator(TEMPERATURE_OFFSET_MAX_C)],
        help_text="Correction added to the temperature read by the sensor, in degrees Celsius (used from lot 10).",
    )
    countdown_s = models.PositiveIntegerField(
        default=30,
        validators=[MinValueValidator(COUNTDOWN_MIN_S), MaxValueValidator(COUNTDOWN_MAX_S)],
        help_text="Length of the countdown when a Sieste is launched, in seconds.",
    )
    updated_at = models.DateTimeField(auto_now=True, help_text="When the row was last written.")

    def __str__(self) -> str:
        return f"preferences ({self.sensitivity})"

    @classmethod
    def load(cls) -> Self:
        """Return the single row; the migration creates it, ``get_or_create`` covers a test that emptied the tables."""
        return cls.objects.get_or_create(pk=SINGLETON_PK)[0]
