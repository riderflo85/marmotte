import logging

import pytest

from marmotte.base.tests.log_lines import log_lines
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicTestState
from marmotte.common.enums import RefusalCode
from marmotte.common.live_status import LiveStatus
from marmotte.status.utils.mic_test import MIC_TEST_DURATION_S
from marmotte.status.utils.mic_test import MIC_TEST_MARGIN_DB
from marmotte.status.utils.mic_test import MicTester

LOGGER = "marmotte.status"
"""The logger the tester writes to, and the ones below it."""
BOOT_ID = "a" * 32
FLOOR_DB = -60.0
PID = 1234


def _boot(uptime_s: float, boot_id: str = BOOT_ID) -> BootReading:
    """The boot clock at ``uptime_s`` seconds."""
    return BootReading(boot_id=boot_id, uptime_s=uptime_s)


def _live(
    uptime_s: float,
    recent: tuple[tuple[float, float], ...] = (),
    level_db: float = -60.0,
    floor_db: float = FLOOR_DB,
    pid: int = PID,
    listening_s: float = 600.0,
) -> LiveStatus:
    """A live status written at ``uptime_s`` by a detection that has been listening for ``listening_s``."""
    return LiveStatus(
        pid=pid,
        boot_id=BOOT_ID,
        uptime_s=uptime_s,
        listening_s=listening_s,
        level_db=level_db,
        floor_db=floor_db,
        mic_silent=False,
        recent=recent,
    )


def _started(start_s: float = 100.0) -> MicTester:
    """A tester whose test started at ``start_s``, on a floor of ``FLOOR_DB``."""
    tester = MicTester()
    tester.start(_live(start_s), _boot(start_s))
    return tester


