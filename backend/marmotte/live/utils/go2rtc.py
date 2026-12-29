"""Asynchronous client of the HTTP API of go2rtc, and readers of its answers.

go2rtc relays the image and the sound of the baby (the stream ``baby``) to the phones. Marmotte asks it four things
through this API: how the stream is doing (``GET /api/streams``), whether the stream is preloaded (``/api/preload``),
the WebRTC answer to the offer of a phone (``POST /api/webrtc``), and to restart (``POST /api/exit``). Only coroutines
call it, never a synchronous view nor a round of the web loop: the camera watcher (state, preload and restart), the
relay view (offer), the name watcher and the live cutter (restart). It does not need Django.
"""

from dataclasses import dataclass
from typing import Any
from typing import Protocol

import httpx

STREAM_NAME = "baby"
"""Name of the go2rtc stream that holds the camera and the microphone."""

GO2RTC_TIMEOUT_S = 1.0
"""Seconds go2rtc gets to answer a question about the stream or the preload (an offer has its own, longer one)."""

PRELOAD_CONSUMER = "preload"
"""``format_name`` of the consumer that go2rtc adds to the stream for its preload: it is not a viewer."""

EXCERPT_LENGTH = 200
"""Characters of the body of an error answer kept in the message of ``Go2rtcRefused``."""


# The callers read these two as outcomes ("unavailable", "refused"), not as errors named like exceptions.
class Go2rtcUnavailable(Exception):  # noqa: N818
    """go2rtc cannot be used: it does not listen, does not answer in time, or does not speak the expected JSON."""


class Go2rtcRefused(Exception):  # noqa: N818
    """go2rtc answered with an HTTP error status (400 and above)."""

    status: int
    """The HTTP status of the answer."""

    def __init__(self, status: int, detail: str = "") -> None:
        super().__init__(f"go2rtc answered HTTP {status}: {detail}" if detail else f"go2rtc answered HTTP {status}")
        self.status = status


@dataclass(frozen=True)
class StreamInfo:
    """What go2rtc says about the stream, reduced to what the camera watcher needs."""

    exists: bool
    """Whether go2rtc has the stream at all (it answers 404 for an unknown one)."""

    video_running: bool
    """Whether the video source runs: go2rtc lists it with what it received. A source that has not started, or that
    go2rtc stopped for lack of consumers, is listed with its address only."""

    video_bytes: int
    """Bytes received so far from the video source (0 when it does not run). The counter of a source that stopped
    stays frozen: it is the watcher that notices it does not grow. A new source starts again from a small value."""

    viewers: int
    """Consumers of the stream other than the preload whose connection is up: the phones that watch. A session that
    never connected (see ``parse_stream``) is not one."""


ABSENT_STREAM = StreamInfo(exists=False, video_running=False, video_bytes=0, viewers=0)
"""What ``parse_stream`` gives for a stream go2rtc does not have."""


def _entries(value: object) -> list[dict[str, Any]]:
    """Return the objects of the JSON list ``value``: go2rtc writes ``null`` for a list that was never filled."""
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _is_video_producer(producer: dict[str, Any]) -> bool:
    """Whether ``producer`` runs and brings a video track.

    go2rtc lists a producer that runs with the media it receives (``"video, recvonly, H264"``), and one that does not
    run with its ``url`` only. The address cannot tell the video producer from the audio one: go2rtc also runs the
    ``ffmpeg:`` source of the microphone as an ``exec:`` one.
    """
    medias = producer.get("medias")
    return isinstance(medias, list) and any(isinstance(media, str) and media.startswith("video") for media in medias)


def _is_viewer(consumer: dict[str, Any]) -> bool:
    """Whether ``consumer`` is a phone that watches: not the preload, and a connection that is up (``remote_addr``)."""
    remote_addr = consumer.get("remote_addr")
    return consumer.get("format_name") != PRELOAD_CONSUMER and isinstance(remote_addr, str) and bool(remote_addr)


