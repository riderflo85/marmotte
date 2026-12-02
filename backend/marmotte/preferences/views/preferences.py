import logging

from django.http import HttpRequest
from ninja import Router

from marmotte.preferences.models import Preferences
from marmotte.preferences.schemas import PreferencesOut
from marmotte.preferences.schemas import PreferencesPatchIn

logger = logging.getLogger(__name__)

router = Router(tags=["preferences"])


@router.get("", response=PreferencesOut)
def get_preferences(request: HttpRequest) -> PreferencesOut:
    """Give the settings of the babyphone.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    return PreferencesOut.model_validate(Preferences.load())


@router.patch("", response=PreferencesOut)
def patch_preferences(request: HttpRequest, payload: PreferencesPatchIn) -> PreferencesOut:
    """Change the settings that are given and keep the others; a value outside the bounds is refused (422).

    One INFO line in the log gives the settings whose value changed, with their new value; nothing is written when no
    value differs. Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    preferences = Preferences.load()
    changes = payload.model_dump(exclude_unset=True)
    changed = {field: value for field, value in changes.items() if getattr(preferences, field) != value}
    for field, value in changes.items():
        setattr(preferences, field, value)
    # Only the given columns are written (and updated_at, which auto_now fills only when listed): two PATCH requests
    # on different settings at the same time do not overwrite each other.
    preferences.save(update_fields=[*changes, "updated_at"])
    if changed:
        logger.info("Settings changed: %s", " ".join(f"{field}={value}" for field, value in changed.items()))
    return PreferencesOut.model_validate(preferences)
