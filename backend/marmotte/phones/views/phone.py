from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas.error import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.auth import calling_phone
from marmotte.phones.models import Phone
from marmotte.phones.schemas import PhoneOut
from marmotte.phones.schemas import PhonePatchIn
from marmotte.phones.schemas import PhoneRemoveIn
from marmotte.phones.schemas import phone_out
from marmotte.phones.schemas import phones_out
from marmotte.phones.utils.edit import edit_phone
from marmotte.phones.utils.recipients import take_alerts
from marmotte.phones.utils.removal import remove_phone
from marmotte.status.runtime import get_runtime

router = Router(tags=["phones"])

PHONE_NOT_FOUND = ErrorOut(detail="No phone has this identifier.", code="not_found")
"""The answer when the identifier in the address is not the one of a phone."""


@router.get("", response=list[PhoneOut])
def list_phones(request: HttpRequest) -> list[PhoneOut]:
    """Give the phones of the parents, by identifier, with whether each receives the alerts."""
    return phones_out(list(Phone.objects.order_by("id")))


@router.post("/take-alerts", response={200: list[PhoneOut], 401: ErrorOut, 409: ErrorOut})
def take_phone_alerts(request: HttpRequest) -> list[PhoneOut] | Status[ErrorOut]:
    """Make the calling device the only recipient of the alerts (« Je prends les alertes »), and give all the phones.

    Refused in service (409, ``last_recipient``) to a device that cannot be reached while another recipient can.
    """
    try:
        phones = take_alerts(calling_phone(request))
    except Phone.DoesNotExist:
        # Removed since it was authenticated.
        return refusal_response(ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired."))
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return phones_out(phones)


@router.patch("/{phone_id}", response={200: PhoneOut, 401: ErrorOut, 403: ErrorOut, 404: ErrorOut, 409: ErrorOut})
def patch_phone(request: HttpRequest, phone_id: int, payload: PhonePatchIn) -> PhoneOut | Status[ErrorOut]:
    """Rename a device or turn its alerts on or off; what is absent or already so is left alone (200).

    Muting the last reachable recipient in service is refused (409, ``last_recipient``), and renaming
    the device of another person too (403, ``admin_only``).
    """
    try:
        phone = edit_phone(calling_phone(request), phone_id, name=payload.name, receives_alerts=payload.receives_alerts)
    except Phone.DoesNotExist:
        return Status(404, PHONE_NOT_FOUND)
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return phone_out(phone)


@router.post("/{phone_id}/remove", response={204: None, 401: ErrorOut, 404: ErrorOut, 409: ErrorOut, 429: ErrorOut})
def post_phone_removal(request: HttpRequest, phone_id: int, payload: PhoneRemoveIn) -> Status[None] | Status[ErrorOut]:
    """Remove a device from the nest and cut what it has open: its state stream and its live.

    A member gives the security code to remove the device of another person: a wrong one is refused (409,
    ``wrong_security_code``), and after too many the device waits (429). Never the last device of the super admin (409,
    ``last_admin_device``), nor, in service, the last reachable recipient of the alerts (409, ``last_recipient``).
    """
    try:
        remove_phone(calling_phone(request), phone_id, payload.security_code)
    except Phone.DoesNotExist:
        return Status(404, PHONE_NOT_FOUND)
    except ActionRefused as refusal:
        return refusal_response(refusal)
    # The stream closes by itself, at its next look at the state.
    get_runtime().live_sessions.cut([phone_id])
    return Status(204, None)