class TestMicTester:
    def test_loud_sound_passes(self) -> None:
        """A hop 12 dB above the floor of the start, inside the window, passes the test."""
        # GIVEN
        tester = _started()
        live = _live(105.0, recent=((101.0, -60.0), (102.0, FLOOR_DB + MIC_TEST_MARGIN_DB + 1.0), (103.0, -58.0)))
        # WHEN
        result = tester.tick(live, _boot(105.0))
        # THEN
        assert result is MicTestState.PASSED
        assert tester.state is MicTestState.PASSED

    def test_exactly_the_margin_passes(self) -> None:
        """A hop exactly at the margin above the floor is enough."""
        # GIVEN
        tester = _started()
        live = _live(105.0, recent=((102.0, FLOOR_DB + MIC_TEST_MARGIN_DB),))
        # WHEN / THEN
        assert tester.tick(live, _boot(105.0)) is MicTestState.PASSED

    def test_quiet_room_fails(self) -> None:
        """Hops a few dB above the floor, never 12, fail the test."""
        # GIVEN
        tester = _started()
        live = _live(105.0, recent=tuple((100.0 + index, -55.0) for index in range(1, 6)))
        # WHEN
        result = tester.tick(live, _boot(105.0))
        # THEN
        assert result is MicTestState.FAILED
        assert tester.state is MicTestState.FAILED

    def test_loud_hops_outside_the_window_are_ignored(self) -> None:
        """A loud hop before the start or after the end of the window does not count."""
        # GIVEN
        tester = _started()
        live = _live(106.0, recent=((99.0, -20.0), (105.5, -20.0), (102.0, -55.0)))
        # WHEN / THEN
        assert tester.tick(live, _boot(106.0)) is MicTestState.FAILED

    def test_loud_hop_seen_by_an_early_tick_still_passes_after_it_left_the_history(self) -> None:
        """A hop of the first moments of the window counts even if the history (6 s) no longer holds it at the end."""
        # GIVEN
        tester = _started()
        loud_db = FLOOR_DB + MIC_TEST_MARGIN_DB + 3.0
        # WHEN
        # An early tick sees the clap at 100.3 s; the judgement comes late (106.5 s): the history starts at 100.6 s.
        early = tester.tick(_live(101.0, recent=((100.3, loud_db), (101.0, -55.0))), _boot(101.0))
        late = tester.tick(_live(106.5, recent=tuple((100.6 + index, -55.0) for index in range(6))), _boot(106.5))
        # THEN
        assert early is None
        assert late is MicTestState.PASSED

    def test_loud_hops_outside_the_window_seen_by_early_ticks_are_ignored(self) -> None:
        """A loud hop before the start, or after the end, that an earlier tick saw does not make the test pass."""
        # GIVEN
        tester = _started()
        # WHEN
        # A hop just before the start is still in the history of the first tick. The second tick reads the boot clock
        # just before the end of the window and a file written just after it, with a loud hop after the end.
        tester.tick(_live(100.5, recent=((99.0, -20.0), (100.5, -55.0))), _boot(100.5))
        tester.tick(_live(105.2, recent=((105.1, -20.0), (105.2, -55.0))), _boot(104.99))
        result = tester.tick(_live(105.5, recent=((105.3, -55.0), (105.5, -55.0))), _boot(105.5))
        # THEN
        assert result is MicTestState.FAILED

    def test_loudest_hop_of_a_test_is_forgotten_by_the_next_one(self) -> None:
        """The loudest hop is the one of the running test: a new test starts from nothing."""
        # GIVEN
        tester = _started()
        assert tester.tick(_live(105.0, recent=((102.0, -20.0),)), _boot(105.0)) is MicTestState.PASSED
        tester.start(_live(200.0), _boot(200.0))
        # WHEN
        result = tester.tick(_live(205.0, recent=((202.0, -55.0),)), _boot(205.0))
        # THEN
        assert result is MicTestState.FAILED

    def test_hops_of_a_restarted_detection_are_not_remembered(self) -> None:
        """A loud file from another detection process ends the test as unavailable and is not judged."""
        # GIVEN
        tester = _started()
        # WHEN
        result = tester.tick(_live(102.0, recent=((102.0, -20.0),), pid=PID + 1), _boot(102.0))
        # THEN
        assert result is MicTestState.UNAVAILABLE
        assert tester.tick(_live(105.0, recent=((104.0, -55.0),)), _boot(105.0)) is None
        assert tester.state is MicTestState.UNAVAILABLE

    def test_floor_is_the_one_of_the_start(self) -> None:
        """The margin is measured on the floor read at the start, not on the one of the last file."""
        # GIVEN
        tester = _started()
        live = _live(105.0, recent=((102.0, -45.0),), floor_db=-30.0)
        # WHEN / THEN
        assert tester.tick(live, _boot(105.0)) is MicTestState.PASSED

    def test_result_only_after_five_seconds(self) -> None:
        """Before the end of the window there is no result; at the end there is one."""
        # GIVEN
        tester = _started()
        # WHEN
        early = tester.tick(_live(104.9, recent=((102.0, -20.0),)), _boot(100.0 + MIC_TEST_DURATION_S - 0.1))
        # THEN
        assert early is None
        assert tester.state is MicTestState.RUNNING
        # WHEN
        late = tester.tick(_live(105.0, recent=((102.0, -20.0),)), _boot(100.0 + MIC_TEST_DURATION_S))
        # THEN
        assert late is MicTestState.PASSED

    def test_file_that_stops_before_the_end_waits_then_is_unavailable(self) -> None:
        """A file that does not reach the end of the window is not judged: the dead detection gives unavailable."""
        # GIVEN
        tester = _started()
        quiet_file = _live(103.0, recent=((101.0, -55.0), (102.0, -55.0), (103.0, -55.0)))
        # WHEN
        waiting = tester.tick(quiet_file, _boot(105.0))
        # THEN
        assert waiting is None
        assert tester.state is MicTestState.RUNNING
        assert tester.remaining_s(_boot(105.0)) == 0.0
        # WHEN the file turns stale and the caller's freshness filter gives None
        result = tester.tick(None, _boot(106.5))
        # THEN
        assert result is MicTestState.UNAVAILABLE
        assert tester.state is MicTestState.UNAVAILABLE

    def test_loud_hop_written_after_the_end_still_passes(self) -> None:
        """The last hops of the window may reach the file after the end: the test waits for them."""
        # GIVEN
        tester = _started()
        old_file = _live(104.8, recent=((102.0, -55.0), (104.5, -55.0)))
        newer_file = _live(105.3, recent=((104.5, -55.0), (104.9, FLOOR_DB + MIC_TEST_MARGIN_DB + 5.0), (105.3, -55.0)))
        # WHEN
        waiting = tester.tick(old_file, _boot(105.0))
        # THEN
        assert waiting is None
        assert tester.state is MicTestState.RUNNING
        # WHEN
        result = tester.tick(newer_file, _boot(105.3))
        # THEN
        assert result is MicTestState.PASSED
        assert tester.state is MicTestState.PASSED

    def test_result_is_returned_once(self) -> None:
        """The result comes out of ``tick`` once; it then stays in ``state``."""
        # GIVEN
        tester = _started()
        live = _live(105.0, recent=((102.0, -20.0),))
        # WHEN
        first = tester.tick(live, _boot(105.0))
        second = tester.tick(live, _boot(105.5))
        # THEN
        assert first is MicTestState.PASSED
        assert second is None
        assert tester.state is MicTestState.PASSED

    def test_tick_without_a_test_does_nothing(self) -> None:
        """With no test started, ``tick`` has nothing to say."""
        # GIVEN
        tester = MicTester()
        # WHEN / THEN
        assert tester.tick(_live(500.0), _boot(500.0)) is None
        assert tester.state is MicTestState.IDLE

    def test_stale_live_status_is_unavailable(self) -> None:
        """If the detection stopped during the window (no fresh file at the end), the result is unavailable."""
        # GIVEN
        tester = _started()
        # WHEN
        result = tester.tick(None, _boot(105.0))
        # THEN
        assert result is MicTestState.UNAVAILABLE
        assert tester.state is MicTestState.UNAVAILABLE

    def test_other_boot_is_unavailable(self) -> None:
        """A reboot during the test (the uptime started again) ends it as unavailable, even before the window ends."""
        # GIVEN
        tester = _started()
        other_boot = _boot(2.0, boot_id="b" * 32)
        # WHEN
        remaining = tester.remaining_s(other_boot)
        result = tester.tick(_live(2.0, recent=((1.0, -20.0),)), other_boot)
        # THEN
        assert remaining == 0.0
        assert result is MicTestState.UNAVAILABLE
        assert tester.state is MicTestState.UNAVAILABLE

    def test_restarted_detection_after_the_end_is_unavailable(self) -> None:
        """A file of another detection process (restarted: its history of hops started again) is not judged."""
        # GIVEN
        tester = _started()
        restarted = _live(105.0, recent=((104.0, -55.0), (105.0, -55.0)), pid=PID + 1)
        # WHEN
        result = tester.tick(restarted, _boot(105.0))
        # THEN
        assert result is MicTestState.UNAVAILABLE
        assert tester.state is MicTestState.UNAVAILABLE

    def test_restarted_detection_during_the_window_ends_the_test_at_once(self) -> None:
        """A restart of the detection before the end of the window ends the test now: it can no longer be judged."""
        # GIVEN
        tester = _started()
        restarted = _live(102.0, recent=((102.0, -55.0),), pid=PID + 1)
        # WHEN
        result = tester.tick(restarted, _boot(102.0))
        # THEN
        assert result is MicTestState.UNAVAILABLE
        assert tester.state is MicTestState.UNAVAILABLE
        assert tester.remaining_s(_boot(102.0)) is None

    def test_same_detection_during_the_window_keeps_waiting(self) -> None:
        """The file of the detection that started the test, before the end of the window, gives no result yet."""
        # GIVEN
        tester = _started()
        # WHEN
        result = tester.tick(_live(102.0, recent=((102.0, -20.0),)), _boot(102.0))
        # THEN
        assert result is None
        assert tester.state is MicTestState.RUNNING

    def test_start_logs_the_floor_once(self, caplog: pytest.LogCaptureFixture) -> None:
        """A test that starts writes one INFO line with the noise floor of the start; ticks write nothing."""
        # GIVEN
        tester = MicTester()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            tester.start(_live(100.0, floor_db=-61.5), _boot(100.0))
            tester.tick(_live(102.0), _boot(102.0))
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Noise test started: floor_db=-61.5")]

    def test_refused_start_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """A refused start is an expected answer, not an event: no line."""
        # GIVEN
        tester = _started()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            tester.start(_live(102.0), _boot(102.0))
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_second_start_is_refused(self) -> None:
        """A test cannot start while another one runs, and the running one is not disturbed."""
        # GIVEN
        tester = _started()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refused:
            tester.start(_live(102.0), _boot(102.0))
        assert refused.value.code is RefusalCode.TEST_RUNNING
        assert tester.remaining_s(_boot(102.0)) == pytest.approx(3.0)

    def test_start_without_detection_is_refused(self) -> None:
        """Without a fresh live status there is no floor to compare with: the test does not start."""
        # GIVEN
        tester = MicTester()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refused:
            tester.start(None, _boot(100.0))
        assert refused.value.code is RefusalCode.DETECTION_UNAVAILABLE
        assert tester.state is MicTestState.IDLE

    def test_start_while_the_detection_is_starting_is_refused(self) -> None:
        """A detection that listens for less than 30 s has a noise floor that follows the room: the test waits."""
        # GIVEN
        tester = MicTester()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refused:
            tester.start(_live(100.0, listening_s=29.9), _boot(100.0))
        assert refused.value.code is RefusalCode.DETECTION_STARTING
        assert tester.state is MicTestState.IDLE
        assert tester.remaining_s(_boot(100.0)) is None
        # WHEN
        tester.start(_live(100.1, listening_s=30.0), _boot(100.1))
        # THEN
        assert tester.state is MicTestState.RUNNING

    def test_refused_start_keeps_the_last_result(self) -> None:
        """A start refused because the detection is starting does not erase the result of the last test."""
        # GIVEN
        tester = _started()
        tester.tick(_live(105.0, recent=((101.0, -55.0),)), _boot(105.0))
        assert tester.state is MicTestState.FAILED
        # WHEN
        with pytest.raises(ActionRefused):
            tester.start(_live(200.0, listening_s=5.0), _boot(200.0))
        # THEN
        assert tester.state is MicTestState.FAILED

    def test_refusals_come_in_order(self) -> None:
        """A running test is refused first, then a missing detection, then a detection that is starting."""
        # GIVEN
        running = _started()
        idle = MicTester()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as while_running:
            running.start(_live(102.0, listening_s=5.0), _boot(102.0))
        assert while_running.value.code is RefusalCode.TEST_RUNNING
        with pytest.raises(ActionRefused) as without_detection:
            idle.start(None, _boot(102.0))
        assert without_detection.value.code is RefusalCode.DETECTION_UNAVAILABLE
        with pytest.raises(ActionRefused) as while_starting:
            idle.start(_live(102.0, listening_s=5.0), _boot(102.0))
        assert while_starting.value.code is RefusalCode.DETECTION_STARTING

    def test_start_after_a_result_begins_a_new_test(self) -> None:
        """Once a result is out, a new test can start; the old result gives way to the running state."""
        # GIVEN
        tester = _started()
        tester.tick(None, _boot(105.0))
        # WHEN
        tester.start(_live(200.0), _boot(200.0))
        # THEN
        assert tester.state is MicTestState.RUNNING
        assert tester.remaining_s(_boot(200.0)) == pytest.approx(MIC_TEST_DURATION_S)

    def test_remaining_only_while_running(self) -> None:
        """The seconds left count down while the test runs, stop at zero, and are absent otherwise."""
        # GIVEN
        tester = MicTester()
        # WHEN
        before = tester.remaining_s(_boot(100.0))
        tester.start(_live(100.0), _boot(100.0))
        # THEN
        assert before is None
        assert tester.remaining_s(_boot(101.0)) == pytest.approx(4.0)
        assert tester.remaining_s(_boot(107.0)) == 0.0
        # WHEN
        tester.tick(None, _boot(107.0))
        # THEN
        assert tester.remaining_s(_boot(108.0)) is None

    def test_level_only_while_running(self) -> None:
        """The level of the sound is given only during a test, and only when the detection is there."""
        # GIVEN
        tester = MicTester()
        live = _live(101.0, level_db=-42.5)
        # WHEN
        before = tester.level_db(live)
        tester.start(_live(100.0), _boot(100.0))
        # THEN
        assert before is None
        assert tester.level_db(live) == -42.5
        assert tester.level_db(None) is None
        # WHEN
        tester.tick(None, _boot(105.0))
        # THEN
        assert tester.level_db(live) is None
