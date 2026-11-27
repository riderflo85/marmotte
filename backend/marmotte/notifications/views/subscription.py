from django.http import HttpRequest
from ninja import Router
from ninja import Status
from ninja.errors import HttpError

from marmotte.notifications.schemas import SubscriptionIn
from marmotte.notifications.schemas import SubscriptionOut
from marmotte.notifications.utils.endpoints import is_push_service_endpoint
from marmotte.notifications.utils.push import unusable_keys
from marmotte.notifications.utils.subscriptions import subscribe

router = Router(tags=["notifications"])


@router.post("/subscriptions", response={200: SubscriptionOut, 201: SubscriptionOut})
def register_subscription(request: HttpRequest, payload: SubscriptionIn) -> Status[SubscriptionOut]:
    """Register the push subscription of a phone (201), or refresh the one it already has (200).

    Not authenticated yet: the device key of the paired phones arrives with lot 8. The endpoint must be the address of
    a known push service, the keys must be usable to encrypt a message, and the name must not be blank (422 otherwise);
    the answer never repeats the endpoint, since it identifies the phone.
    """
    if not is_push_service_endpoint(payload.endpoint):
        raise HttpError(422, "The endpoint is not the address of a known push service.")
    unusable = unusable_keys(payload.keys.p256dh, payload.keys.auth)
    if unusable:
        raise HttpError(422, unusable)
    name = payload.name.strip()
    if not name:
        raise HttpError(422, "The name of the phone is empty.")
    subscription, created = subscribe(name, payload.endpoint, payload.keys.p256dh, payload.keys.auth)
    phone = subscription.phone
    return Status(201 if created else 200, SubscriptionOut(phone_id=phone.pk, receives_alerts=phone.receives_alerts))
