"""The relay of the WebRTC negotiation: the offer of a phone goes to go2rtc, and its answer comes back.

The phone and go2rtc then talk to each other directly (the image and the sound do not go through the web service). The
relay only carries the two SDP, adds the address that go2rtc drops, and tells the phone whether the answer has a video.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.common.local_address import read_ipv4
from marmotte.live.utils.candidates import with_dropped_candidate
from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.go2rtc import answer_has_video

LIVE_OFFER_TIMEOUT_S = 20.0
"""Seconds the relay gets to have the answer of go2rtc, which starts a camera that is off."""


@dataclass(frozen=True)
class RelayAnswer:
    """What the relay gives back to the phone."""

    sdp: str
    """The SDP answer of go2rtc."""

    video: bool
    """Whether the answer brings a video: false is sound only, because the camera does not work or is not free yet."""


async def relay_offer(
    api: Go2rtcApi,
    sdp: str,
    *,
    timeout_s: float = LIVE_OFFER_TIMEOUT_S,
    read_address: Callable[[], str | None] = read_ipv4,
) -> RelayAnswer:
    """Send the offer ``sdp`` of a phone to go2rtc, once, and return its answer, within ``timeout_s`` seconds.

    The answer also announces the address of the Pi that ``read_address`` gives when go2rtc leaves it out (a hotspot,
    see ``with_dropped_candidate``).

    An answer without video is returned as it is, with ``video`` false: the offer is never posted again. go2rtc would
    then hold two sessions with the same ICE credentials of the phone, and the first one, which nobody answers, would
    take over the checks of the connection that the phone really uses, which would break. The phone that wants to try
    again closes its connection and offers a new one.

    Raises ``ActionRefused`` (``live_unavailable``) when go2rtc does not answer, answers with an error, or does not
    answer before the deadline.
    """
    try:
        async with asyncio.timeout(timeout_s):
            answer = await api.offer(sdp, timeout_s=timeout_s)
    except TimeoutError:
        raise ActionRefused(RefusalCode.LIVE_UNAVAILABLE, f"go2rtc did not answer within {timeout_s:g} s") from None
    except (Go2rtcUnavailable, Go2rtcRefused) as error:
        raise ActionRefused(RefusalCode.LIVE_UNAVAILABLE, str(error)) from error
    return RelayAnswer(sdp=with_dropped_candidate(answer, read_address()), video=answer_has_video(answer))
