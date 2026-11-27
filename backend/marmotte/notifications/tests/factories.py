"""Test helpers that write phones with their push subscription."""

from itertools import count

from marmotte.notifications.models import PushSubscription
from marmotte.phones.models import Phone

_ENDPOINT_NUMBERS = count(1)
"""Numbers of the generated endpoints: each subscription gets its own (the endpoint is unique)."""


def make_phone(name: str = "iPhone", receives_alerts: bool = True, endpoint: str | None = None) -> Phone:
    """Write a phone and a valid push subscription for it.

    Without ``endpoint``, the subscription gets a new Apple push address, ``https://web.push.apple.com/<n>``.
    """
    phone = Phone.objects.create(name=name, receives_alerts=receives_alerts)
    if endpoint is None:
        endpoint = f"https://web.push.apple.com/{next(_ENDPOINT_NUMBERS)}"
    PushSubscription.objects.create(phone=phone, endpoint=endpoint, p256dh="client-key", auth="auth-secret")
    return phone
