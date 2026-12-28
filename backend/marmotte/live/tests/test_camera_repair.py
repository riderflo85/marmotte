"""The relaunch of go2rtc: when it is due, and how it is done."""

import asyncio
import logging
from collections.abc import Callable

import pytest

from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_repair import IMAGE_STEADY_S
from marmotte.live.utils.camera_repair import NO_VIEWER_S
from marmotte.live.utils.camera_repair import RELAUNCH_AFTER_S
from marmotte.live.utils.camera_repair import RELAUNCH_WAITS_S
from marmotte.live.utils.camera_repair import RelaunchPlan
from marmotte.live.utils.camera_repair import make_relaunch
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable

REPAIR_LOGGER = "marmotte.live.utils.camera_repair"
"""The logger of the relaunch, whose lines the tests read."""


def _run(plan: RelaunchPlan, start: int, end: int, *, failed: bool = True, viewers: int | None = 1) -> list[int]:
    """Ask ``plan`` once a second from ``start`` to ``end`` excluded; return when a relaunch was due."""
    return [now for now in range(start, end) if plan.due(now, failed=failed, viewers=viewers)]


def _watched(plan: RelaunchPlan, end: int, viewers_of: Callable[[int, list[int]], int | None]) -> list[int]:
    """Ask ``plan`` once a second about a failed camera, with the viewers that ``viewers_of`` says."""
    done: list[int] = []
    for now in range(end):
        if plan.due(now, failed=True, viewers=viewers_of(now, done)):
            done.append(now)
    return done


class TestRelaunchPlan:
    def test_values_of_the_design(self) -> None:
        """The timings are the ones of the design."""
        # THEN
        assert (RELAUNCH_AFTER_S, RELAUNCH_WAITS_S) == (10.0, (120.0, 600.0, 1800.0))
        assert (IMAGE_STEADY_S, NO_VIEWER_S) == (600.0, 120.0)

    def test_unplugged_camera_for_an_hour(self) -> None:
        """The live stays open and each relaunch cuts the viewers 5 s: four relaunches in an hour."""
        # GIVEN
        plan = RelaunchPlan()
        # WHEN
        done = _watched(plan, 3600, lambda now, done: 0 if done and now - done[-1] <= 5 else 1)
        # THEN
        assert done == [10, 130, 730, 2530]

    def test_the_last_wait_repeats(self) -> None:
        """After the third relaunch, every 30 minutes."""
        # WHEN
        done = _run(RelaunchPlan(), 0, 7000)
        # THEN
        assert done == [10, 130, 730, 2530, 4330, 6130]

    def test_nobody_watches(self) -> None:
        """A failed camera nobody looks at is never relaunched."""
        # WHEN / THEN
        assert _run(RelaunchPlan(), 0, 4000, viewers=0) == []

    def test_a_camera_that_works_is_left_alone(self) -> None:
        """Watched and not failed: nothing."""
        # WHEN / THEN
        assert _run(RelaunchPlan(), 0, 4000, failed=False) == []

    def test_a_parent_arrives_on_a_failed_camera(self) -> None:
        """The failure counts from the arrival of the parent: 10 s."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 100, viewers=0)
        # WHEN / THEN
        assert _run(plan, 100, 130) == [110]

    def test_a_parent_who_comes_back_waits_ten_seconds_too(self) -> None:
        """The wait of the rank is over, the failure with a viewer starts again."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 100)
        _run(plan, 100, 135, viewers=0)
        # WHEN / THEN
        assert _run(plan, 135, 160) == [145]

    def test_an_image_in_between_starts_the_ten_seconds_again(self) -> None:
        """The 10 s of failure are without a break."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 8)
        _run(plan, 8, 9, failed=False)
        # WHEN / THEN
        assert _run(plan, 9, 30) == [19]

    def test_never_before_ten_seconds_of_failure(self) -> None:
        """A new failure long after the last relaunch still lasts 10 s first."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 20)
        _run(plan, 20, 200, failed=False)
        # WHEN / THEN
        assert _run(plan, 200, 230) == [210]

    def test_image_back_for_three_minutes_keeps_the_rank(self) -> None:
        """Three minutes of image are not a repair: the waits go on growing."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 20)
        _run(plan, 20, 200, failed=False)
        # WHEN / THEN
        assert _run(plan, 200, 900) == [210, 810]

    @pytest.mark.parametrize(("steady_s", "expected"), [(600, [1010]), (601, [1010, 1130])])
    def test_steady_image_forgets(self, steady_s: int, expected: list[int]) -> None:
        """Ten minutes without failure, not one second less, and the next relaunches start from the first rank."""
        # GIVEN: two relaunches done, at 10 and 130
        plan = RelaunchPlan()
        _run(plan, 0, 140)
        _run(plan, 1000 - steady_s, 1000, failed=False)
        # WHEN / THEN
        assert _run(plan, 1000, 1200) == expected

    @pytest.mark.parametrize(("alone_s", "expected"), [(120, [1010]), (121, [1010, 1130])])
    def test_nobody_for_two_minutes_forgets(self, alone_s: int, expected: list[int]) -> None:
        """Two minutes without any viewer, not one second less, and the rank starts again."""
        # GIVEN: two relaunches done, at 10 and 130
        plan = RelaunchPlan()
        _run(plan, 0, 140)
        _run(plan, 1000 - alone_s, 1000, viewers=0)
        # WHEN / THEN
        assert _run(plan, 1000, 1200) == expected

    def test_a_viewer_in_between_starts_the_two_minutes_again(self) -> None:
        """The two minutes without a viewer are without a break."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 140)
        _run(plan, 800, 880, viewers=0)
        _run(plan, 880, 881)
        _run(plan, 881, 961, viewers=0)
        # WHEN / THEN
        assert _run(plan, 1000, 1200) == [1010]

    def test_silent_go2rtc_on_demand(self) -> None:
        """go2rtc that does not answer cannot say who watches: the camera on demand is relaunched all the same."""
        # WHEN / THEN
        assert _run(RelaunchPlan(), 0, 3600, viewers=None) == [10, 130, 730, 2530]

    def test_silence_does_not_break_the_count(self) -> None:
        """A viewer, then no answer: one failure."""
        # GIVEN
        plan = RelaunchPlan()
        _run(plan, 0, 5)
        # WHEN / THEN
        assert _run(plan, 5, 30, viewers=None) == [10]

    def test_silence_starts_the_two_minutes_again(self) -> None:
        """One round without answer between 100 s and 100 s without viewer: two minutes were never observed."""
        # GIVEN: two relaunches done, at 10 and 130
        plan = RelaunchPlan()
        _run(plan, 0, 140)
        _run(plan, 800, 900, viewers=0)
        _run(plan, 900, 901, viewers=None)
        _run(plan, 901, 1000, viewers=0)
        # WHEN / THEN
        assert _run(plan, 1000, 1200) == [1010]

    def test_a_parent_back_after_two_minutes_without_viewer_waits_ten_seconds(self) -> None:
        """The waits started again: the 600 s of the third relaunch are not waited."""
        # GIVEN: two relaunches done, at 10 and 130, then nobody for 121 s
        plan = RelaunchPlan()
        _run(plan, 0, 140)
        _run(plan, 140, 262, viewers=0)
        # WHEN / THEN
        assert _run(plan, 262, 300) == [272]

    def test_a_go2rtc_back_for_one_round_keeps_the_waits(self) -> None:
        """go2rtc restarted answers ``viewers=0`` for a moment then goes silent: the waits still grow."""
        # GIVEN: nobody for 200 s, then a silent go2rtc
        plan = RelaunchPlan()
        _run(plan, 0, 200, viewers=0)
        done: list[int] = []
        # WHEN
        for now in range(200, 3000):
            if plan.due(now, failed=True, viewers=0 if done and now == done[-1] + 1 else None):
                done.append(now)
        # THEN
        assert done == [210, 330, 930, 2730]

    def test_silence_forgets_nothing(self) -> None:
        """A short time without viewer, then silence: however long, it is not two minutes without viewer."""
        # GIVEN: two relaunches done, at 10 and 130, then nobody for 30 s only
        plan = RelaunchPlan()
        _run(plan, 0, 131)
        _run(plan, 131, 161, viewers=0)
        # WHEN / THEN
        assert _run(plan, 161, 1000, viewers=None) == [730]


