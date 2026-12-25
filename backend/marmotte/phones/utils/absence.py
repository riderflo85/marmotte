"""The recipients that give no sign of life (P45): their alerts may reach nobody, and nothing else would say so."""

from datetime import datetime
from datetime import timedelta

from marmotte.common.enums import NotificationKind
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.queue import valid_subscriptions
from marmotte.phones.models import Phone

ABSENT_AFTER = timedelta(days=7)
"""Longest time without opening the app that says nothing about a recipient."""


def tell_absent_recipients(now: datetime, launched_by: Phone) -> None:
    """Queue one « ne donne plus signe de vie » for each recipient newly silent; call it inside a transaction.

    It goes to the recipients that are not silent and to ``launched_by``; only when none of them can receive anything,
    to the other silent ones, whose notifications may well work. It is noted on the device so that one absence is told
    once (``touch_seen`` forgets it). With nobody to tell, nothing is noted: a later launch tells it.
    """
    alerted = recipients()
    silent = [p for p in alerted if p.pk != launched_by.pk and now - p.last_seen_at > ABSENT_AFTER]
    present = [*(p for p in alerted if p not in silent), launched_by]
    reachable = valid_subscriptions(present).exists()
    for phone in silent:
        to = present if reachable else [p for p in silent if p != phone]
        if not to:
            continue
        if phone.absence_notified_at is None:
            days = (now - phone.last_seen_at).days
            enqueue(NotificationKind.DEVICE_ABSENT, now, now=now, to=to, phone_name=phone.name, days=days)
            phone.absence_notified_at = now
            phone.save(update_fields=["absence_notified_at"])
