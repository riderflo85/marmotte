import logging

from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.live.schemas import LiveOfferIn
from marmotte.live.schemas import LiveOfferOut
from marmotte.live.utils.relay import relay_offer
from marmotte.status.runtime import get_runtime

logger = logging.getLogger(__name__)

router = Router(tags=["live"])


@router.post("/offer", response={200: LiveOfferOut, 503: ErrorOut})
async def post_offer(request: HttpRequest, payload: LiveOfferIn) -> LiveOfferOut | Status[ErrorOut]:
    """Relay the WebRTC offer of a phone to go2rtc and give back its answer, which says whether it carries a video.

    ``video`` false means sound only: the camera does not work, and the camera watcher is told. Refused (503,
    ``live_unavailable``) when go2rtc does not answer. Not authenticated yet: the device key of the paired phones
    arrives with lot 8.
    """
    runtime = get_runtime()
    try:
        answer = await relay_offer(runtime.go2rtc, payload.sdp)
    except ActionRefused as refusal:
        logger.warning("Live refused: %s", refusal)
        return refusal_response(refusal)
    if runtime.camera_watcher is not None:
        runtime.camera_watcher.note_opening(answer.video)
    logger.info("Live opened (video: %s)", "yes" if answer.video else "no")
    return LiveOfferOut(sdp=answer.sdp, video=answer.video)
