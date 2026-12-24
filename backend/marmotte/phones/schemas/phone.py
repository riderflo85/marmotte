from collections.abc import Sequence
from datetime import datetime

from ninja import Schema

from marmotte.nest.schemas.pairing import Name
from marmotte.nest.schemas.pairing import SecurityCode
from marmotte.notifications.utils.queue import valid_subscriptions
from marmotte.phones.models import Phone


class PhoneOut(Schema):
    id: int
    """Identifier of the device."""
    name: str
    """Short name shown to the parents."""
    person_id: int
    """Person of the nest whose device it is."""
    last_seen_at: datetime
    """Last time the app was opened on the device, within an hour."""
    receives_alerts: bool
    """Whether the phone is a recipient of the alerts and of the information messages."""
    subscription_valid: bool
    """Whether the phone has a push subscription that the push service still accepts."""


class PhonePatchIn(Schema):
    receives_alerts: bool | None = None
    """Turn the alerts of the phone on (``true``) or off (``false``); unchanged when absent."""
    name: Name | None = None
    """New name, for a device of the person of the calling one; unchanged when absent."""


class PhoneRemoveIn(Schema):
    security_code: SecurityCode | None = None
    """Security code of the nest, asked to a member who removes the device of another person."""


def phones_out(phones: Sequence[Phone]) -> list[PhoneOut]:
    """Describe ``phones``, in the same order, with one query for all their subscriptions."""
    valid_ids = set(valid_subscriptions(phones).values_list("phone_id", flat=True))
    return [
        PhoneOut(
            id=phone.pk,
            name=phone.name,
            # An active device always has a person; ``PhoneOut`` refuses ``None``.
            person_id=phone.person_id,  # pyright: ignore[reportArgumentType]
            last_seen_at=phone.last_seen_at,
            receives_alerts=phone.receives_alerts,
            subscription_valid=phone.pk in valid_ids,
        )
        for phone in phones
    ]


def phone_out(phone: Phone) -> PhoneOut:
    """Describe one phone."""
    return phones_out([phone])[0]
