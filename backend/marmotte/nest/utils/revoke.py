"""The removal of a device from the nest."""

from datetime import datetime

from django.db.models import Q

from marmotte.common.enums import NotificationKind
from marmotte.nest.models import Invitation
from marmotte.notifications.utils.queue import enqueue
from marmotte.phones.models import Phone


def revoke_phone(phone: Phone, now: datetime, *, notify: NotificationKind | None) -> None:
    """Remove ``phone``: no more key nor alerts, no invitation by it or for its place; call it in a transaction.

    ``notify`` is the last notification queued for it alone. Its row stays, for that delivery. Its person leaves with
    their last device, unless super admin. The rules that refuse a removal belong to the caller.
    """
    if notify is not None:
        enqueue(notify, now, now=now, to=[phone])
    phone.revoked_at = now
    phone.key_hash = None
    phone.receives_alerts = False
    phone.save(update_fields=["revoked_at", "key_hash", "receives_alerts"])
    Invitation.objects.filter(Q(inviter=phone) | Q(replaces=phone)).delete()
    person = phone.person
    if person is not None and not person.is_admin and not Phone.objects.filter(person=person).exists():
        # The rows of their removed devices stay, without a person (SET_NULL).
        person.delete()
