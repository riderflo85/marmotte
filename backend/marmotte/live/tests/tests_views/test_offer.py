import asyncio
import json
import logging
from functools import partial
from typing import Any

import pytest
from django.test import AsyncClient

from marmotte.base.tests.log_lines import log_lines
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.tests.fakes import make_answer
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.relay import relay_offer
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


class RecordingWatcher(CameraWatcher):
    """A camera watcher that keeps what the relay tells it, and does nothing else."""

    def __init__(self) -> None:
        super().__init__(FakeGo2rtc(), _permanent_camera)
        self.openings: list[bool] = []
        """What ``note_opening`` was told, in order."""

    def note_opening(self, video: bool) -> None:
        self.openings.append(video)


@pytest.fixture(autouse=True)
def _no_pause_before_the_second_offer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the pause of the relay away: a test that gets an answer without video does not wait for 1.5 s."""
    monkeypatch.setattr("marmotte.live.views.offer.relay_offer", partial(relay_offer, retry_delay_s=0.0))


@pytest.fixture
def go2rtc() -> FakeGo2rtc:
    """The go2rtc of the test, which answers with the video, and the runtime of the web service that uses it."""
    go2rtc = FakeGo2rtc()
    go2rtc.answer = ANSWER_WITH_VIDEO
    install_runtime(go2rtc=go2rtc)
    return go2rtc


def _post(async_client: AsyncClient, payload: dict[str, Any]) -> Any:  # noqa: ANN401
    """Post ``payload`` as JSON to the offer route and return the response."""
    return asyncio.run(async_client.post("/api/live/offer", data=json.dumps(payload), content_type="application/json"))


class TestOfferView:
    def test_returns_the_answer(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """POST /api/live/offer relays the offer to go2rtc and answers with its SDP and ``video``."""
        # GIVEN
        go2rtc.answer = ANSWER_WITH_VIDEO
        # WHEN
        response = _post(async_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 200
        assert response.json() == {"sdp": ANSWER_WITH_VIDEO, "video": True}
        assert go2rtc.offers == [OFFER]

    def test_tells_the_watcher_an_opening_with_video(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """The camera watcher is told that the opening gave a video."""
        # GIVEN
        watcher = RecordingWatcher()
        install_runtime(go2rtc=go2rtc).camera_watcher = watcher
        # WHEN
        _post(async_client, {"sdp": OFFER})
        # THEN
        assert watcher.openings == [True]

    def test_sound_only_notes_a_failed_opening(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """Without video after the two offers, the answer says so and the watcher is told the opening failed."""
        # GIVEN
        go2rtc.answer = ANSWER_SOUND_ONLY
        watcher = RecordingWatcher()
        install_runtime(go2rtc=go2rtc).camera_watcher = watcher
        # WHEN
        response = _post(async_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 200
        assert response.json() == {"sdp": ANSWER_SOUND_ONLY, "video": False}
        assert go2rtc.offers == [OFFER, OFFER]
        assert watcher.openings == [False]

    def test_works_without_a_watcher(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A runtime without a camera watcher (none watches the camera) still relays."""
        # GIVEN
        runtime = install_runtime(go2rtc=go2rtc)
        # WHEN
        response = _post(async_client, {"sdp": OFFER})
        # THEN
        assert runtime.camera_watcher is None
        assert response.status_code == 200
        assert response.json()["video"] is True

    def test_503_live_unavailable(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A go2rtc that does not answer is a 503 ``live_unavailable``, and no opening is told to the watcher."""
        # GIVEN
        go2rtc.reachable = False
        watcher = RecordingWatcher()
        install_runtime(go2rtc=go2rtc).camera_watcher = watcher
        # WHEN
        response = _post(async_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "live_unavailable"
        assert "go2rtc does not answer" in response.json()["detail"]
        assert watcher.openings == []

    def test_503_when_go2rtc_refuses(self, async_client: AsyncClient, go2rtc: FakeGo2rtc) -> None:
        """A go2rtc that answers with an error status is a 503 ``live_unavailable`` as well."""
        # GIVEN
        go2rtc.offer_error = Go2rtcRefused(500, "no such stream")
        # WHEN
        response = _post(async_client, {"sdp": OFFER})
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "live_unavailable"

    @pytest.mark.parametrize("payload", [{"sdp": ""}, {}])
    def test_422_on_empty_sdp(self, async_client: AsyncClient, go2rtc: FakeGo2rtc, payload: dict[str, Any]) -> None:
        """An offer without SDP, or with an empty one, is a 422 and go2rtc is not asked."""
        # WHEN
        response = _post(async_client, payload)
        # THEN
        assert response.status_code == 422
        assert go2rtc.offers == []

    def test_logs_the_opening(
        self, async_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An opening with video is logged at INFO, one without at INFO too, saying whether there was video."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        # WHEN
        _post(async_client, {"sdp": OFFER})
        go2rtc.answer = ANSWER_SOUND_ONLY
        _post(async_client, {"sdp": OFFER})
        # THEN
        assert log_lines(caplog, OFFER_LOGGER) == [
            (logging.INFO, "Live opened (video: yes)"),
            (logging.INFO, "Live opened (video: no)"),
        ]

    def test_logs_a_refusal_as_a_warning(
        self, async_client: AsyncClient, go2rtc: FakeGo2rtc, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A refused opening is logged at WARNING, with the code and the reason."""
        # GIVEN
        caplog.set_level(logging.INFO, logger=OFFER_LOGGER)
        go2rtc.reachable = False
        # WHEN
        _post(async_client, {"sdp": OFFER})
        # THEN
        lines = log_lines(caplog, OFFER_LOGGER)
        assert [level for level, _ in lines] == [logging.WARNING]
        assert lines[0][1].startswith("Live refused: live_unavailable: ")
