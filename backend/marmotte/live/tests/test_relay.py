import asyncio

import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.tests.fakes import make_answer
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.relay import LIVE_OFFER_TIMEOUT_S
from marmotte.live.utils.relay import RelayAnswer
from marmotte.live.utils.relay import relay_offer

OFFER = "v=0\r\na=offer-of-the-phone\r\n"
"""The offer the phone sends: the relay does not read it."""


class TestTiming:
    def test_values_of_the_design(self) -> None:
        """The deadline of the relay is the one of the design."""
        # THEN
        assert LIVE_OFFER_TIMEOUT_S == 20.0


class TestRelayOffer:
    def test_answer_with_video(self) -> None:
        """An answer with the video goes back to the phone as it is: one offer."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("first", video=True)
        # WHEN
        answer = asyncio.run(relay_offer(go2rtc, OFFER))
        # THEN
        assert answer == RelayAnswer(sdp=make_answer("first", video=True), video=True)
        assert go2rtc.offers == [OFFER]

    def test_answer_without_video_is_not_offered_again(self) -> None:
        """An answer without video goes back as sound only, and the offer is not posted a second time.

        Two posts of the same offer would leave go2rtc two sessions with the ICE credentials of the phone, and the
        connection would die. The phone tries again by itself, with a new offer.
        """
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("first", video=False)
        # WHEN
        answer = asyncio.run(relay_offer(go2rtc, OFFER))
        # THEN
        assert answer == RelayAnswer(sdp=make_answer("first", video=False), video=False)
        assert go2rtc.offers == [OFFER]

    def test_offer_gets_the_deadline_as_its_timeout(self) -> None:
        """go2rtc is told it has ``timeout_s`` seconds to answer."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("first", video=True)
        # WHEN
        asyncio.run(relay_offer(go2rtc, OFFER, timeout_s=5.0))
        # THEN
        assert go2rtc.offer_timeouts == [5.0]

    def test_unavailable_go2rtc_is_refused(self) -> None:
        """A go2rtc that does not answer is a refusal ``live_unavailable``, with the reason in the detail."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.reachable = False
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "go2rtc does not answer" in refusal.value.detail

    def test_refusing_go2rtc_is_refused(self) -> None:
        """A go2rtc that answers with an error is a refusal ``live_unavailable`` too."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.offer_error = Go2rtcRefused(500, "no such stream")
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "HTTP 500" in refusal.value.detail

    def test_total_timeout_is_refused(self) -> None:
        """A go2rtc that is too slow is a refusal ``live_unavailable`` once the deadline is over."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("slow", video=True)
        go2rtc.offer_delay_s = 60.0
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, timeout_s=0.05))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "0.05" in refusal.value.detail
