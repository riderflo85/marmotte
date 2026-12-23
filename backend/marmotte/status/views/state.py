from django.conf import settings
from django.http import HttpRequest
from django.http import HttpResponse
from ninja import Router

from marmotte.nest.utils.device_key import set_device_cookie
from marmotte.status.runtime import get_runtime
from marmotte.status.schemas import StateOut
from marmotte.status.utils.state import build_state

router = Router(tags=["status"])


@router.get("", response=StateOut)
def get_state(request: HttpRequest, response: HttpResponse) -> StateOut:
    """Give the whole state of the babyphone, once, read now: it shows what an action just did, never an older state.

    The cookie of the device key is set again, so that its year starts over each time the app is opened.
    """
    set_device_cookie(response, request.COOKIES[settings.DEVICE_COOKIE_NAME])
    return build_state(get_runtime())
