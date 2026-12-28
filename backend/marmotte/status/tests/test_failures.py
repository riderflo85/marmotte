import pytest

from marmotte.common.enums import FailureNotice
from marmotte.status.utils import failures
from marmotte.status.utils.failures import BACK_AFTER_S
from marmotte.status.utils.failures import FAILED_AFTER_S
from marmotte.status.utils.failures import REPEAT_WINDOW_S
from marmotte.status.utils.failures import STEADY_AFTER_S
from marmotte.status.utils.failures import FailureMemory
from marmotte.status.utils.failures import next_notice
from marmotte.status.utils.failures import observe
from marmotte.status.utils.failures import warning

FOREVER_S = 10_000
"""A duration longer than any timeline played here: the failure never ends."""

PLAYED_S = 3000
"""Seconds each timeline is played for: beyond the last announcement any of them expects."""


def play(spans: list[tuple[int, int]], *, escalates: bool = True) -> list[tuple[int, str]]:
    """Play failures given as ``(start, duration)`` second by second; return the ``(second, notice)`` announced."""
    memory = FailureMemory()
    notice = FailureNotice.NONE
    announced = []
    for second in range(PLAYED_S):
        failed = any(start <= second < start + duration for start, duration in spans)
        memory = observe(memory, failed, float(second), counts=True)
        told = next_notice(memory, notice, float(second), escalates=escalates)
        if told is not None:
            notice = told
            announced.append((second, told.value))
    return announced


DETECTION_STOPS = [(0, 12), (240, 12), (480, 12), (612, FOREVER_S)]
"""A detection that stops three times for a moment, then for good."""


