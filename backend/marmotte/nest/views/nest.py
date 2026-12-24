from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas.error import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.nest.schemas import NestOut
from marmotte.nest.schemas import NestPatchIn
from marmotte.nest.schemas import PersonOut
from marmotte.nest.utils.auth import calling_phone
from marmotte.nest.utils.update import update_nest
from marmotte.phones.models import Phone

router = Router(tags=["nest"])


@router.get("", response={200: NestOut, 401: ErrorOut})
def get_nest(request: HttpRequest) -> NestOut | Status[ErrorOut]:
    """Give the nest, its people, and who the calling device is."""
    return _nest_out(calling_phone(request))


@router.patch("", response={200: NestOut, 401: ErrorOut, 403: ErrorOut, 409: ErrorOut, 429: ErrorOut})
def patch_nest(request: HttpRequest, payload: NestPatchIn) -> NestOut | Status[ErrorOut]:
    """Rename the nest or change its security code, for the super admin only (403, ``admin_only``).

    A new code needs the current one: a wrong one is refused (409, ``wrong_security_code``), and after too many the
    device waits (429).
    """
    try:
        update_nest(
            calling_phone(request),
            name=payload.name,
            security_code=payload.security_code,
            current_code=payload.current_security_code,
        )
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return _nest_out(calling_phone(request))


def _nest_out(phone: Phone) -> NestOut | Status[ErrorOut]:
    nest = Nest.current()
    person = phone.person
    if nest is None or person is None:
        # Erased since the device was authenticated.
        return refusal_response(ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired."))
    people = [
        PersonOut(id=other.pk, name=other.name, is_admin=other.is_admin) for other in Person.objects.order_by("id")
    ]
    return NestOut(name=nest.name, people=people, phone_id=phone.pk, person_id=person.pk, is_admin=person.is_admin)
