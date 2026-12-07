from ninja import Field
from ninja import Schema
from pydantic import field_validator

from marmotte.common.enums import DayNight
from marmotte.common.enums import Sensitivity
from marmotte.preferences.models import ANTI_BURST_PAUSE_MAX_S
from marmotte.preferences.models import ANTI_BURST_PAUSE_MIN_S
from marmotte.preferences.models import COUNTDOWN_MAX_S
from marmotte.preferences.models import COUNTDOWN_MIN_S
from marmotte.preferences.models import TEMPERATURE_OFFSET_MAX_C
from marmotte.preferences.models import TEMPERATURE_OFFSET_MIN_C


class PreferencesOut(Schema):
    sensitivity: Sensitivity
    """Sensitivity of the cry detection."""
    anti_burst_pause_s: int
    """Pause after an alert before the next one can be sent, in seconds."""
    camera_on_demand: bool
    """The camera sleeps until a parent opens the live."""
    day_night: DayNight
    """Position of the IR-cut filter chosen by the parents: ``night`` is black and white in the app."""
    temperature_offset_c: float
    """Correction added to the temperature read by the sensor, in degrees Celsius."""
    countdown_s: int
    """Length of the countdown when a Sieste is launched, in seconds."""


class PreferencesPatchIn(Schema):
    """The settings to change: a field that is left out keeps its value, a field given as ``null`` is refused."""

    sensitivity: Sensitivity | None = None
    """New sensitivity of the cry detection."""
    anti_burst_pause_s: int | None = Field(None, ge=ANTI_BURST_PAUSE_MIN_S, le=ANTI_BURST_PAUSE_MAX_S)
    """New pause after an alert before the next one can be sent, in seconds."""
    camera_on_demand: bool | None = None
    """New choice for the camera to sleep until a parent opens the live."""
    day_night: DayNight | None = None
    """New position of the IR-cut filter: the web service applies it at its next round."""
    temperature_offset_c: float | None = Field(None, ge=TEMPERATURE_OFFSET_MIN_C, le=TEMPERATURE_OFFSET_MAX_C)
    """New correction added to the temperature read by the sensor, in degrees Celsius."""
    countdown_s: int | None = Field(None, ge=COUNTDOWN_MIN_S, le=COUNTDOWN_MAX_S)
    """New length of the countdown when a Sieste is launched, in seconds."""

    @field_validator("*")
    @classmethod
    def refuse_null(cls, value: object) -> object:
        """Refuse an explicit ``null``: a field is optional (left out), not nullable, and no column accepts it."""
        if value is None:
            raise ValueError("null is not a valid value, leave the field out to keep it.")
        return value
