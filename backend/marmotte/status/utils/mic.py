"""State of the micro, computed by the web service from the live status of the detection."""

from marmotte.common.enums import MicStatus
from marmotte.common.live_status import MIC_SIGNAL_DB
from marmotte.common.live_status import LiveStatus

SIGNAL_DB = MIC_SIGNAL_DB
"""Level above which a hop holds a real signal, in dBFS: the threshold of ``MicHealth``, digital silence is below."""
OK_WINDOW_S = 2.0
"""Seconds of listening, and length of the last stretch of hops, that must hold a real signal for the micro to be ok."""


def mic_status(live: LiveStatus | None, mic_test_failed: bool) -> MicStatus:
    """Return the state of the micro; ``live`` is the live status already filtered by ``fresh_live_status``.

    ``ok`` asks for a proof that the micro works (a real signal in every hop of the last two seconds, after two seconds
    of listening), not only for the absence of ten seconds of silence: an unplugged micro is never ``ok``, even just
    after the detection restarted.
    """
    if mic_test_failed:
        return MicStatus.TEST_FAILED
    if live is None:
        return MicStatus.UNKNOWN
    if live.mic_silent:
        return MicStatus.SILENT
    # The last two seconds are counted on the clock of the file itself, so that the answer does not depend on when it is
    # read.
    window_start_s = live.uptime_s - OK_WINDOW_S
    levels = [level_db for uptime_s, level_db in live.recent if uptime_s >= window_start_s]
    if live.listening_s >= OK_WINDOW_S and levels and min(levels) > SIGNAL_DB:
        return MicStatus.OK
    return MicStatus.UNKNOWN


def is_mic_failure(status: MicStatus) -> bool:
    """Whether ``status`` is a failure of the micro (``silent`` or ``test_failed``); ``unknown`` is not one."""
    return status in (MicStatus.SILENT, MicStatus.TEST_FAILED)