class Restarts:
    """The restart of the service by systemd, counted."""

    def __init__(self) -> None:
        self.count = 0

    async def __call__(self) -> None:
        self.count += 1


class TestMakeRelaunch:
    def _relaunch(
        self, go2rtc: FakeGo2rtc, answers: bool, caplog: pytest.LogCaptureFixture, *, simulation: bool = False
    ) -> int:
        """Relaunch once and return how many times systemd was asked."""
        service = Restarts()
        caplog.set_level(logging.INFO, logger=REPAIR_LOGGER)
        asyncio.run(make_relaunch(go2rtc, service, simulation=simulation)(answers))
        return service.count

    def test_go2rtc_that_answers_is_asked_to_exit(self, caplog: pytest.LogCaptureFixture) -> None:
        """The API of go2rtc is enough: systemd is not asked."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        # WHEN
        service = self._relaunch(go2rtc, True, caplog)
        # THEN
        assert (go2rtc.restarts, service) == (1, 0)
        assert [record.levelno for record in caplog.records] == [logging.WARNING]
        assert "API" in caplog.records[0].getMessage()

    @pytest.mark.parametrize(
        "error", [Go2rtcRefused(403, "forbidden"), Go2rtcUnavailable("go2rtc did not answer in time")]
    )
    def test_an_api_that_fails_leaves_it_to_systemd(self, error: Exception, caplog: pytest.LogCaptureFixture) -> None:
        """go2rtc that refuses or does not answer in time is restarted by systemd."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        go2rtc.restart_error = error
        # WHEN
        service = self._relaunch(go2rtc, True, caplog)
        # THEN
        assert (go2rtc.restarts, service) == (1, 1)
        assert [record.levelno for record in caplog.records] == [logging.WARNING]
        assert "systemctl" in caplog.records[0].getMessage()
        assert str(error) in caplog.records[0].getMessage()

    def test_silent_go2rtc_goes_to_systemd_at_once(self, caplog: pytest.LogCaptureFixture) -> None:
        """A go2rtc that does not answer is not asked anything."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        # WHEN
        service = self._relaunch(go2rtc, False, caplog)
        # THEN
        assert (go2rtc.restarts, service) == (0, 1)
        assert [record.levelno for record in caplog.records] == [logging.WARNING]
        assert "systemctl" in caplog.records[0].getMessage()

    @pytest.mark.parametrize("answers", [True, False])
    def test_simulation_only_logs(self, answers: bool, caplog: pytest.LogCaptureFixture) -> None:
        """On the PC nothing would start go2rtc again: one line, no call."""
        # GIVEN
        go2rtc = FakeGo2rtc()
        # WHEN
        service = self._relaunch(go2rtc, answers, caplog, simulation=True)
        # THEN
        assert (go2rtc.restarts, service) == (0, 0)
        assert [record.levelno for record in caplog.records] == [logging.INFO]
