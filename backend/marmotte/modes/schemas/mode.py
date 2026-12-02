from ninja import Field
from ninja import Schema

from marmotte.preferences.models import COUNTDOWN_MAX_S
from marmotte.preferences.models import COUNTDOWN_MIN_S


class SiesteIn(Schema):
    countdown_s: int | None = Field(None, ge=COUNTDOWN_MIN_S, le=COUNTDOWN_MAX_S)
    """Length of the countdown of this launch, in seconds; ``null`` or left out for the setting of the parents."""
