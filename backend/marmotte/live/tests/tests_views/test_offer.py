import asyncio
import json
import logging
from functools import partial
from typing import Any

import pytest
from django.test import AsyncClient
from django.utils import timezone

from marmotte.base.tests.log_lines import log_lines
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.tests.fakes import make_answer
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.live_sessions import LiveSessions
from marmotte.live.utils.relay import relay_offer
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime
from marmotte.status.tests.fakes import install_runtime

OFFER_LOGGER = "marmotte.live.views.offer"
"""The logger of the view, whose lines the tests read."""

OFFER = "v=0\r\na=offer-of-the-phone\r\n"
"""The offer the phone sends."""

ANSWER_WITH_VIDEO = make_answer(video=True)
"""An answer of go2rtc that sends the video."""

ANSWER_SOUND_ONLY = make_answer(video=False)
"""An answer of go2rtc with the camera failed: the video section is kept, ``inactive``."""


async def _permanent_camera() -> bool:
    """The setting of the parents for the watcher of the tests: the camera is permanent."""
    return False


class RemovingGo2rtc(FakeGo2rtc):
    """A go2rtc during whose answer the calling device is removed from the nest."""

    def __init__(self, phone: Phone) -> None:
        super().__init__()
        self.phone = phone
        self.sessions: LiveSessions | None = None
        """Sessions that, for another removal, restart go2rtc during the negotiation."""

    async def offer(self, sdp: str, *, timeout_s: float) -> str:
        if self.sessions is not None:
            self.sessions.cut([self.phone.pk])
            await self.sessions.tick()
        answer = await super().offer(sdp, timeout_s=timeout_s)
        await Phone.all_objects.filter(pk=self.phone.pk).aupdate(revoked_at=timezone.now())
        return answer


class StubbedWatcher(CameraWatcher):
    """A camera watcher whose answer to ``video_stuck`` is the one the test sets."""

    def __init__(self, *, stuck: bool) -> None:
        super().__init__(FakeGo2rtc(), _permanent_camera)
        self.stuck = stuck
        """What ``video_stuck`` answers."""

    def video_stuck(self) -> bool:
        return self.stuck


