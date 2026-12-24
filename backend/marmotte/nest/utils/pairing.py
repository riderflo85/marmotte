"""The ways into the nest: creating it, inviting a device, joining, and the return of the super admin.

The slow hashing of the codes happens before the write transaction: the database is locked for writing as soon as one
starts (``IMMEDIATE``), and an alert must not wait for it. The transaction checks again what may have changed meanwhile.
"""

from datetime import datetime
from datetime import timedelta

from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.nest.utils.auth import read_again
from marmotte.nest.utils.auth import require_admin
from marmotte.nest.utils.codes import INVITATION_CODE_LENGTH
from marmotte.nest.utils.codes import hash_token
from marmotte.nest.utils.codes import make_code
from marmotte.nest.utils.codes import normalize_code
from marmotte.nest.utils.codes import normalize_name
from marmotte.nest.utils.device_key import make_device_key
from marmotte.nest.utils.label import check_label_code
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.utils.queue import enqueue
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime

INVITATION_TTL = timedelta(minutes=5)
"""Validity of an invitation code."""
MAX_DEVICES = 6
"""Most devices in the nest."""
PERSON_NAME_MAX_LENGTH = 40
"""Longest name of a person, numbered or not."""
REFUSED_DETAIL = "These codes do not open the nest."
"""The one sentence of every refused entry: it does not say which element is wrong."""


def create_nest(
    label_code: str,
    nest_name: str,
    security_code: str,
    person_name: str,
    device_name: str,
    *,
    now: datetime | None = None,
) -> tuple[Phone, str]:
    """Create the nest, its super admin and their first device; give the device and its key."""
    _require_no_nest()
    if not check_label_code(label_code):
        raise _refused()
    security_code_hash = make_password(security_code)
    with transaction.atomic():
        _require_no_nest()
        Nest.objects.create(name=nest_name, security_code_hash=security_code_hash)
        person = Person.objects.create(name=person_name, is_admin=True)
        return _new_phone(person, device_name, now or timezone.now())


def create_invitation(
    inviter: Phone,
    *,
    person_id: int | None,
    person_name: str | None,
    replaces_id: int | None,
    now: datetime | None = None,
) -> tuple[Invitation, str]:
    """Invite one device, for the person ``person_id`` or a new one named ``person_name``; give it and its code.

    It replaces the previous invitation of ``inviter``. With ``replaces_id``, the new device takes the place of that
    one. A new person cannot take the name of another (``name_taken``, with a free one). Raises ``Person.DoesNotExist``
    or ``Phone.DoesNotExist`` for an unknown person, or a device not of theirs.
    """
    now = now or timezone.now()
    code = make_code(INVITATION_CODE_LENGTH)
    with transaction.atomic():
        current = read_again(inviter)
        person = None if person_id is None else Person.objects.get(pk=person_id)
        replaced = None if replaces_id is None else Phone.objects.select_related("person").get(pk=replaces_id)
        # Only the super admin adds or replaces a device of their own: a member could pass for them.
        owners = (person, None if replaced is None else replaced.person)
        if any(owner is not None and owner.is_admin for owner in owners):
            require_admin(current)
        if replaced is None:
            _require_free_place()
        elif person is None or replaced.person != person:
            raise Phone.DoesNotExist("That device is not one of this person.")
        if person_name is not None and (free := _free_name(person_name)) != person_name:
            raise ActionRefused(RefusalCode.NAME_TAKEN, "A person already has that name.", suggested_name=free)
        Invitation.objects.filter(inviter=current).delete()
        invitation = Invitation.objects.create(
            code_hash=hash_token(code),
            expires_at=now + INVITATION_TTL,
            inviter=current,
            person=person,
            person_name=person_name or "",
            replaces=replaced,
        )
    return invitation, code


def join_nest(
    nest_name: str,
    security_code: str,
    invitation_code: str,
    device_name: str,
    *,
    now: datetime | None = None,
) -> tuple[Phone, str]:
    """Let in the device of an invitation, which is consumed; give it and its key."""
    now = now or timezone.now()
    nest, _ = _invited(nest_name, invitation_code, now)
    checked_hash = nest.security_code_hash
    if not check_password(security_code, checked_hash):
        raise _refused()
    with transaction.atomic():
        nest, invitation = _invited(nest_name, invitation_code, now)
        if nest.security_code_hash != checked_hash:
            raise _refused()
        replaced = invitation.replaces
        if replaced is None:
            _require_free_place()
        # The invited name may have been taken meanwhile, and whoever joins did not type it: number it.
        person = invitation.person or Person.objects.create(name=_free_name(invitation.person_name))
        # Read before the replaced device leaves: it is told too, or it would lose its alerts without a word.
        told_ids = Q(pk=invitation.inviter.pk) | Q(person__is_admin=True)
        if replaced is not None:
            told_ids |= Q(pk=replaced.pk)
        told = list(Phone.objects.filter(told_ids))
        invitation.delete()
        phone, key = _new_phone(person, device_name, now, replaced=replaced)
        enqueue(NotificationKind.DEVICE_PAIRED, now, now=now, to=told, phone_name=phone.name)
    return phone, key


