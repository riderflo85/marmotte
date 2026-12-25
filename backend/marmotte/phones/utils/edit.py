"""The change of a device asked by a parent: its name and its alerts."""

from django.db import transaction

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.auth import read_again
from marmotte.phones.models import Phone
from marmotte.phones.utils.recipients import set_receives_alerts


def edit_phone(caller: Phone, phone_id: int, *, name: str | None, receives_alerts: bool | None) -> Phone:
    """Apply what ``caller`` asks to the device ``phone_id``, entirely or not at all; ``None`` leaves a value as it is.

    Any device sets the alerts of any other (F-34, rules of ``set_receives_alerts``); only the devices of a person
    rename each other (``admin_only``). Raises ``Phone.DoesNotExist`` for an unknown or removed device.
    """
    with transaction.atomic():
        current = read_again(caller)
        phone = Phone.objects.get(pk=phone_id)
        if name is not None:
            if phone.person_id != current.person_id:
                raise ActionRefused(RefusalCode.ADMIN_ONLY, "Only its person renames a device.")
            phone.name = name
            phone.save(update_fields=["name"])
        if receives_alerts is not None:
            phone = set_receives_alerts(phone, receives_alerts)
    return phone
