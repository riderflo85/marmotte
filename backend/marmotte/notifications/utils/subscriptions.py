"""Registration of the Web Push subscription of a phone."""

from django.db import transaction

from marmotte.notifications.models import PushSubscription
from marmotte.phones.models import Phone


def subscribe(name: str, endpoint: str, p256dh: str, auth: str) -> tuple[PushSubscription, bool]:
    """Register the subscription of a phone, or refresh it when its ``endpoint`` is already known.

    A known endpoint is the same phone subscribing again (the app reopened, the push service renewed the keys, the phone
    was refused and subscribed anew): the keys and the name of the phone are updated, and the subscription is valid
    again. Whether the phone receives the alerts is left as the parents chose it. An unknown endpoint creates the phone
    and its subscription. Returns the subscription, and whether it was created.

    One transaction, so that a failure never leaves a phone without subscription; the writes of SQLite are serialized
    (``IMMEDIATE``), so two requests for the same endpoint cannot both create it.
    """
    with transaction.atomic():
        subscription = PushSubscription.objects.select_related("phone").filter(endpoint=endpoint).first()
        if subscription is not None:
            subscription.p256dh = p256dh
            subscription.auth = auth
            subscription.invalid_at = None
            subscription.invalid_reason = ""
            subscription.save(update_fields=["p256dh", "auth", "invalid_at", "invalid_reason", "updated_at"])
            subscription.phone.name = name
            subscription.phone.save(update_fields=["name"])
            return subscription, False
        # A device that subscribes receives the alerts, until the pairing creates the devices (lot 8).
        phone = Phone.objects.create(name=name, receives_alerts=True)
        subscription = PushSubscription.objects.create(phone=phone, endpoint=endpoint, p256dh=p256dh, auth=auth)
        return subscription, True