def parse_stream(data: object) -> StreamInfo:
    """Read the answer of ``GET /api/streams?src=baby`` (the decoded JSON).

    Anything that does not describe a stream (go2rtc answers 404 and no JSON for an unknown one) is a stream that does
    not exist. The preload is a consumer of the stream, not a viewer, and neither is a session that never connected:
    go2rtc lists a WebRTC session from the moment it answers the offer, and keeps it, for about 30 s, until its ICE
    times out, even if the phone abandoned it (the live of the test page closes its first attempt, the one without
    video, before the browser ever connects it). Such a session has no ``remote_addr``, which go2rtc writes as soon as
    its ICE is up, over UDP as over TCP (checked on go2rtc 1.9.15).
    """
    if not isinstance(data, dict) or "producers" not in data:
        return ABSENT_STREAM
    video = next((producer for producer in _entries(data["producers"]) if _is_video_producer(producer)), None)
    bytes_received = video.get("bytes_recv") if video is not None else None
    consumers = _entries(data.get("consumers"))
    viewers = [consumer for consumer in consumers if _is_viewer(consumer)]
    return StreamInfo(
        exists=True,
        video_running=video is not None,
        video_bytes=bytes_received if isinstance(bytes_received, int) else 0,
        viewers=len(viewers),
    )


SEND_DIRECTIONS = frozenset({"a=sendonly", "a=sendrecv"})
"""The direction attributes of an SDP section in which go2rtc sends its media to the phone."""

DIRECTIONS = SEND_DIRECTIONS | {"a=recvonly", "a=inactive"}
"""Every direction attribute of an SDP."""

DEFAULT_DIRECTION = "a=sendrecv"
"""The direction of an SDP section when neither the section nor the session says one."""


def _sends_video(section: list[str], session_direction: str) -> bool:
    """Whether the SDP ``section`` (its ``m=`` line, then its attributes) is a video that go2rtc sends."""
    fields = section[0][2:].split()
    if len(fields) < 2 or fields[0] != "video":
        return False
    try:
        port = int(fields[1].split("/")[0])
    except ValueError:
        return False
    direction = next((line for line in section[1:] if line in DIRECTIONS), session_direction)
    return port != 0 and direction in SEND_DIRECTIONS


def answer_has_video(sdp: str) -> bool:
    """Whether the WebRTC answer ``sdp`` brings a video to the phone.

    That is a ``m=video`` section with a port other than 0 (0 refuses the section) and a direction in which go2rtc
    sends, ``sendonly`` or ``sendrecv``. A section without a direction attribute takes the one of the session, and
    ``sendrecv`` without that. With the camera down, go2rtc keeps the video section but answers it ``a=inactive``.
    """
    session_direction = DEFAULT_DIRECTION
    sections: list[list[str]] = []
    for line in sdp.splitlines():
        if line.startswith("m="):
            sections.append([line])
        elif sections:
            sections[-1].append(line)
        elif line in DIRECTIONS:
            session_direction = line
    return any(_sends_video(section, session_direction) for section in sections)


class Go2rtcApi(Protocol):
    """What the camera watcher and the relay need from go2rtc: ``Go2rtcClient``, or a stand-in in the tests."""

    async def stream(self) -> StreamInfo:
        """Return how the stream is doing."""
        ...

    async def preloaded(self) -> bool:
        """Return whether the stream is preloaded, that is whether go2rtc keeps the camera on without a viewer."""
        ...

    async def set_preload(self, on: bool) -> None:
        """Turn the preload of the stream on (video and audio) or off.

        Not idempotent: in go2rtc 1.9.15, turning it off when it is not on is refused (HTTP 500, ``preload not found``),
        and turning it on can be refused (HTTP 500) after go2rtc applied it, when it cannot write its configuration
        file. Both are a ``Go2rtcRefused``. Turning it on when it is already on drops the consumer of the previous
        preload (1.9.15), which stops the camera when nobody else takes the video.
        """
        ...

    async def offer(self, sdp: str, *, timeout_s: float) -> str:
        """Send the WebRTC offer ``sdp`` of a phone and return the answer, waiting at most ``timeout_s`` seconds."""
        ...

    async def restart(self) -> None:
        """Ask go2rtc to exit so that systemd starts it again, which opens its sockets on the addresses of the moment.

        go2rtc exits without answering: a connection cut is the normal outcome and does not come out, nor does a
        go2rtc that is down. A ``Go2rtcRefused`` (go2rtc did not exit) does, and so does a ``Go2rtcUnavailable`` for
        a timeout (it may not have).
        """
        ...

    async def aclose(self) -> None:
        """Close the connections to go2rtc."""
        ...


