"""Test doubles of go2rtc: a stand-in for the API that the test sets and reads."""

from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.go2rtc import StreamInfo

IDLE_STREAM = StreamInfo(exists=True, video_running=False, video_bytes=0, viewers=0)
"""A stream go2rtc has and that does nothing: no source runs, nobody watches."""


class FakeGo2rtc:
    """A go2rtc that says what the test sets. It follows ``Go2rtcApi`` and behaves as go2rtc 1.9.15 does.

    The test sets ``info``, ``preload`` and ``reachable`` between two rounds, and reads ``preload_calls``. Like the real
    one, it refuses (HTTP 500) to turn off a preload that is not on.
    """

    def __init__(self, *, info: StreamInfo = IDLE_STREAM, preload: bool = True) -> None:
        self.info = info
        """What ``stream`` answers."""
        self.preload = preload
        """Whether the stream is preloaded: ``set_preload`` changes it."""
        self.reachable = True
        """Whether go2rtc answers: when false, every call is a ``Go2rtcUnavailable``."""
        self.preload_error: Exception | None = None
        """An error ``set_preload`` raises instead of changing the preload."""
        self.answer = ""
        """The SDP ``offer`` answers."""
        self.queries = 0
        """Calls to ``stream`` and ``preloaded``, the ones that cannot be reached included."""
        self.preload_calls: list[bool] = []
        """The ``on`` of every call to ``set_preload``, in order, the refused ones included."""
        self.offers: list[str] = []
        """The SDP of every offer received, in order."""
        self.closed = False
        """Whether ``aclose`` was called."""

    def _check_reachable(self) -> None:
        if not self.reachable:
            raise Go2rtcUnavailable("go2rtc does not answer")

    async def stream(self) -> StreamInfo:
        self.queries += 1
        self._check_reachable()
        return self.info

    async def preloaded(self) -> bool:
        self.queries += 1
        self._check_reachable()
        return self.preload

    async def set_preload(self, on: bool) -> None:
        self.preload_calls.append(on)
        self._check_reachable()
        if self.preload_error is not None:
            raise self.preload_error
        if not on and not self.preload:
            raise Go2rtcRefused(500, "preload not found")
        self.preload = on

    async def offer(self, sdp: str, *, timeout_s: float) -> str:
        self._check_reachable()
        self.offers.append(sdp)
        return self.answer

    async def aclose(self) -> None:
        self.closed = True
