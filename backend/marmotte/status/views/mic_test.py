from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import read_live
from marmotte.status.schemas import StateOut
from marmotte.status.utils.state import build_state

router = Router(tags=["status"])


@router.post("", response={202: StateOut, 409: ErrorOut, 503: ErrorOut})
def post_mic_test(request: HttpRequest) -> Status[StateOut] | Status[ErrorOut]:
    """Start the noise test of the micro (202) and give the state: the loop of the web follows the test and judges it.

    Refused while another test runs (409, ``test_running``); 503 (``detection_unavailable``) when the detection is not
    running, since there is nothing to listen to, and 503 (``detection_starting``) while it has listened for less than
    30 s, since its noise floor is not reliable yet. Not authenticated yet: the device key of the paired phones
    arrives with lot 8.
    """
    runtime = get_runtime()
    boot = runtime.boot_clock.read()
    try:
        runtime.tester.start(read_live(runtime, boot), boot)
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return Status(202, build_state(runtime))
