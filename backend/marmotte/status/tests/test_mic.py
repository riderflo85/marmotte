from marmotte.common.enums import MicStatus
from marmotte.common.live_status import LiveStatus
from marmotte.status.utils.mic import OK_WINDOW_S
from marmotte.status.utils.mic import SIGNAL_DB
from marmotte.status.utils.mic import is_mic_failure
from marmotte.status.utils.mic import mic_status

BOOT_ID = "a" * 32


def _live(
    *,
    listening_s: float = 60.0,
    mic_silent: bool = False,
    recent: tuple[tuple[float, float], ...] = (),
    uptime_s: float = 100.0,
) -> LiveStatus:
    """A live status written at ``uptime_s``, with the given hops."""
    return LiveStatus(
        pid=1234,
        boot_id=BOOT_ID,
        uptime_s=uptime_s,
        listening_s=listening_s,
        level_db=-60.0,
        floor_db=-62.0,
        mic_silent=mic_silent,
        recent=recent,
    )


def _hops(level_db: float, *, count: int = 12, end_s: float = 100.0) -> tuple[tuple[float, float], ...]:
    """``count`` hops, 0.5 s apart, the last one at ``end_s``, all at ``level_db``."""
    return tuple((end_s - 0.5 * index, level_db) for index in reversed(range(count)))


class TestMicStatus:
    def test_no_live_status_is_unknown(self) -> None:
        """Without a fresh file (the detection is not running), the micro is unknown."""
        # WHEN / THEN
        assert mic_status(None, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_fresh_detection_with_dead_micro_is_not_ok(self) -> None:
        """A detection that has just started, on a micro with no signal, is not ok: unknown."""
        # GIVEN
        live = _live(listening_s=1.0, recent=_hops(-120.0, count=2))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_signal_for_two_seconds_is_ok(self) -> None:
        """Listening for at least two seconds, with a real signal in every hop of the last two seconds: ok."""
        # GIVEN
        live = _live(listening_s=OK_WINDOW_S, recent=_hops(-50.0))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.OK

    def test_signal_with_too_short_a_listening_is_not_ok(self) -> None:
        """Good hops are not enough: the detection must have listened for two seconds."""
        # GIVEN
        live = _live(listening_s=OK_WINDOW_S - 0.1, recent=_hops(-50.0))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_one_silent_hop_in_window_is_not_ok(self) -> None:
        """A single hop of the last two seconds below the signal threshold is enough to forbid ok."""
        # GIVEN
        hops = tuple((t, -120.0 if t == 99.0 else -50.0) for t, _ in _hops(-50.0))
        live = _live(recent=hops)
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_silent_hop_older_than_the_window_is_ignored(self) -> None:
        """A hop that is more than two seconds old does not count: only the last two seconds are looked at."""
        # GIVEN
        hops = tuple((t, -120.0 if t < 98.0 else -50.0) for t, _ in _hops(-50.0))
        live = _live(recent=hops)
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.OK

    def test_level_at_the_threshold_is_not_a_signal(self) -> None:
        """The signal has to be strictly above the threshold."""
        # GIVEN
        live = _live(recent=_hops(SIGNAL_DB))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_no_hop_in_window_is_not_ok(self) -> None:
        """With no hop in the last two seconds, nothing proves a signal: unknown."""
        # GIVEN
        live = _live(recent=((90.0, -50.0), (91.0, -50.0)))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.UNKNOWN

    def test_digital_silence_is_silent(self) -> None:
        """A detection that reports digital silence gives a silent micro, whatever its hops say."""
        # GIVEN
        live = _live(mic_silent=True, recent=_hops(-120.0))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=False) is MicStatus.SILENT

    def test_failed_test_wins_over_ok(self) -> None:
        """A failed noise test keeps the micro in failure, even when the signal is good."""
        # GIVEN
        live = _live(recent=_hops(-50.0))
        # WHEN / THEN
        assert mic_status(live, mic_test_failed=True) is MicStatus.TEST_FAILED

    def test_failed_test_wins_without_detection(self) -> None:
        """A failed noise test shows even when the detection is not running."""
        # WHEN / THEN
        assert mic_status(None, mic_test_failed=True) is MicStatus.TEST_FAILED


class TestIsMicFailure:
    def test_failures(self) -> None:
        """Only a silent micro and a failed test are failures: unknown and ok are not."""
        # WHEN / THEN
        assert is_mic_failure(MicStatus.SILENT)
        assert is_mic_failure(MicStatus.TEST_FAILED)
        assert not is_mic_failure(MicStatus.OK)
        assert not is_mic_failure(MicStatus.UNKNOWN)