class Go2rtcClient:
    """The client of the HTTP API of go2rtc. It follows ``Go2rtcApi``.

    A failure to talk to go2rtc is a ``Go2rtcUnavailable``, an error status a ``Go2rtcRefused``: no ``httpx`` error
    comes out. The connections are kept open between calls and belong to the event loop of the first call: use a client
    in one loop only, and close it with ``aclose``.
    """

    def __init__(
        self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = GO2RTC_TIMEOUT_S
    ) -> None:
        """Prepare a client of go2rtc at ``base_url``; ``transport`` replaces the network (tests)."""
        # trust_env=False: HTTP_PROXY and the like would send the calls, and the SDP of the offers with the addresses
        # of the home network, to a proxy instead of the go2rtc on this machine.
        self._client = httpx.AsyncClient(base_url=base_url, transport=transport, timeout=timeout_s, trust_env=False)

    async def stream(self) -> StreamInfo:
        """Return how the stream is doing; a stream go2rtc does not have is not an error (``exists`` is false).

        The question never carries ``video`` or ``audio``: go2rtc would then add a consumer to the stream, which
        starts the camera.
        """
        try:
            response = await self._send("GET", f"/api/streams?src={STREAM_NAME}")
        except Go2rtcRefused as error:
            if error.status == httpx.codes.NOT_FOUND:
                return ABSENT_STREAM
            raise
        return parse_stream(self._json_object(response))

    async def preloaded(self) -> bool:
        """Return whether go2rtc lists the stream among its preloads."""
        response = await self._send("GET", "/api/preload")
        return STREAM_NAME in self._json_object(response)

    async def set_preload(self, on: bool) -> None:
        """Turn the preload on (``PUT``, video and audio) or off (``DELETE``).

        go2rtc starts the sources at once when the preload is put. A ``PUT`` on a preload already on is not a harmless
        restart of the source (see ``Go2rtcApi.set_preload``).
        """
        if on:
            await self._send("PUT", f"/api/preload?src={STREAM_NAME}&video&audio")
        else:
            await self._send("DELETE", f"/api/preload?src={STREAM_NAME}")

    async def offer(self, sdp: str, *, timeout_s: float) -> str:
        """Send the WebRTC offer ``sdp`` of a phone and return the SDP of the answer.

        go2rtc starts the camera if it is off, so the answer takes longer than a question about the stream: the caller
        chooses how long it waits. A body that is not the JSON with an ``sdp`` text is a ``Go2rtcUnavailable``.
        """
        response = await self._send(
            "POST", f"/api/webrtc?src={STREAM_NAME}", json={"type": "offer", "sdp": sdp}, timeout_s=timeout_s
        )
        answer = self._json_object(response).get("sdp")
        if not isinstance(answer, str):
            raise Go2rtcUnavailable("go2rtc answered the offer without an sdp")
        return answer

    async def restart(self) -> None:
        """Ask go2rtc to exit (``POST /api/exit``, code 0): it does not answer, systemd starts it again.

        A connection refused (go2rtc is down, no session is left) or cut (it exits) is a success. A timeout is not: a
        go2rtc that stalls may still hold its sessions.
        """
        try:
            await self._send("POST", "/api/exit?code=0")
        except Go2rtcUnavailable as error:
            if isinstance(error.__cause__, httpx.TimeoutException):
                raise

    async def aclose(self) -> None:
        """Close the connections to go2rtc."""
        await self._client.aclose()

    async def _send(
        self, method: str, url: str, *, json: object = None, timeout_s: float | None = None
    ) -> httpx.Response:
        """Send a request and return the answer, or raise ``Go2rtcUnavailable`` or ``Go2rtcRefused``."""
        timeout = httpx.USE_CLIENT_DEFAULT if timeout_s is None else timeout_s
        try:
            response = await self._client.request(method, url, json=json, timeout=timeout)
        except httpx.HTTPError as error:
            raise Go2rtcUnavailable(f"go2rtc did not answer {method} {url}: {error!r}") from error
        if response.is_error:
            raise Go2rtcRefused(response.status_code, response.text.strip()[:EXCERPT_LENGTH])
        return response

    @staticmethod
    def _json_object(response: httpx.Response) -> dict[str, Any]:
        """Return the JSON object in the body of ``response``, or raise ``Go2rtcUnavailable``."""
        try:
            data = response.json()
        except ValueError as error:
            raise Go2rtcUnavailable("go2rtc answered something that is not JSON") from error
        if not isinstance(data, dict):
            raise Go2rtcUnavailable("go2rtc answered JSON that is not an object")
        return data
