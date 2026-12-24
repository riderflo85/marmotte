import asyncio

import httpx
import pytest

from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.live.utils.live_sessions import LiveSessions


class RefusingGo2rtc(FakeGo2rtc):
    """A go2rtc that refuses to restart as long as the test says so."""

    refuses = False
    during: LiveSessions | None = None
    """Sessions that note device 2 while go2rtc restarts."""

    async def restart(self) -> None:
        await super().restart()
        if self.during is not None:
            self.during.note(2)
        if self.refuses:
            raise Go2rtcRefused(500)


def _tick(sessions: LiveSessions) -> None:
    asyncio.run(sessions.tick())


def _known(go2rtc: FakeGo2rtc) -> LiveSessions:
    """Sessions that already restarted go2rtc once: they know who has a live since then."""
    sessions = LiveSessions(go2rtc)
    sessions.cut([0])
    _tick(sessions)
    go2rtc.restarts = 0
    return sessions


class TestLiveSessions:
    def test_unknown_at_the_start_restarts(self) -> None:
        """Until its first restart, any cut restarts go2rtc: who has a live is not known."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        sessions = LiveSessions(go2rtc)
        # WHEN
        sessions.cut([1])
        _tick(sessions)
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 1

    def test_nothing_to_cut_nothing_restarts(self) -> None:
        """A round without a cut leaves go2rtc alone."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        # WHEN
        _tick(LiveSessions(go2rtc))
        # THEN
        assert go2rtc.restarts == 0

    def test_a_phone_never_noted_does_not_restart(self) -> None:
        """A device that got no answer since the last restart has no live to cut."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        sessions = _known(go2rtc)
        sessions.note(2)
        # WHEN
        sessions.cut([1])
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 0

    def test_noted_phones_restart_once(self) -> None:
        """Two devices cut together restart go2rtc once, and the restart forgets who was noted."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        sessions = _known(go2rtc)
        sessions.note(1)
        sessions.note(2)
        # WHEN
        sessions.cut([1, 2])
        _tick(sessions)
        sessions.cut([1])
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 1

    def test_a_refused_restart_is_tried_again(self) -> None:
        """A go2rtc that did not exit is asked again at the next round."""
        # GIVEN
        go2rtc = RefusingGo2rtc()
        sessions = LiveSessions(go2rtc)
        sessions.cut([1])
        go2rtc.refuses = True
        with pytest.raises(Go2rtcRefused):
            _tick(sessions)
        go2rtc.refuses = False
        # WHEN
        _tick(sessions)
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 2

    def test_a_phone_noted_during_a_restart_is_kept(self) -> None:
        """The set is emptied before the restart is awaited: an answer given meanwhile is not forgotten."""
        # GIVEN
        go2rtc = RefusingGo2rtc()
        sessions = LiveSessions(go2rtc)
        sessions.cut([1])
        go2rtc.during = sessions
        _tick(sessions)
        go2rtc.during = None
        # WHEN
        sessions.cut([2])
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 2

    def test_forget_keeps_the_asked_restart(self) -> None:
        """Without the lock, who is noted is forgotten, not the cut already asked."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        sessions = _known(go2rtc)
        sessions.note(1)
        sessions.cut([1])
        # WHEN
        sessions.forget()
        _tick(sessions)
        sessions.forget()
        sessions.cut([3])
        _tick(sessions)
        # THEN
        assert go2rtc.restarts == 2

    def test_a_restart_that_timed_out_stops_once_go2rtc_is_gone(self) -> None:
        """A restart that did happen despite the timeout is asked once more, finds go2rtc gone, and stops there."""
        # GIVEN
        outcomes = [httpx.ReadTimeout("stalled"), httpx.ConnectError("refused")]
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            raise outcomes.pop(0)

        async def rounds() -> None:
            client = Go2rtcClient("http://go2rtc.test", transport=httpx.MockTransport(handler))
            sessions = LiveSessions(client)
            sessions.cut([1])
            with pytest.raises(Go2rtcUnavailable):
                await sessions.tick()
            await sessions.tick()
            await sessions.tick()
            await client.aclose()

        # WHEN
        asyncio.run(rounds())
        # THEN
        assert calls == ["/api/exit", "/api/exit"]
