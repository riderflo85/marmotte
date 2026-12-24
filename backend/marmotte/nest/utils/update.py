"""The change of the nest by its super admin: its name and its security code."""

from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import make_password
from django.db import transaction

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Nest
from marmotte.nest.utils.attempts import limiter
from marmotte.nest.utils.auth import read_again
from marmotte.nest.utils.auth import require_admin
from marmotte.phones.models import Phone


def update_nest(caller: Phone, *, name: str | None, security_code: str | None, current_code: str | None) -> None:
    """Apply what the super admin asks, entirely or not at all; ``None`` leaves a value as it is.

    A new ``security_code`` needs the one in force: a wrong one raises ``ActionRefused(WRONG_SECURITY_CODE)``, counted
    against the calling device. The slow hashing happens before the write transaction (see ``pairing``).
    """
    require_admin(read_again(caller))
    checked_hash = None
    new_hash = None
    if security_code is not None:
        with limiter.attempt(f"phone:{caller.pk}", RefusalCode.WRONG_SECURITY_CODE):
            checked_hash = _nest().security_code_hash
            if not check_password(current_code or "", checked_hash):
                raise _wrong_code()
        new_hash = make_password(security_code)
    with transaction.atomic():
        require_admin(read_again(caller))
        nest = _nest()
        if new_hash is not None:
            if nest.security_code_hash != checked_hash:
                raise _wrong_code()
            nest.security_code_hash = new_hash
        if name is not None:
            nest.name = name
        nest.save(update_fields=["name", "security_code_hash"])


def _nest() -> Nest:
    nest = Nest.current()
    if nest is None:
        # Erased since the device was authenticated.
        raise ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired.")
    return nest


def _wrong_code() -> ActionRefused:
    return ActionRefused(RefusalCode.WRONG_SECURITY_CODE, "That is not the security code of the nest.")
