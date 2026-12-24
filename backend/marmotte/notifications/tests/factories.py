"""Test helpers that write phones with their push subscription."""

from itertools import count

from marmotte.nest.models import Person
from marmotte.nest.utils.codes import hash_token
from marmotte.notifications.models import PushSubscription
from marmotte.phones.models import Phone

_ENDPOINT_NUMBERS = count(1)
"""Numbers of the generated endpoints: each subscription gets its own (the endpoint is unique)."""


def make_person(name: str = "Parent A", is_admin: bool = False) -> Person:
    """Write a person of the nest."""
    return Person.objects.create(name=name, is_admin=is_admin)


def make_phone(
    name: str = "iPhone",
    receives_alerts: bool = True,
    endpoint: str | None = None,
    person: Person | None = None,
    key: str | None = None,
) -> Phone:
    """Write a phone and a valid push subscription for it.

    Without ``person``, the phone gets a new one of its own: an active device always has one. Without ``endpoint``,
    the subscription gets a new Apple push address, ``https://web.push.apple.com/<n>``. ``key`` is the device key, of
    which only the hash is written.
    """
    phone = Phone.objects.create(
        name=name,
        receives_alerts=receives_alerts,
        person=person or make_person("Parent B"),
        key_hash=None if key is None else hash_token(key),
    )
    if endpoint is None:
        endpoint = f"https://web.push.apple.com/{next(_ENDPOINT_NUMBERS)}"
    PushSubscription.objects.create(phone=phone, endpoint=endpoint, p256dh="client-key", auth="auth-secret")
    return phone
