"""The relay of the WebRTC negotiation: the offer of a phone goes to go2rtc, and its answer comes back.

The phone and go2rtc then talk to each other directly (the image and the sound do not go through the web service). The
relay only carries the two SDP, and tells the phone whether the answer brings a video.
"""

import asyncio
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.go2rtc import answer_has_video

LIVE_OFFER_TIMEOUT_S = 20.0
"""Seconds the whole relay gets, both offers and the pause between them: go2rtc starts a camera that is off."""

LIVE_RETRY_DELAY_S = 1.5
"""Seconds before the offer goes a second time when the first answer has no video: a camera that was just released
by the previous viewer is not free yet, and go2rtc answers without video until it is."""


@dataclass(frozen=True)
class RelayAnswer:
    """What the relay gives back to the phone."""

    sdp: str
    """The SDP answer of go2rtc."""

    video: bool
    """Whether the answer brings a video: false is sound only, the camera does not work."""


async def relay_offer(
    api: Go2rtcApi,
    sdp: str,
    *,
    timeout_s: float = LIVE_OFFER_TIMEOUT_S,
    retry_delay_s: float = LIVE_RETRY_DELAY_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> RelayAnswer:
    """Send the offer ``sdp`` of a phone to go2rtc and return its answer.

    An answer without video may only mean that the camera is not free yet (it was just released), so the same offer
    goes a second time after ``retry_delay_s``; an answer that still has no video is returned as it is, with ``video``
    false. One deadline of ``timeout_s`` seconds covers everything, the pause included.

    Raises ``ActionRefused`` (``live_unavailable``) when go2rtc does not answer, answers with an error, or does not
    answer before the deadline.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    try:
        async with asyncio.timeout_at(deadline):
            answer = await api.offer(sdp, timeout_s=max(deadline - loop.time(), 0.0))
            if not answer_has_video(answer):
                await sleep(retry_delay_s)
                answer = await api.offer(sdp, timeout_s=max(deadline - loop.time(), 0.0))
    except TimeoutError:
        raise ActionRefused(RefusalCode.LIVE_UNAVAILABLE, f"go2rtc did not answer within {timeout_s:g} s") from None
    except (Go2rtcUnavailable, Go2rtcRefused) as error:
        raise ActionRefused(RefusalCode.LIVE_UNAVAILABLE, str(error)) from error
    return RelayAnswer(sdp=answer, video=answer_has_video(answer))