def recover_admin(
    label_code: str, security_code: str, device_name: str, *, now: datetime | None = None
) -> tuple[Phone, str]:
    """Give the super admin a new device, against the label code and the security code; give it and its key.

    Their only device is replaced; with several, the new one is added, or takes the place of the one unused for the
    longest time when the nest is full.
    """
    now = now or timezone.now()
    nest = Nest.current()
    if nest is None or not check_label_code(label_code):
        raise _refused()
    checked_hash = nest.security_code_hash
    if not check_password(security_code, checked_hash):
        raise _refused()
    with transaction.atomic():
        nest = Nest.current()
        if nest is None or nest.security_code_hash != checked_hash:
            raise _refused()
        admin = Person.objects.get(is_admin=True)
        own = list(Phone.objects.filter(person=admin).order_by("last_seen_at"))
        replaced = own[0] if len(own) == 1 or (own and Phone.objects.count() >= MAX_DEVICES) else None
        if replaced is None:
            _require_free_place()
        # Read before the replaced device leaves: it is told too, or it would lose its alerts without a word.
        told = list(Phone.objects.all())
        phone, key = _new_phone(admin, device_name, now, replaced=replaced)
        enqueue(NotificationKind.ADMIN_RECOVERED, now, now=now, to=told, phone_name=phone.name)
    return phone, key


def _refused() -> ActionRefused:
    return ActionRefused(RefusalCode.PAIRING_REFUSED, REFUSED_DETAIL)


def _require_no_nest() -> None:
    if Nest.current() is not None:
        raise ActionRefused(RefusalCode.NEST_EXISTS, "The nest already exists.")


def _free_name(name: str) -> str:
    """Return ``name``, or if a person has it, the first free "name (n)", the name shortened to fit."""
    taken = {normalize_name(other) for other in Person.objects.values_list("name", flat=True)}
    free, number = name, 0
    while normalize_name(free) in taken:
        number += 1
        suffix = f" ({number})"
        free = name[: PERSON_NAME_MAX_LENGTH - len(suffix)].rstrip() + suffix
    return free


def _require_free_place() -> None:
    """Refuse (``nest_full``) one more device, naming the one unused for the longest time."""
    if Phone.objects.count() >= MAX_DEVICES:
        unused = Phone.objects.order_by("last_seen_at")[0]
        raise ActionRefused(RefusalCode.NEST_FULL, "The nest has no free place.", phone_name=unused.name)


def _invited(nest_name: str, invitation_code: str, now: datetime) -> tuple[Nest, Invitation]:
    """Return the nest of that name and its valid invitation of that code, or refuse."""
    nest = Nest.current()
    if nest is None or normalize_name(nest_name) != normalize_name(nest.name):
        raise _refused()
    code_hash = hash_token(normalize_code(invitation_code))
    invitation = Invitation.objects.filter(code_hash=code_hash, expires_at__gt=now).first()
    if invitation is None:
        raise _refused()
    return nest, invitation


def _new_phone(person: Person, name: str, now: datetime, *, replaced: Phone | None = None) -> tuple[Phone, str]:
    """Write a device of ``person`` and give its key; call it in a transaction.

    ``replaced`` is removed, leaves it its alerts, and has its live cut once the transaction is committed.
    """
    key = make_device_key()
    phone = Phone.objects.create(
        name=name,
        person=person,
        key_hash=hash_token(key),
        last_seen_at=now,
        receives_alerts=replaced is not None and replaced.receives_alerts,
    )
    # After the creation: the person still has a device, and does not leave with the old one.
    if replaced is not None:
        revoke_phone(replaced, now, notify=None)
        # It may be a stolen phone that is watching; never cut for a transaction that is rolled back.
        replaced_id = replaced.pk
        # robust: the new device is committed, an error of the cut is logged and must not lose its key.
        transaction.on_commit(lambda: get_runtime().live_sessions.cut([replaced_id]), robust=True)
    return phone, key
