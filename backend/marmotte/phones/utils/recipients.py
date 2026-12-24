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
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.queue import remove_recipient
from marmotte.notifications.utils.queue import valid_subscriptions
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


def require_a_recipient_left(phone: Phone) -> None:
    """Refuse (``last_recipient``), in service, to leave ``phone`` out when it is the only one that can be reached.

    A device that is not a recipient, or whose subscription is missing or invalid, can always be left out: it takes
    nothing away. An invalid one does not count as another recipient either. Call it inside a transaction.
    """
    if in_service(ModeState.load().snapshot()) and recipients() == [phone]:
        raise ActionRefused(
            RefusalCode.LAST_RECIPIENT,
            f"Phone {phone.pk} is the last reachable recipient of the alerts and the babyphone is in service.",
        )


def set_receives_alerts(phone: Phone, receives: bool, *, now: datetime | None = None) -> Phone:
    """Turn the alerts of ``phone`` on or off, and tell its parents; return the phone as the database has it.

    The phone is read again inside the transaction, so a phone object that is out of date does not matter: a phone
    already in the requested state is left alone and nothing is queued (no second « Alertes coupées »).
    Muting the last phone that can be reached while the babyphone is in service raises
    ``ActionRefused(LAST_RECIPIENT)`` (``require_a_recipient_left``); outside a service it is allowed. Raises
    ``Phone.DoesNotExist`` if the phone no longer exists. A change writes one INFO line in the log, with the id of the
    phone; a phone left alone and a refusal write none.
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
    coupées ». All of it is one transaction, and there is always a recipient: the phone itself. A phone whose
    subscription is missing or invalid receives nothing: in service, it takes the alerts from no reachable one
    (``LAST_RECIPIENT``). The
    phones are given by ``id``, as the database has them now. Raises ``Phone.DoesNotExist`` if the phone no longer
    exists. One INFO line in the log gives the phone, whether it was added and the ids of the phones removed; nothing is
    written when the phone was already the only recipient.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        chosen = Phone.objects.get(pk=phone.pk)
        # Whether it can be reached once a recipient, whatever it is now.
        if not valid_subscriptions([chosen]).exists() and recipients() and in_service(ModeState.load().snapshot()):
            raise ActionRefused(
                RefusalCode.LAST_RECIPIENT,
                f"Phone {chosen.pk} has no valid subscription to take the alerts with and the babyphone is in service.",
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
