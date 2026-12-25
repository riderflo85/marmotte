"""The change of the nest by its super admin: its name and its security code."""

from django.contrib.auth.hashers import make_password
from django.db import transaction

from marmotte.nest.utils.auth import check_security_code
from marmotte.nest.utils.auth import read_again
from marmotte.nest.utils.auth import read_nest
from marmotte.nest.utils.auth import require_admin
from marmotte.nest.utils.auth import wrong_security_code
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
        checked_hash = check_security_code(caller, current_code)
        new_hash = make_password(security_code)
    with transaction.atomic():
        require_admin(read_again(caller))
        nest = read_nest()
        if new_hash is not None:
            if nest.security_code_hash != checked_hash:
                raise wrong_security_code()
            nest.security_code_hash = new_hash
        if name is not None:
            nest.name = name
        nest.save(update_fields=["name", "security_code_hash"])
