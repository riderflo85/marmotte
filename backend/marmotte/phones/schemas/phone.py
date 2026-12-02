from collections.abc import Sequence

from ninja import Schema

from marmotte.notifications.utils.queue import valid_subscriptions
from marmotte.phones.models import Phone


class PhoneOut(Schema):
    id: int
    """Identifier of the phone, the one given when it subscribed."""
    name: str
    """Short name shown to the parents."""
    receives_alerts: bool
    """Whether the phone is a recipient of the alerts and of the information messages."""
    subscription_valid: bool
    """Whether the phone has a push subscription that the push service still accepts."""


class PhonePatchIn(Schema):
    receives_alerts: bool
    """Turn the alerts of the phone on (``true``) or off (``false``)."""


def phones_out(phones: Sequence[Phone]) -> list[PhoneOut]:
    """Describe ``phones``, in the same order, with one query for all their subscriptions."""
    valid_ids = set(valid_subscriptions(phones).values_list("phone_id", flat=True))
    return [
        PhoneOut(
            id=phone.pk,
            name=phone.name,
            receives_alerts=phone.receives_alerts,
            subscription_valid=phone.pk in valid_ids,
        )
        for phone in phones
    ]


def phone_out(phone: Phone) -> PhoneOut:
    """Describe one phone."""
    return phones_out([phone])[0]
