from django.http import HttpRequest
from ninja import Router

from marmotte.preferences.models import Preferences
from marmotte.preferences.schemas import PreferencesOut
from marmotte.preferences.schemas import PreferencesPatchIn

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

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    preferences = Preferences.load()
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(preferences, field, value)
    # Only the given columns are written (and updated_at, which auto_now fills only when listed): two PATCH requests
    # on different settings at the same time do not overwrite each other.
    preferences.save(update_fields=[*changes, "updated_at"])
    return PreferencesOut.model_validate(preferences)
