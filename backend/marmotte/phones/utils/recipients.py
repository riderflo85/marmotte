"""Rules of the alert recipients: who may stop receiving the alerts, who takes them, and who can be launched for."""

import logging
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import in_service
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.queue import remove_recipient
from marmotte.phones.models import Phone

logger = logging.getLogger(__name__)

# The functions below change phones inside ``transaction.atomic()``. The database opens its transactions with
# ``BEGIN IMMEDIATE`` (settings/django/databases.py): the write lock is taken at the start, so the phones are counted
# and changed with no other request in between, and two requests cannot each mute "the second to last" recipient.


def _add_recipient(phone: Phone, now: datetime) -> None:
    """Turn the alerts of ``phone`` on and queue « Alertes activées » for it alone; call it inside a transaction."""
    phone.receives_alerts = True
    phone.save(update_fields=["receives_alerts"])
    enqueue(NotificationKind.RECIPIENT_ADDED, now, now=now, to=[phone])


def _subscribed(phone: Phone) -> bool:
    return PushSubscription.objects.filter(phone=phone).exists()


def require_a_recipient_left(phone: Phone) -> None:
    """Refuse (``last_recipient``), in service, to leave ``phone`` out when no other subscribed device is alerted.

    A device that is not a recipient, or has no subscription, can always be left out. Call it inside a transaction.
    """
    if not phone.receives_alerts or not _subscribed(phone):
        return
    others = Phone.objects.filter(receives_alerts=True, push_subscription__isnull=False).exclude(pk=phone.pk)
    if in_service(ModeState.load().snapshot()) and not others.exists():
        raise ActionRefused(
            RefusalCode.LAST_RECIPIENT,
            f"Phone {phone.pk} is the last recipient of the alerts and the babyphone is in service.",
        )


def set_receives_alerts(phone: Phone, receives: bool, *, now: datetime | None = None) -> Phone:
    """Turn the alerts of ``phone`` on or off, and tell its parents; return the phone as the database has it.

    The phone is read again inside the transaction, so a phone object that is out of date does not matter: a phone
    already in the requested state is left alone and nothing is queued (no second « Alertes coupées »).
    Muting the last phone that receives the alerts while the babyphone is in service raises
    ``ActionRefused(LAST_RECIPIENT)``; outside a service it is allowed. A phone whose subscription is invalid still
    counts as a recipient (F-37), one without any subscription does not. Raises ``Phone.DoesNotExist`` if the phone no
    longer exists. A change writes one INFO line in the log, with the id of the phone; a phone left alone and a refusal
    write none.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        current = Phone.objects.get(pk=phone.pk)
        if current.receives_alerts == receives:
            return current
        if receives:
            _add_recipient(current, now)
        else:
            require_a_recipient_left(current)
            remove_recipient(current, now=now)
    logger.info("Recipient %s: phone=%s", "added" if receives else "removed", current.pk)
    return current


def take_alerts(phone: Phone, *, now: datetime | None = None) -> list[Phone]:
    """Make ``phone`` the only recipient of the alerts (« Je prends les alertes », F-33), and return every phone.

    ``phone`` is told « Alertes activées » if it was not a recipient; each other recipient is told « Alertes
    coupées ». All of it is one transaction, and there is always a recipient: the phone itself. A phone without any
    subscription receives nothing: in service, it takes the alerts from no subscribed one (``LAST_RECIPIENT``). The
    phones are given by ``id``, as the database has them now. Raises ``Phone.DoesNotExist`` if the phone no longer
    exists. One INFO line in the log gives the phone, whether it was added and the ids of the phones removed; nothing is
    written when the phone was already the only recipient.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        chosen = Phone.objects.get(pk=phone.pk)
        others_subscribed = Phone.objects.filter(receives_alerts=True, push_subscription__isnull=False)
        if not _subscribed(chosen) and others_subscribed.exists() and in_service(ModeState.load().snapshot()):
            raise ActionRefused(
                RefusalCode.LAST_RECIPIENT,
                f"Phone {chosen.pk} has no subscription to take the alerts with and the babyphone is in service.",
            )
        added = not chosen.receives_alerts
        if added:
            _add_recipient(chosen, now)
        removed = list(Phone.objects.filter(receives_alerts=True).exclude(pk=chosen.pk).order_by("id"))
        for other in removed:
            remove_recipient(other, now=now)
        phones = list(Phone.objects.order_by("id"))
    if added or removed:
        logger.info(
            "Alerts taken: phone=%s added=%s removed_phones=%s", chosen.pk, added, [other.pk for other in removed]
        )
    return phones


def launch_refusal() -> RefusalCode | None:
    """Return why a mode cannot be launched for lack of a recipient, or ``None`` if one can receive the alerts.

    ``NO_RECIPIENT``: no phone receives the alerts. ``NO_VALID_RECIPIENT``: some do, but none has a valid
    subscription (``recipients()``), so the parents must open Marmotte again on one of them. Call it in the transaction
    of the launch, so that the answer holds until the mode is written.
    """
    if recipients():
        return None
    if Phone.objects.filter(receives_alerts=True).exists():
        return RefusalCode.NO_VALID_RECIPIENT
    return RefusalCode.NO_RECIPIENT
