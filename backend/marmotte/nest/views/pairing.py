from collections.abc import Callable

from django.http import HttpRequest
from django.http import HttpResponse
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Nest
from marmotte.nest.schemas import CreateNestIn
from marmotte.nest.schemas import JoinNestIn
from marmotte.nest.schemas import PairedOut
from marmotte.nest.schemas import PairingOut
from marmotte.nest.schemas import RecoverAdminIn
from marmotte.nest.utils.attempts import address_key
from marmotte.nest.utils.attempts import limiter
from marmotte.nest.utils.auth import PublicSameOrigin
from marmotte.nest.utils.device_key import set_device_cookie
from marmotte.nest.utils.pairing import create_nest
from marmotte.nest.utils.pairing import join_nest
from marmotte.nest.utils.pairing import recover_admin
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime

router = Router(tags=["nest"])

ENTRY_RESPONSES = {201: PairedOut, 409: ErrorOut, 429: ErrorOut}
"""The answers of the three ways into the nest."""


@router.get("", auth=None, response=PairingOut)
def get_pairing(request: HttpRequest) -> PairingOut:
    """Say whether a nest exists, and nothing else about it, and whether the setup Wi-Fi is open."""
    setup_open = get_runtime().network.status().link == NetworkLink.SETUP
    return PairingOut(nest_exists=Nest.current() is not None, setup_open=setup_open)


@router.post("/nest", auth=PublicSameOrigin(), response=ENTRY_RESPONSES)
def post_nest(request: HttpRequest, response: HttpResponse, payload: CreateNestIn) -> Status[PairedOut]:
    """Create the nest with the code of the label (409 ``nest_exists`` once there is one)."""
    return _enter(request, response, lambda: create_nest(**payload.model_dump()))


@router.post("/join", auth=PublicSameOrigin(), response=ENTRY_RESPONSES)
def post_join(request: HttpRequest, response: HttpResponse, payload: JoinNestIn) -> Status[PairedOut]:
    """Join the nest with an invitation (409 ``nest_full`` if the last place was taken)."""
    return _enter(request, response, lambda: join_nest(**payload.model_dump()))


@router.post("/recover", auth=PublicSameOrigin(), response=ENTRY_RESPONSES)
def post_recover(request: HttpRequest, response: HttpResponse, payload: RecoverAdminIn) -> Status[PairedOut]:
    """Bring the super admin back with the code of the label and the security code."""
    return _enter(request, response, lambda: recover_admin(**payload.model_dump()))


def _enter(request: HttpRequest, response: HttpResponse, way_in: Callable[[], tuple[Phone, str]]) -> Status[PairedOut]:
    """Run ``way_in`` under the limit of the wrong codes, and give the new device its cookie."""
    with limiter.attempt(address_key(request), RefusalCode.PAIRING_REFUSED):
        phone, key = way_in()
    set_device_cookie(response, key)
    return Status(201, PairedOut(phone_id=phone.pk, receives_alerts=phone.receives_alerts))
