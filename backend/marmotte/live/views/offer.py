import logging

from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.live.schemas import LiveOfferIn
from marmotte.live.schemas import LiveOfferOut
from marmotte.live.utils.relay import relay_offer
from marmotte.nest.utils.auth import calling_phone
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime

logger = logging.getLogger(__name__)

router = Router(tags=["live"])


@router.post("/offer", response={200: LiveOfferOut, 401: ErrorOut, 503: ErrorOut})
async def post_offer(request: HttpRequest, payload: LiveOfferIn) -> LiveOfferOut | Status[ErrorOut]:
    """Relay the WebRTC offer of a phone to go2rtc and give back its answer, which says whether it carries a video.

    ``video`` false means sound only: the camera does not work, or is not free yet (a camera on demand that a viewer has
    just left). The phone that wants to try again closes its connection and posts a new offer once, after 1.5 s: the
    relay posts each offer to go2rtc once. ``video`` is also false when go2rtc answers with a video but the camera
    watcher sees the camera failed with the source still running (a track that never carries an image). Refused (503,
    ``live_unavailable``) when go2rtc does not answer, and (401, ``not_paired``) when the device was removed during the
    negotiation: it gets no answer and go2rtc is restarted.
    """
    runtime = get_runtime()
    phone = calling_phone(request)
    runtime.live_sessions.note(phone.pk)
    try:
        answer = await relay_offer(runtime.go2rtc, payload.sdp)
    except ActionRefused as refusal:
        logger.warning("Live refused: %s", refusal)
        return refusal_response(refusal)
    # Noted again: a restart for another removal, during the negotiation, forgot the note above.
    runtime.live_sessions.note(phone.pk)
    if not await Phone.objects.filter(pk=phone.pk).aexists():
        runtime.live_sessions.cut([phone.pk])
        return refusal_response(ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired."))
    watcher = runtime.camera_watcher
    stuck = answer.video and watcher is not None and watcher.video_stuck()
    video = answer.video and not stuck
    # The log says when the watcher, not go2rtc, took the video away: a stuck track is not an answer without video.
    outcome = "yes" if video else "no, the camera's track is stuck" if stuck else "no"
    logger.info("Live opened (video: %s)", outcome)
    return LiveOfferOut(sdp=answer.sdp, video=video)
