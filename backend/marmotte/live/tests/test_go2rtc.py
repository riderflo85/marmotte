import asyncio
import json
from collections.abc import Awaitable
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.live.utils.go2rtc import answer_has_video
from marmotte.live.utils.go2rtc import parse_stream

FIXTURES = Path(__file__).parent / "fixtures" / "go2rtc"
"""The answers of go2rtc 1.9.15 captured with the fake camera (addresses anonymised)."""

SDP_FIXTURES = Path(__file__).parent / "fixtures" / "sdp"
"""The WebRTC answers of go2rtc 1.9.15 to the offer of a browser, captured with the fake camera (anonymised)."""

BASE_URL = "http://go2rtc.test"
"""The address the client under test is given: nothing listens there, the transport is a stand-in."""


def _capture(name: str) -> dict[str, Any]:
    """Return the JSON of the captured answer ``name`` (without ``.json``)."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _answer(name: str) -> str:
    """Return the captured SDP answer ``name`` (without ``.sdp``), with the lines ended by LF as the file keeps them."""
    return (SDP_FIXTURES / f"{name}.sdp").read_text(encoding="utf-8")


def _sdp(*sections: str) -> str:
    """Join the lines of an SDP the way WebRTC does, with CRLF, a CRLF at the end included."""
    return "".join(f"{line}\r\n" for section in sections for line in section.split("\n"))


SESSION = "v=0\no=- 1 1 IN IP4 127.0.0.1\ns=-\nt=0 0"
"""The session lines every hand-written SDP starts with."""

AUDIO = "m=audio 9 UDP/TLS/RTP/SAVPF 111\na=rtpmap:111 opus/48000/2\na=sendonly"
"""An audio section sent by go2rtc."""


def _video(*, port: int = 9, direction: str | None = "sendonly") -> str:
    """A video section with the given port and direction attribute (none when ``direction`` is ``None``)."""
    lines = f"m=video {port} UDP/TLS/RTP/SAVPF 96\na=rtpmap:96 H264/90000"
    return lines if direction is None else f"{lines}\na={direction}"


def _call[T](handler: Callable[[httpx.Request], httpx.Response], action: Callable[[Go2rtcClient], Awaitable[T]]) -> T:
    """Run ``action`` on a client whose transport is ``handler``, and close the client."""

    async def run() -> T:
        client = Go2rtcClient(BASE_URL, transport=httpx.MockTransport(handler))
        try:
            return await action(client)
        finally:
            await client.aclose()

    return asyncio.run(run())


class TestParseStream:
    def test_running_camera(self) -> None:
        """A camera that sends images is a running video producer, with the bytes it received."""
        # WHEN
        info = parse_stream(_capture("streams_running"))
        # THEN
        assert info == StreamInfo(exists=True, video_running=True, video_bytes=21085835, viewers=0)

    def test_idle_camera(self) -> None:
        """With nobody watching and no preload, nothing runs: no video, no viewer."""
        # WHEN
        info = parse_stream(_capture("streams_idle"))
        # THEN
        assert info == StreamInfo(exists=True, video_running=False, video_bytes=0, viewers=0)

    def test_failed_camera(self) -> None:
        """A camera that stopped is still listed with its frozen counter: judging it stale is up to the watcher."""
        # WHEN
        info = parse_stream(_capture("streams_failed"))
        # THEN
        assert info == StreamInfo(exists=True, video_running=True, video_bytes=37823380, viewers=0)

    def test_camera_failed_at_start(self) -> None:
        """The audio producer runs but the video one never started: no video, whatever the audio bytes."""
        # WHEN
        info = parse_stream(_capture("streams_failed_at_start"))
        # THEN
        assert info == StreamInfo(exists=True, video_running=False, video_bytes=0, viewers=0)

    def test_audio_producer_is_not_the_video(self) -> None:
        """The audio producer is an ``exec:`` source too: the video one is told apart by its media."""
        # GIVEN
        data = _capture("streams_running")
        data["producers"] = [data["producers"][1]]
        # WHEN
        info = parse_stream(data)
        # THEN
        assert info.video_running is False
        assert info.video_bytes == 0

    def test_unknown_stream_does_not_exist(self) -> None:
        """What is not a description of a stream (go2rtc answers 404 and no JSON for an unknown one) does not exist."""
        # WHEN / THEN
        absent = StreamInfo(exists=False, video_running=False, video_bytes=0, viewers=0)
        assert parse_stream(None) == absent
        assert parse_stream({}) == absent
        assert parse_stream(["baby"]) == absent

    def test_preload_is_not_a_viewer(self) -> None:
        """The preload is a consumer of the stream, but nobody watches through it."""
        # GIVEN
        data = _capture("streams_running")
        assert [consumer["format_name"] for consumer in data["consumers"]] == ["preload"]
        # WHEN
        info = parse_stream(data)
        # THEN
        assert info.viewers == 0

    def test_viewer_is_counted(self) -> None:
        """The real capture with a browser connected has one viewer: the preload next to it is not counted."""
        # GIVEN
        data = _capture("streams_viewer")
        assert [consumer["format_name"] for consumer in data["consumers"]] == ["preload", "webrtc/json"]
        without_preload = {**data, "consumers": [c for c in data["consumers"] if c["format_name"] != "preload"]}
        # WHEN
        beside_preload = parse_stream(data)
        alone = parse_stream(without_preload)
        # THEN
        assert beside_preload == StreamInfo(
            exists=True, video_running=True, video_bytes=data["producers"][0]["bytes_recv"], viewers=1
        )
        assert alone.viewers == 1

    def test_connected_viewer_has_an_address(self) -> None:
        """The viewer of the capture has its ICE up: go2rtc lists the address it answers from (``remote_addr``)."""
        # GIVEN
        data = _capture("streams_viewer")
        viewer = next(consumer for consumer in data["consumers"] if consumer["format_name"] == "webrtc/json")
        # THEN
        assert viewer["remote_addr"]
        assert viewer["protocol"] == "http+udp"

    def test_unconnected_session_is_not_a_viewer(self) -> None:
        """A session that never connected is listed by go2rtc (for about 30 s) but nobody watches through it.

        The capture is an offer that was answered and never applied, as the test page does when it abandons its first
        attempt (no video): the consumer has no ``remote_addr`` and its protocol is ``http`` only.
        """
        # GIVEN
        data = _capture("streams_unconnected")
        offers = [consumer for consumer in data["consumers"] if consumer["format_name"] == "webrtc/json"]
        assert len(offers) == 1
        assert "remote_addr" not in offers[0]
        assert offers[0]["protocol"] == "http"
        alone = {**data, "consumers": offers}
        # WHEN
        beside_preload = parse_stream(data)
        without_preload = parse_stream(alone)
        # THEN
        assert beside_preload.viewers == 0
        assert without_preload.viewers == 0
        assert beside_preload.video_running
        assert beside_preload.video_bytes == data["producers"][0]["bytes_recv"]

    def test_unconnected_session_next_to_a_connected_viewer_counts_one(self) -> None:
        """Only the connected viewer is counted when an abandoned session is listed beside it."""
        # GIVEN
        connected = _capture("streams_viewer")
        unconnected = _capture("streams_unconnected")
        orphan = next(consumer for consumer in unconnected["consumers"] if consumer["format_name"] == "webrtc/json")
        data = {**connected, "consumers": [*connected["consumers"], orphan]}
        # WHEN
        info = parse_stream(data)
        # THEN
        assert info.viewers == 1

    def test_empty_address_is_not_connected(self) -> None:
        """An address that is empty (or not a text) is no address: the session is not connected."""
        # GIVEN
        consumers = [
            {"format_name": "webrtc/json", "remote_addr": ""},
            {"format_name": "webrtc/json", "remote_addr": None},
            {"format_name": "webrtc/json", "remote_addr": 0},
        ]
        # WHEN
        info = parse_stream({"producers": [], "consumers": consumers})
        # THEN
        assert info.viewers == 0

    def test_consumers_can_be_null(self) -> None:
        """On a fresh start go2rtc writes ``null`` instead of an empty list of consumers."""
        # WHEN
        info = parse_stream({"producers": None, "consumers": None})
        # THEN
        assert info == StreamInfo(exists=True, video_running=False, video_bytes=0, viewers=0)


class TestAnswerHasVideo:
    def test_sendonly_video(self) -> None:
        """A video section go2rtc sends is a video."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, AUDIO, _video(direction="sendonly"))) is True

    def test_sendrecv_video(self) -> None:
        """A video section that sends and receives is a video."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, _video(direction="sendrecv"))) is True

    def test_video_without_direction_is_sendrecv(self) -> None:
        """Without a direction attribute, a section sends and receives."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, _video(direction=None))) is True

    def test_video_port_zero(self) -> None:
        """A section whose port is 0 is refused, whatever its direction."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, AUDIO, _video(port=0))) is False

    def test_inactive_video(self) -> None:
        """What go2rtc answers when the camera is down: the video section stays, but inactive."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, AUDIO, _video(direction="inactive"))) is False

    def test_recvonly_video(self) -> None:
        """A section that only receives sends nothing to the viewer."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, AUDIO, _video(direction="recvonly"))) is False

    def test_audio_only(self) -> None:
        """An answer without a video section has no video."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, AUDIO)) is False

    def test_direction_of_the_session_applies(self) -> None:
        """A direction written before the first section is the one of the sections that have none."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION + "\na=inactive", _video(direction=None))) is False
        assert answer_has_video(_sdp(SESSION + "\na=sendonly", _video(direction=None))) is True

    def test_direction_of_the_section_wins_over_the_session(self) -> None:
        """A section with its own direction ignores the one of the session."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION + "\na=inactive", _video(direction="sendonly"))) is True

    def test_direction_of_an_audio_section_is_not_the_video_one(self) -> None:
        """An ``a=inactive`` in the audio section does not make the video inactive."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, "m=audio 9 RTP/AVP 111\na=inactive", _video(direction=None))) is True

    def test_second_video_section_counts(self) -> None:
        """One usable video section is enough."""
        # WHEN / THEN
        assert answer_has_video(_sdp(SESSION, _video(port=0), _video(direction="sendonly"))) is True

    def test_garbage_has_no_video(self) -> None:
        """A text that is not an SDP has no video."""
        # WHEN / THEN
        assert answer_has_video("") is False
        assert answer_has_video("m=video nine RTP/AVP 96") is False

    def test_real_answer_with_video(self) -> None:
        """The real answer with the camera ok has a video, with the LF of the file as with the CRLF of the wire."""
        # GIVEN
        answer = _answer("answer_video")
        assert "m=video 9 UDP/TLS/RTP/SAVPF" in answer
        # WHEN / THEN
        assert answer_has_video(answer) is True
        assert answer_has_video(answer.replace("\n", "\r\n")) is True

    def test_real_answer_without_video(self) -> None:
        """The real answer with the camera failed keeps its video section, inactive: it has no video."""
        # GIVEN
        answer = _answer("answer_no_video")
        assert "m=video 9 UDP/TLS/RTP/SAVPF" in answer
        assert "a=inactive" in answer
        # WHEN / THEN
        assert answer_has_video(answer) is False
        assert answer_has_video(answer.replace("\n", "\r\n")) is False


class TestGo2rtcClient:
    def test_client_follows_the_api(self) -> None:
        """The client can be used wherever ``Go2rtcApi`` is asked (pyright checks the assignment)."""

        # GIVEN
        async def run() -> Go2rtcApi:
            client = Go2rtcClient(BASE_URL)
            api: Go2rtcApi = client
            await api.aclose()
            return api

        # WHEN
        api = asyncio.run(run())
        # THEN
        assert isinstance(api, Go2rtcClient)

    def test_stream_never_asks_for_media(self) -> None:
        """Asking for ``video`` or ``audio`` makes go2rtc add a consumer: the question carries only the stream."""
        # GIVEN
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=_capture("streams_running"))

        # WHEN
        info = _call(handler, lambda client: client.stream())
        # THEN
        assert [(request.method, request.url.path, request.url.query) for request in requests] == [
            ("GET", "/api/streams", b"src=baby")
        ]
        assert info.video_running is True

    def test_stream_unknown_to_go2rtc_does_not_exist(self) -> None:
        """go2rtc answers 404 for a stream it does not have: it is told, not refused."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="\n")

        # WHEN
        info = _call(handler, lambda client: client.stream())
        # THEN
        assert info == StreamInfo(exists=False, video_running=False, video_bytes=0, viewers=0)

    def test_offer_posts_json_and_returns_sdp(self) -> None:
        """The offer goes as JSON to the WebRTC endpoint of the stream, and the answer is the ``sdp`` field."""
        # GIVEN
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"type": "answer", "sdp": "v=0\r\nanswer"})

        # WHEN
        answer = _call(handler, lambda client: client.offer("v=0\r\noffer", timeout_s=20.0))
        # THEN
        assert answer == "v=0\r\nanswer"
        [request] = requests
        assert (request.method, request.url.path, request.url.query) == ("POST", "/api/webrtc", b"src=baby")
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == {"type": "offer", "sdp": "v=0\r\noffer"}

    def test_offer_has_its_own_timeout(self) -> None:
        """The offer waits as long as the caller says, not as long as a question about the stream."""
        # GIVEN
        timeouts: list[object] = []

        def handler(request: httpx.Request) -> httpx.Response:
            timeouts.append(request.extensions["timeout"])
            return httpx.Response(200, json=_capture("streams_running") if request.method == "GET" else {"sdp": "x"})

        async def action(client: Go2rtcClient) -> None:
            await client.stream()
            await client.offer("v=0", timeout_s=20.0)

        # WHEN
        _call(handler, action)
        # THEN
        question, offer = timeouts
        assert question == {"connect": 1.0, "read": 1.0, "write": 1.0, "pool": 1.0}
        assert offer == {"connect": 20.0, "read": 20.0, "write": 20.0, "pool": 20.0}

    def test_set_preload_on_puts(self) -> None:
        """Turning the preload on puts video and audio for the stream."""
        # GIVEN
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200)

        # WHEN
        _call(handler, lambda client: client.set_preload(True))
        # THEN
        assert [(request.method, request.url.path, request.url.query) for request in requests] == [
            ("PUT", "/api/preload", b"src=baby&video&audio")
        ]

    def test_set_preload_off_deletes(self) -> None:
        """Turning the preload off deletes the preload of the stream."""
        # GIVEN
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200)

        # WHEN
        _call(handler, lambda client: client.set_preload(False))
        # THEN
        assert [(request.method, request.url.path, request.url.query) for request in requests] == [
            ("DELETE", "/api/preload", b"src=baby")
        ]

    def test_restart_posts_exit(self) -> None:
        """A restart asks go2rtc to exit with the code 0: systemd starts it again."""
        # GIVEN
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200)

        # WHEN
        _call(handler, lambda client: client.restart())
        # THEN
        assert [(request.method, request.url.path, request.url.query) for request in requests] == [
            ("POST", "/api/exit", b"code=0")
        ]

    def test_restart_ignores_the_cut_connection(self) -> None:
        """go2rtc exits without answering: the connection cut is the normal outcome, not an error."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")

        # WHEN / THEN
        assert _call(handler, lambda client: client.restart()) is None

    @pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadError])
    def test_restart_of_a_go2rtc_that_is_gone_succeeds(self, error: type[httpx.TransportError]) -> None:
        """A connection refused or reset: go2rtc is down or exiting, no session is left."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise error("gone")

        # WHEN / THEN
        assert _call(handler, lambda client: client.restart()) is None

    @pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.WriteTimeout])
    def test_restart_that_times_out_fails(self, error: type[httpx.TimeoutException]) -> None:
        """A go2rtc that stalls may still hold its sessions: the restart has failed."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise error("timed out")

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.restart())

    def test_restart_refused_raises(self) -> None:
        """A go2rtc that answers with an error status did not exit: the caller is told."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="path not allowed")

        # WHEN / THEN
        with pytest.raises(Go2rtcRefused) as refusal:
            _call(handler, lambda client: client.restart())
        assert refusal.value.status == 404

    def test_preloaded(self) -> None:
        """The stream is preloaded when go2rtc lists it among its preloads."""
        # GIVEN
        answers = {"on": _capture("preload_on"), "off": _capture("preload_off")}

        def handler_for(name: str) -> Callable[[httpx.Request], httpx.Response]:
            def handler(request: httpx.Request) -> httpx.Response:
                assert (request.method, request.url.path) == ("GET", "/api/preload")
                return httpx.Response(200, json=answers[name])

            return handler

        # WHEN
        on = _call(handler_for("on"), lambda client: client.preloaded())
        off = _call(handler_for("off"), lambda client: client.preloaded())
        # THEN
        assert on is True
        assert off is False

    def test_base_url_slash_is_not_doubled(self) -> None:
        """An address of go2rtc with a final slash still gives ``/api/...``."""
        # GIVEN
        urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            urls.append(str(request.url))
            return httpx.Response(200, json={})

        async def run() -> None:
            client = Go2rtcClient(f"{BASE_URL}/", transport=httpx.MockTransport(handler))
            try:
                await client.preloaded()
            finally:
                await client.aclose()

        # WHEN
        asyncio.run(run())
        # THEN
        assert urls == [f"{BASE_URL}/api/preload"]

    def test_environment_proxy_is_ignored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A proxy named in the environment never gets the calls: go2rtc is on this machine."""
        # GIVEN two listeners on the loopback, the target and the proxy of the environment, and no transport injected
        hits: list[str] = []
        body = json.dumps(_capture("streams_running")).encode()

        def serve(who: str, status: str) -> Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]:
            async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
                await reader.readuntil(b"\r\n\r\n")
                hits.append(who)
                head = f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                writer.write(f"{head}Connection: close\r\n\r\n".encode() + body)
                await writer.drain()
                writer.close()

            return handle

        async def run() -> StreamInfo:
            async with (
                await asyncio.start_server(serve("target", "200 OK"), "127.0.0.1", 0) as target,
                await asyncio.start_server(serve("proxy", "502 Bad Gateway"), "127.0.0.1", 0) as proxy,
            ):
                for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
                    monkeypatch.delenv(name, raising=False)
                proxy_url = f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
                monkeypatch.setenv("HTTP_PROXY", proxy_url)
                monkeypatch.setenv("http_proxy", proxy_url)
                client = Go2rtcClient(f"http://127.0.0.1:{target.sockets[0].getsockname()[1]}")
                try:
                    return await client.stream()
                finally:
                    await client.aclose()

        # WHEN
        info = asyncio.run(run())
        # THEN
        assert hits == ["target"]
        assert info.video_running is True

    def test_connection_error_is_unavailable(self) -> None:
        """A go2rtc that is not listening is unavailable, and the caller never sees an httpx error."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused")

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.stream())

    def test_timeout_is_unavailable(self) -> None:
        """A go2rtc that does not answer in time is unavailable."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.offer("v=0", timeout_s=0.1))

    def test_any_transport_error_is_unavailable(self) -> None:
        """A connection cut in the middle of an answer is unavailable too."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.RemoteProtocolError("Server disconnected")

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.set_preload(True))

    def test_error_status_is_refused(self) -> None:
        """An error status of go2rtc is a refusal that keeps the status and the explanation."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="streams: stream not found: baby\n")

        # WHEN / THEN
        with pytest.raises(Go2rtcRefused, match="stream not found") as error:
            _call(handler, lambda client: client.set_preload(True))
        assert error.value.status == 500

    def test_refused_offer_keeps_its_status(self) -> None:
        """A 404 on the offer (no such stream) is a refusal, not a missing stream."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="stream not found")

        # WHEN / THEN
        with pytest.raises(Go2rtcRefused) as error:
            _call(handler, lambda client: client.offer("v=0", timeout_s=1.0))
        assert error.value.status == 404

    @pytest.mark.parametrize("body", ["not json", "[]", '{"type": "answer"}', '{"sdp": 3}'])
    def test_answer_without_sdp_is_unavailable(self, body: str) -> None:
        """An answer to the offer that is not the expected JSON is not a usable go2rtc: unavailable."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=body)

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.offer("v=0", timeout_s=1.0))

    @pytest.mark.parametrize("body", ["not json", "[]"])
    def test_unreadable_stream_is_unavailable(self, body: str) -> None:
        """An answer about the stream that is not a JSON object is not a usable go2rtc: unavailable."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=body)

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.stream())

    @pytest.mark.parametrize("body", ["not json", "[]"])
    def test_unreadable_preload_is_unavailable(self, body: str) -> None:
        """An answer about the preloads that is not a JSON object is not a usable go2rtc: unavailable."""

        # GIVEN
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=body)

        # WHEN / THEN
        with pytest.raises(Go2rtcUnavailable):
            _call(handler, lambda client: client.preloaded())
