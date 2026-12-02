from django.http import HttpRequest
from ninja import Router

from marmotte.status.runtime import get_runtime
from marmotte.status.schemas import StateOut
from marmotte.status.utils.state import build_state

router = Router(tags=["status"])


@router.get("", response=StateOut)
def get_state(request: HttpRequest) -> StateOut:
    """Give the whole state of the babyphone, once, read now: it shows what an action just did, never an older state.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    return build_state(get_runtime())
