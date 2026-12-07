import re

from django.test import Client
from pytest_django import Settings


class TestLiveTestPage:
    def test_404_when_off(self, client: Client, settings: Settings) -> None:
        """Without MARMOTTE_LIVE_TEST_PAGE, /live-test/ answers 404: the setting hides the page."""
        # GIVEN
        settings.LIVE_TEST_PAGE = False
        # WHEN
        response = client.get("/live-test/")
        # THEN
        assert response.status_code == 404

    def test_200_when_on(self, client: Client, settings: Settings) -> None:
        """With the setting on, /live-test/ gives an HTML page that opens the live through the relay."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        response = client.get("/live-test/")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == "text/html; charset=utf-8"
        html = response.content.decode()
        assert "/api/live/offer" in html
        assert "/api/state/events" in html
        assert "/api/preferences" in html

    def test_page_loads_nothing_from_elsewhere(self, client: Client, settings: Settings) -> None:
        """The page is in French and loads no script, style, font or image from another host, nor any STUN server."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        response = client.get("/live-test/")
        # THEN
        html = response.content.decode()
        assert '<html lang="fr">' in html
        assert re.findall(r"""(?:src|href|action)\s*=\s*["']?(?:https?:)?//""", html) == []
        assert re.findall(r"""url\(\s*["']?(?:https?:)?//""", html) == []
        assert "@import" not in html
        assert "stun:" not in html
        assert "iceServers: []" in html

    def test_page_starts_playback_in_the_gesture_of_the_tap(self, client: Client, settings: Settings) -> None:
        """The tap gives the video its stream and asks it to play, sound on, with no await: iOS wants the gesture."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        response = client.get("/live-test/")
        # THEN
        html = response.content.decode()
        tap = html[html.index("function openLive()") : html.index("function closeLiveByHand()")]
        assert "await " not in tap
        assert tap.index("video.muted = false") < tap.index("startPlayback()") < tap.index("negotiate(session, 1)")
        assert "video.srcObject = session.stream" in tap

    def test_page_retries_once_with_a_fresh_connection(self, client: Client, settings: Settings) -> None:
        """An answer without video on the first attempt is retried once after 1.5 s, on a new peer connection."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        response = client.get("/live-test/")
        # THEN
        html = response.content.decode()
        assert "const NO_VIDEO_RETRY_DELAY_MS = 1500;" in html
        assert "!answer.video && attempt === 1" in html
        assert html.count("new RTCPeerConnection(") == 1
        assert "negotiate(session, 2)" in html

    def test_page_attaches_only_the_audio_track_without_video(self, client: Client, settings: Settings) -> None:
        """With an answer without video, the video track is not attached: Safari plays no sound with an empty track."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        response = client.get("/live-test/")
        # THEN
        html = response.content.decode()
        handler = html[html.index("peer.ontrack = (event) => {") : html.index("peer.onconnectionstatechange = () => {")]
        assert handler.index('if (!session.hasVideo && event.track.kind === "video") {') < handler.index("addTrack(")
        # The answer is read before the browser fires the track events, which come with setRemoteDescription.
        assert html.index("session.hasVideo = answer.video;") < html.index("await peer.setRemoteDescription(")

    def test_answers_head_but_refuses_other_methods(self, client: Client, settings: Settings) -> None:
        """The page is read only: HEAD works, POST answers 405."""
        # GIVEN
        settings.LIVE_TEST_PAGE = True
        # WHEN
        head = client.head("/live-test/")
        post = client.post("/live-test/")
        # THEN
        assert head.status_code == 200
        assert post.status_code == 405
