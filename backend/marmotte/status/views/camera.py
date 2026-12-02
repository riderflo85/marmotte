from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.status.runtime import get_runtime
from marmotte.status.schemas import StateOut
from marmotte.status.utils.camera import accept_camera_failure
from marmotte.status.utils.state import build_state

router = Router(tags=["status"])


@router.post("/accept-failure", response={200: StateOut, 409: ErrorOut})
def post_accept_camera_failure(request: HttpRequest) -> StateOut | Status[ErrorOut]:
    """Accept the failure of the camera, so that the app stops warning about it, and give the state.

    Refused when the camera is not failed (409, ``camera_not_failed``). Not authenticated yet: the device key of the
    paired phones arrives with lot 8.
    """
    runtime = get_runtime()
    try:
        accept_camera_failure(runtime.camera.status())
    except ActionRefused as refusal:
        return refusal_response(refusal)
    return build_state(runtime)