@pytest.fixture(autouse=True)
def no_local_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the relay find no address for the Pi: the answers stay the ones of go2rtc, on any network of the machine."""
    monkeypatch.setattr("marmotte.live.views.offer.relay_offer", partial(relay_offer, read_address=lambda: None))


@pytest.fixture
def go2rtc() -> FakeGo2rtc:
    """The go2rtc of the test, which answers with the video, and the runtime of the web service that uses it."""
    go2rtc = FakeGo2rtc()
    go2rtc.answer = ANSWER_WITH_VIDEO
    install_runtime(go2rtc=go2rtc)
    return go2rtc


def _post(async_phone_client: AsyncClient, payload: dict[str, Any]) -> Any:  # noqa: ANN401
    """Post ``payload`` as JSON to the offer route and return the response."""
    return asyncio.run(
        async_phone_client.post("/api/live/offer", data=json.dumps(payload), content_type="application/json")
    )


# The key of the client is read in another thread, which sees only what is committed.
@pytest.mark.django_db(transaction=True)
class TestOfferView:
    def test_returns_the_answer(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """POST /api/live/offer relays the offer to go2rtc and answers with its SDP and ``video``."""
        # GIVEN
        go2rtc.answer = ANSWER_WITH_VIDEO
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 200
        assert response.json() == {"sdp": ANSWER_WITH_VIDEO, "video": True}
        assert go2rtc.offers == [OFFER]

    def test_sound_only_answer_is_posted_once(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """An answer without video is sound only, and the offer is not posted again: the phone retries by itself."""
        # GIVEN
        go2rtc.answer = ANSWER_SOUND_ONLY
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 200
        assert response.json() == {"sdp": ANSWER_SOUND_ONLY, "video": False}
        assert go2rtc.offers == [OFFER]

    def test_working_camera_keeps_the_video(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A watcher that does not see the video stuck leaves the answer as go2rtc gave it."""
        # GIVEN
        install_runtime(go2rtc=go2rtc).camera_watcher = StubbedWatcher(stuck=False)
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.json() == {"sdp": ANSWER_WITH_VIDEO, "video": True}

    def test_stuck_video_is_sound_only(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """go2rtc answers with a video, but its source runs without images: the answer is sound only."""
        # GIVEN
        install_runtime(go2rtc=go2rtc).camera_watcher = StubbedWatcher(stuck=True)
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 200
        assert response.json() == {"sdp": ANSWER_WITH_VIDEO, "video": False}

    def test_works_without_a_watcher(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A runtime without a camera watcher (none watches the camera): the answer alone decides."""
        # GIVEN
        runtime = install_runtime(go2rtc=go2rtc)
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert runtime.camera_watcher is None
        assert response.status_code == 200
        assert response.json()["video"] is True

    def test_503_live_unavailable(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A go2rtc that does not answer is a 503 ``live_unavailable``."""
        # GIVEN
        go2rtc.reachable = False
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "live_unavailable"
        assert "go2rtc does not answer" in response.json()["detail"]

    def test_503_when_go2rtc_refuses(self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A go2rtc that answers with an error status is a 503 ``live_unavailable`` as well."""
        # GIVEN
        go2rtc.offer_error = Go2rtcRefused(500, "no such stream")
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "live_unavailable"

    @pytest.mark.parametrize("payload", [{"sdp": ""}, {}])
    def test_422_on_empty_sdp(
        self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc, payload: dict[str, Any]
    ) -> None:
        """An offer without SDP, or with an empty one, is a 422 and go2rtc is not asked."""
        # WHEN
        response = _post(async_phone_client, payload)
        # THEN
        assert response.status_code == 422
        assert go2rtc.offers == []

    def test_logs_the_opening(
        self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An opening is logged at INFO, with whether the answer to the phone has a video."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        # WHEN
        _post(async_phone_client, {"sdp": OFFER})
        go2rtc.answer = ANSWER_SOUND_ONLY
        _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert log_lines(caplog, OFFER_LOGGER) == [
            (logging.INFO, "Live opened (video: yes)"),
            (logging.INFO, "Live opened (video: no)"),
        ]

    def test_logs_a_stuck_video_as_such(
        self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An answer with a video that the watcher sees stuck is logged as no video, and says why."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        install_runtime(go2rtc=go2rtc).camera_watcher = StubbedWatcher(stuck=True)
        # WHEN
        _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert log_lines(caplog, OFFER_LOGGER) == [
            (logging.INFO, "Live opened (video: no, the camera's track is stuck)")
        ]

    def test_logs_an_answer_without_video_without_the_stuck_reason(
        self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An answer that has no video by itself is logged as no video only, even when the watcher sees it stuck."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        go2rtc.answer = ANSWER_SOUND_ONLY
        install_runtime(go2rtc=go2rtc).camera_watcher = StubbedWatcher(stuck=True)
        # WHEN
        _post(async_phone_client, {"sdp": OFFER})
        # THEN
        assert log_lines(caplog, OFFER_LOGGER) == [(logging.INFO, "Live opened (video: no)")]

    def test_logs_a_refusal_as_a_warning(
        self, async_phone_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A refused opening is logged at WARNING, with the code and the reason."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        go2rtc.reachable = False
        # WHEN
        _post(async_phone_client, {"sdp": OFFER})
        # THEN
        lines = log_lines(caplog, OFFER_LOGGER)
        assert [level for level, _ in lines] == [logging.WARNING]
        assert lines[0][1].startswith("Live refused: live_unavailable: ")

    @pytest.mark.parametrize("restarted_meanwhile", [False, True])
    def test_an_offer_answered_after_the_removal_is_cut(
        self, async_phone_client: AsyncClient, admin_phone: Phone, restarted_meanwhile: bool
    ) -> None:
        """A device removed during the negotiation gets no answer, and go2rtc is restarted."""
        # GIVEN
        go2rtc = RemovingGo2rtc(admin_phone)
        go2rtc.answer = ANSWER_WITH_VIDEO
        runtime = install_runtime(go2rtc=go2rtc)
        runtime.live_sessions.cut([0])
        asyncio.run(runtime.live_sessions.tick())
        go2rtc.restarts = 0
        if restarted_meanwhile:
            go2rtc.sessions = runtime.live_sessions
        # WHEN
        response = _post(async_phone_client, {"sdp": OFFER})
        asyncio.run(runtime.live_sessions.tick())
        # THEN
        assert response.status_code == 401
        assert response.json()["code"] == "not_paired"
        assert go2rtc.restarts == (2 if restarted_meanwhile else 1)

    def test_a_phone_that_got_an_answer_is_cut_when_removed(
        self, async_phone_client: AsyncClient, admin_phone: Phone, go2rtc: FakeGo2rtc
    ) -> None:
        """The device is noted, even if a restart happens during its negotiation."""
        # GIVEN
        sessions = get_runtime().live_sessions
        sessions.cut([0])
        asyncio.run(sessions.tick())
        go2rtc.restarts = 0
        # WHEN
        _post(async_phone_client, {"sdp": OFFER})
        sessions.cut([admin_phone.pk])
        asyncio.run(sessions.tick())
        # THEN
        assert go2rtc.restarts == 1
