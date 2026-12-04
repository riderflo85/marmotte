import asyncio

import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.tests.fakes import make_answer
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.relay import LIVE_OFFER_TIMEOUT_S
from marmotte.live.utils.relay import LIVE_RETRY_DELAY_S
from marmotte.live.utils.relay import RelayAnswer
from marmotte.live.utils.relay import relay_offer

OFFER = "v=0\r\na=offer-of-the-phone\r\n"
"""The offer the phone sends: the relay does not read it."""


class FakeSleep:
    """A sleep that does not wait: it keeps the delays asked."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


async def _never_ends(delay: float) -> None:
    """A sleep that lasts much longer than any test: only the deadline of the relay ends it."""
    await asyncio.sleep(60.0)


class TestTiming:
    def test_values_of_the_design(self) -> None:
        """The deadline of the relay and the pause before the second offer are the ones of the design."""
        # THEN
        assert (LIVE_OFFER_TIMEOUT_S, LIVE_RETRY_DELAY_S) == (20.0, 1.5)


class TestRelayOffer:
    def test_answer_with_video_at_once(self) -> None:
        """An answer with the video is the end: one offer, no pause."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answers = [make_answer("first", video=True)]
        sleep = FakeSleep()
        # WHEN
        answer = asyncio.run(relay_offer(go2rtc, OFFER, sleep=sleep))
        # THEN
        assert answer == RelayAnswer(sdp=make_answer("first", video=True), video=True)
        assert go2rtc.offers == [OFFER]
        assert sleep.delays == []

    def test_retries_once_when_no_video_then_video(self) -> None:
        """No video in the first answer: the same offer goes again after the pause, and the second answer is kept."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answers = [make_answer("first", video=False), make_answer("second", video=True)]
        sleep = FakeSleep()
        # WHEN
        answer = asyncio.run(relay_offer(go2rtc, OFFER, sleep=sleep))
        # THEN
        assert answer == RelayAnswer(sdp=make_answer("second", video=True), video=True)
        assert go2rtc.offers == [OFFER, OFFER]
        assert sleep.delays == [1.5]

    def test_sound_only_after_two_answers_without_video(self) -> None:
        """Two answers without video: the last one goes to the phone, as sound only, and there is no third offer."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answers = [
            make_answer("first", video=False),
            make_answer("second", video=False),
            make_answer("third", video=True),
        ]
        sleep = FakeSleep()
        # WHEN
        answer = asyncio.run(relay_offer(go2rtc, OFFER, sleep=sleep))
        # THEN
        assert answer == RelayAnswer(sdp=make_answer("second", video=False), video=False)
        assert go2rtc.offers == [OFFER, OFFER]
        assert sleep.delays == [1.5]

    def test_pause_is_the_one_given(self) -> None:
        """The pause before the second offer is ``retry_delay_s``."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("same", video=False)
        sleep = FakeSleep()
        # WHEN
        asyncio.run(relay_offer(go2rtc, OFFER, retry_delay_s=0.25, sleep=sleep))
        # THEN
        assert sleep.delays == [0.25]

    def test_each_offer_gets_the_time_that_is_left(self) -> None:
        """One deadline covers the whole relay: the second offer waits for what the first one left."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answers = [make_answer("first", video=False), make_answer("second", video=True)]
        go2rtc.offer_delay_s = 0.05
        # WHEN
        asyncio.run(relay_offer(go2rtc, OFFER, timeout_s=5.0, sleep=FakeSleep()))
        # THEN
        first, second = go2rtc.offer_timeouts
        assert 4.9 < first <= 5.0
        assert 0.0 < second < first

    def test_unavailable_go2rtc_is_refused(self) -> None:
        """A go2rtc that does not answer is a refusal ``live_unavailable``, with the reason in the detail."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.reachable = False
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, sleep=FakeSleep()))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "go2rtc does not answer" in refusal.value.detail

    def test_refusing_go2rtc_is_refused(self) -> None:
        """A go2rtc that answers with an error is a refusal ``live_unavailable`` too."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.offer_error = Go2rtcRefused(500, "no such stream")
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, sleep=FakeSleep()))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "HTTP 500" in refusal.value.detail

    def test_go2rtc_lost_on_the_second_offer_is_refused(self) -> None:
        """A failure of the second offer is a refusal as well: the sound-only answer of the first is not used."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answers = [make_answer("first", video=False)]

        async def lose_go2rtc(delay: float) -> None:
            go2rtc.offer_error = Go2rtcUnavailable("go2rtc went away")

        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, sleep=lose_go2rtc))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert go2rtc.offers == [OFFER, OFFER]

    def test_total_timeout_is_refused(self) -> None:
        """A go2rtc that is too slow is a refusal ``live_unavailable`` once the deadline is over."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("slow", video=True)
        go2rtc.offer_delay_s = 60.0
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, timeout_s=0.05, sleep=FakeSleep()))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert "0.05" in refusal.value.detail

    def test_total_timeout_covers_the_pause_between_offers(self) -> None:
        """The pause before the second offer counts in the deadline: it is one for the whole relay."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.answer = make_answer("no-video", video=False)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            asyncio.run(relay_offer(go2rtc, OFFER, timeout_s=0.05, sleep=_never_ends))
        assert refusal.value.code is RefusalCode.LIVE_UNAVAILABLE
        assert go2rtc.offers == [OFFER]
