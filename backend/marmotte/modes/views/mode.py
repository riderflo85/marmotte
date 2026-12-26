from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NetworkLink
from marmotte.modes.models import ModeState
from marmotte.modes.schemas import SiesteIn
from marmotte.modes.utils.actions import end_service
from marmotte.modes.utils.actions import launch_sieste
from marmotte.modes.utils.actions import launch_silent
from marmotte.nest.utils.auth import calling_phone
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import read_live
from marmotte.status.schemas import StateOut
from marmotte.status.utils.mic import mic_status
from marmotte.status.utils.state import build_state

router = Router(tags=["modes"])


@router.post("/sieste", response={200: StateOut, 409: ErrorOut})
def post_sieste(request: HttpRequest, payload: SiesteIn) -> StateOut | Status[ErrorOut]:
    """Launch the Sieste, with the countdown of the body or else the setting of the parents, and give the state.

    Refused (409, with the reason in ``code``) in maintenance, when the Sieste is already running, when the setup Wi-Fi
    is open, when the micro is not working, or when nobody can receive the alerts; a countdown outside 5 to 300 seconds
    is refused (422).
    """
    runtime = get_runtime()
    boot = runtime.boot_clock.read()
    mic = mic_status(read_live(runtime, boot), ModeState.load().mic_test_failed)
    try:
        launch_sieste(
            boot,
            mic,
            countdown_s=payload.countdown_s,
            launched_by=calling_phone(request),
            setup_open=runtime.network.status().link == NetworkLink.SETUP,
        )
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return build_state(runtime)


@router.post("/silent", response={200: StateOut, 409: ErrorOut})
def post_silent(request: HttpRequest) -> StateOut | Status[ErrorOut]:
    """Launch the silent watch and give the state.

    Refused (409, with the reason in ``code``) in maintenance, when it is already running, or when nobody can receive
    the notifications. It does not depend on the micro.
    """
    runtime = get_runtime()
    try:
        launch_silent(runtime.boot_clock.read())
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return build_state(runtime)


@router.post("/end", response={200: StateOut, 409: ErrorOut})
def post_end(request: HttpRequest) -> StateOut | Status[ErrorOut]:
    """End the Sieste, during its countdown or after, or the silent watch, and give the state.

    Refused (409, with the reason in ``code``) in maintenance, or when nothing was launched.
    """
    runtime = get_runtime()
    try:
        end_service(runtime.boot_clock.read())
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return build_state(runtime)