class TestTimelines:
    @pytest.fixture(autouse=True)
    def thirty_seconds(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The timelines are written for 30 s, so that they stay right if the measured threshold changes."""
        monkeypatch.setattr(failures, "FAILED_AFTER_S", 30.0)

    @pytest.mark.parametrize(
        ("spans", "expected"),
        [
            pytest.param([(0, 29)], [], id="29 s"),
            pytest.param([(0, 45)], [(30, "failed"), (105, "none")], id="45 s"),
            pytest.param(
                [(i * 180, 66) for i in range(10)],
                [(30, "failed"), (126, "none"), (210, "failed"), (2286, "none")],
                id="camera, 66 s every 180 s",
            ),
            pytest.param(DETECTION_STOPS, [(480, "unstable"), (642, "failed")], id="detection, then for good"),
            pytest.param([(0, 12), (240, 12)], [], id="twice"),
            pytest.param([(0, 12), (240, 12), (601, 12)], [], id="third one too late"),
            pytest.param(
                [(i * 110, 40) for i in range(11)],
                [(30, "failed"), (100, "none"), (140, "failed"), (1740, "none")],
                id="40 s every 110 s",
            ),
            pytest.param(
                [(0, 12), (240, 12), (599, 12)], [(599, "unstable"), (1211, "none")], id="third one just in time"
            ),
        ],
    )
    def test_announcements(self, spans: list[tuple[int, int]], expected: list[tuple[int, str]]) -> None:
        """Each timeline rings at these seconds, and at no other."""
        # GIVEN / WHEN
        announced = play(spans)
        # THEN
        assert announced == expected

    def test_without_escalation(self) -> None:
        """A part whose alerts still go out says « instable » once, and not « en panne » after it."""
        # GIVEN / WHEN
        announced = play(DETECTION_STOPS, escalates=False)
        # THEN
        assert announced == [(480, "unstable")]


class TestObserve:
    def test_start_and_end_of_a_failure(self) -> None:
        """A failure is dated from its first round, and the work from the first round that follows it."""
        # GIVEN
        memory = observe(FailureMemory(), True, 10.0, counts=True)
        # WHEN
        still = observe(memory, True, 11.0, counts=True)
        back = observe(observe(still, False, 12.0, counts=True), False, 13.0, counts=True)
        # THEN
        assert still == FailureMemory(failures=(10.0,), failed_since_s=10.0)
        assert back == FailureMemory(failures=(10.0,), working_since_s=12.0)

    @pytest.mark.parametrize(
        ("start_s", "kept"),
        [(REPEAT_WINDOW_S - 1, (0.0, REPEAT_WINDOW_S - 1)), (REPEAT_WINDOW_S, (REPEAT_WINDOW_S,))],
    )
    def test_old_failures_leave_when_one_starts(self, start_s: float, kept: tuple[float, ...]) -> None:
        """A failure that started a whole window before the new one is forgotten."""
        # GIVEN
        memory = FailureMemory(failures=(0.0,), working_since_s=5.0)
        # WHEN
        memory = observe(memory, True, start_s, counts=True)
        # THEN
        assert memory.failures == kept

    def test_uncounted_start_still_forgets_old_failures(self) -> None:
        """A failure that does not count still drops the old ones when it starts."""
        # GIVEN
        memory = FailureMemory(failures=(0.0, 300.0), working_since_s=310.0)
        # WHEN
        memory = observe(memory, True, 700.0, counts=False)
        # THEN
        assert memory.failures == (300.0,)

    def test_old_failures_stay_when_the_part_returns(self) -> None:
        """Nothing is forgotten between two failures, even once a window old."""
        # GIVEN
        memory = FailureMemory(failures=(0.0, 500.0), failed_since_s=500.0)
        # WHEN
        memory = observe(memory, False, 620.0, counts=True)
        # THEN
        assert memory.failures == (0.0, 500.0)

    def test_uncounted_failures_do_not_repeat(self) -> None:
        """Failures that do not count never make a part unstable."""
        # GIVEN
        memory = FailureMemory()
        # WHEN
        for start_s in (0.0, 20.0, 40.0):
            memory = observe(memory, True, start_s, counts=False)
            memory = observe(memory, False, start_s + 10.0, counts=False)
        # THEN
        assert memory.failures == ()
        assert warning(memory, 50.0) == FailureNotice.NONE


class TestWarning:
    @pytest.mark.parametrize(
        ("now_s", "expected"),
        [(FAILED_AFTER_S - 1, FailureNotice.NONE), (FAILED_AFTER_S, FailureNotice.FAILED)],
    )
    def test_failed_once_it_lasts(self, now_s: float, expected: FailureNotice) -> None:
        """A failure is shown as such once it has lasted, not one second before."""
        # GIVEN
        memory = observe(FailureMemory(), True, 0.0, counts=True)
        # WHEN / THEN
        assert warning(memory, now_s) == expected

    @pytest.mark.parametrize(
        ("now_s", "expected"),
        [(REPEAT_WINDOW_S - 1, FailureNotice.UNSTABLE), (REPEAT_WINDOW_S, FailureNotice.NONE)],
    )
    def test_warning_lasts_between_two_failures(self, now_s: float, expected: FailureNotice) -> None:
        """A part that works again stays unstable until the first of its three failures is a window old."""
        # GIVEN
        memory = FailureMemory(failures=(0.0, 100.0, 200.0), working_since_s=210.0)
        # WHEN / THEN
        assert warning(memory, now_s) == expected

    def test_lasting_comes_before_repeating(self) -> None:
        """A part that is both unstable and failed for long is told « en panne »."""
        # GIVEN
        memory = FailureMemory(failures=(0.0, 100.0, 200.0), failed_since_s=200.0)
        now_s = 200.0 + FAILED_AFTER_S
        # WHEN / THEN
        assert warning(memory, now_s) == FailureNotice.FAILED
        assert next_notice(memory, FailureNotice.NONE, now_s, escalates=False) == FailureNotice.FAILED


class TestNextNotice:
    @pytest.mark.parametrize(
        ("notice", "after_s", "expected"),
        [
            (FailureNotice.FAILED, BACK_AFTER_S - 1, None),
            (FailureNotice.FAILED, BACK_AFTER_S, FailureNotice.NONE),
            (FailureNotice.UNSTABLE, STEADY_AFTER_S - 1, None),
            (FailureNotice.UNSTABLE, STEADY_AFTER_S, FailureNotice.NONE),
        ],
    )
    def test_announced_before_a_restart_of_the_web(
        self, notice: FailureNotice, after_s: float, expected: FailureNotice | None
    ) -> None:
        """With an empty memory, the return of what was announced before the restart is still told."""
        # GIVEN
        memory = observe(FailureMemory(), False, 100.0, counts=True)
        # WHEN / THEN
        assert next_notice(memory, notice, 100.0 + after_s, escalates=True) == expected

    def test_unstable_is_only_announced_during_a_failure(self) -> None:
        """Three recent failures of a part that works again announce nothing."""
        # GIVEN
        memory = FailureMemory(failures=(0.0, 100.0, 200.0), working_since_s=210.0)
        # WHEN / THEN
        assert next_notice(memory, FailureNotice.NONE, 220.0, escalates=True) is None
