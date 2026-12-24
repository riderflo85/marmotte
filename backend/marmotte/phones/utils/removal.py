"""The removal of a device from the nest, asked by a parent (F-08)."""

import logging
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.auth import check_security_code
from marmotte.nest.utils.auth import read_again
from marmotte.nest.utils.auth import read_nest
from marmotte.nest.utils.auth import wrong_security_code
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.models import Delivery
from marmotte.notifications.models.delivery import UNFINISHED_STATUSES
from marmotte.phones.models import Phone
from marmotte.phones.utils.recipients import require_a_recipient_left

logger = logging.getLogger(__name__)


def remove_phone(caller: Phone, target_id: int, security_code: str | None, *, now: datetime | None = None) -> None:
    """Remove the device ``target_id`` from the nest, as ``caller`` asks: it receives a goodbye and nothing else.

    A member needs the security code to remove the device of another person. Raises ``Phone.DoesNotExist`` for an
    unknown or removed device, else ``ActionRefused``, in this order: ``last_admin_device`` (to everyone),
    ``last_recipient`` (in service), ``too_many_attempts`` and ``wrong_security_code``, counted against the caller. The
    slow check of the code happens before the write transaction, which looks again at all of it.
    """
    now = timezone.now() if now is None else now
    current, target = _removable(caller, target_id)
    checked_hash = None
    # Removed with its own person, or by the super admin: no code.
    if target.person_id != current.person_id and not (current.person is not None and current.person.is_admin):
        checked_hash = check_security_code(caller, security_code)
    with transaction.atomic():
        current, target = _removable(caller, target_id)
        if checked_hash is not None and read_nest().security_code_hash != checked_hash:
            raise wrong_security_code()
        # What still waits for it would reach a device that is out of the nest; the goodbye is queued after this.
        dropped, _ = Delivery.objects.filter(subscription__phone=target, status__in=UNFINISHED_STATUSES).delete()
        revoke_phone(target, now, notify=NotificationKind.DEVICE_REMOVED)
    logger.info("Device removed: phone=%s by_phone=%s dropped_deliveries=%d", target_id, current.pk, dropped)


def _removable(caller: Phone, target_id: int) -> tuple[Phone, Phone]:
    """Read the caller and the target again, and refuse what no code would allow."""
    current = read_again(caller)
    target = Phone.objects.select_related("person").get(pk=target_id)
    person = target.person
    if (
        person is not None
        and person.is_admin
        and not Phone.objects.filter(person=person).exclude(pk=target.pk).exists()
    ):
        raise ActionRefused(RefusalCode.LAST_ADMIN_DEVICE, "This is the last device of the super admin.")
    require_a_recipient_left(target)
    return current, target
