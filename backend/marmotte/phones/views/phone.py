from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.utils.errors import ActionRefused
from marmotte.phones.models import Phone
from marmotte.phones.schemas import PhoneOut
from marmotte.phones.schemas import PhonePatchIn
from marmotte.phones.schemas import phone_out
from marmotte.phones.schemas import phones_out
from marmotte.phones.utils.recipients import set_receives_alerts
from marmotte.phones.utils.recipients import take_alerts

router = Router(tags=["phones"])

PHONE_NOT_FOUND = ErrorOut(detail="No phone has this identifier.", code="not_found")
"""The answer when the identifier in the address is not the one of a phone."""


@router.get("", response=list[PhoneOut])
def list_phones(request: HttpRequest) -> list[PhoneOut]:
    """Give the phones of the parents, by identifier, with whether each receives the alerts.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    return phones_out(list(Phone.objects.order_by("id")))


@router.patch("/{phone_id}", response={200: PhoneOut, 404: ErrorOut, 409: ErrorOut})
def patch_phone(request: HttpRequest, phone_id: int, payload: PhonePatchIn) -> PhoneOut | Status[ErrorOut]:
    """Turn the alerts of a phone on or off; no change if it is already so (200).

    Muting the last recipient while the babyphone is in service is refused (409, ``last_recipient``). Not
    authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    try:
        phone = set_receives_alerts(Phone.objects.get(pk=phone_id), payload.receives_alerts)
    except Phone.DoesNotExist:
        return Status(404, PHONE_NOT_FOUND)
    except ActionRefused as refusal:
        return Status(409, ErrorOut.from_refusal(refusal))
    return phone_out(phone)


@router.post("/{phone_id}/take-alerts", response={200: list[PhoneOut], 404: ErrorOut})
def take_phone_alerts(request: HttpRequest, phone_id: int) -> list[PhoneOut] | Status[ErrorOut]:
    """Make this phone the only recipient of the alerts (« Je prends les alertes »), and give all the phones.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    try:
        phones = take_alerts(Phone.objects.get(pk=phone_id))
    except Phone.DoesNotExist:
        return Status(404, PHONE_NOT_FOUND)
    return phones_out(phones)
