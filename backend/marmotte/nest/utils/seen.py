"""The sign of life of the devices."""

import logging
from datetime import datetime
from datetime import timedelta

from django.db import OperationalError

from marmotte.phones.models import Phone

SEEN_EVERY = timedelta(hours=1)
"""Shortest time between two writes of the sign of life of a device, to spare the SD card."""

logger = logging.getLogger(__name__)


def touch_seen(phone: Phone, now: datetime) -> None:
    """Note that ``phone`` gave a sign of life at ``now``, and that it is no longer absent.

    A busy database is only logged: the request of the parent must not fail for that.
    """
    if now - phone.last_seen_at < SEEN_EVERY:
        return
    try:
        # The condition again in the query: parallel requests each loaded the date from before the first write.
        Phone.objects.filter(pk=phone.pk, last_seen_at__lte=now - SEEN_EVERY).update(
            last_seen_at=now, absence_notified_at=None
        )
    except OperationalError as error:
        logger.warning("Sign of life of device %s not written: %s", phone.pk, error)
        return
    phone.last_seen_at = now
    phone.absence_notified_at = None
