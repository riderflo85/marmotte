"""The wipe of the nest, asked with the hidden button: nothing of it can be recovered."""

import logging
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState
from marmotte.modes.utils.actions import end_service
from marmotte.modes.utils.machine import effective_mode
from marmotte.modes.utils.machine import in_service
from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.phones.models import Phone

logger = logging.getLogger(__name__)


def reset_nest(boot: BootReading, *, now: datetime | None = None) -> list[int]:
    """Erase the nest in one transaction and return the devices removed, whose live the caller then cuts.

    The service ends first, as usual, then each device is told and removed, then the invitations, the persons and the
    nest go. The settings and the code of the label stay. Refused (``MAINTENANCE``) during an update, with a nest or
    without. Without a nest, nothing is done.
    """
    now = now or timezone.now()
    with transaction.atomic():
        snapshot = ModeState.load().snapshot()
        if effective_mode(snapshot, boot) == Mode.MAINTENANCE:
            raise ActionRefused(RefusalCode.MAINTENANCE, "An update is running.")
        if Nest.current() is None:
            return []
        if in_service(snapshot):
            # Before the removals: the recipients are still there to be told.
            end_service(boot, now=now)
        phones = list(Phone.objects.select_related("person"))
        for phone in phones:
            revoke_phone(phone, now, notify=NotificationKind.NEST_ERASED)
        Invitation.objects.all().delete()
        Person.objects.all().delete()
        Nest.objects.all().delete()
    logger.warning("Nest erased: %d devices removed", len(phones))
    return [phone.pk for phone in phones]
