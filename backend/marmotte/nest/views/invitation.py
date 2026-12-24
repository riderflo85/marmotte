from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.nest.schemas import InvitationIn
from marmotte.nest.schemas import InvitationOut
from marmotte.nest.utils.auth import calling_phone
from marmotte.nest.utils.pairing import INVITATION_TTL
from marmotte.nest.utils.pairing import create_invitation

router = Router(tags=["nest"])


@router.post("", response={201: InvitationOut, 403: ErrorOut, 404: ErrorOut, 409: ErrorOut})
def post_invitation(request: HttpRequest, payload: InvitationIn) -> Status[InvitationOut] | Status[ErrorOut]:
    """Invite a new device; the previous invitation of the calling device is cancelled."""
    try:
        _, code = create_invitation(calling_phone(request), **payload.model_dump())
    except ObjectDoesNotExist:
        return Status(404, ErrorOut(detail="No such person, or no such device of theirs.", code="not_found"))
    expires_in_s = int(INVITATION_TTL.total_seconds())
    return Status(201, InvitationOut(code=code, expires_in_s=expires_in_s, app_url=settings.APP_URL))
