"""When a failure is worth telling: pure rules, with no Django, clock, log, input or output.

Every time is in seconds on a clock that never goes back, given by the caller.
"""

from dataclasses import dataclass
from dataclasses import replace

from marmotte.common.enums import FailureNotice

FAILED_AFTER_S = 40.0
"""Seconds a failure lasts before it is told: long enough for systemd to have restarted a blocked program."""

REPEATS = 3
"""Failures started within ``REPEAT_WINDOW_S`` that make a part unstable."""

REPEAT_WINDOW_S = 600.0
"""Seconds during which a failure counts as a repetition."""

BACK_AFTER_S = 60.0
"""Seconds of work without a break before the return is told, after a failure that did not repeat."""

STEADY_AFTER_S = 600.0
"""Seconds of work without a break before the return is told, whatever came before."""


@dataclass(frozen=True)
class FailureMemory:
    """What is remembered of one watched part from one round to the next."""

    failures: tuple[float, ...] = ()
    """Start of each counted failure; the old ones only leave when a new failure starts."""

    failed_since_s: float | None = None
    """Start of the current failure, ``None`` while the part works."""

    working_since_s: float | None = None
    """First round of the current run without failure, ``None`` during a failure."""


def observe(memory: FailureMemory, failed: bool, now_s: float, *, counts: bool) -> FailureMemory:
    """Return the memory after one round; ``counts`` says that a failure starting now is a repetition."""
    if not failed:
        if memory.working_since_s is not None:
            return memory
        return replace(memory, failed_since_s=None, working_since_s=now_s)
    if memory.failed_since_s is not None:
        return memory
    started = _recent(memory, now_s)
    if counts:
        started = (*started, now_s)
    return FailureMemory(failures=started, failed_since_s=now_s)


def warning(memory: FailureMemory, now_s: float) -> FailureNotice:
    """What is to be said of the part now, whether or not it was announced."""
    if _lasts(memory, now_s):
        return FailureNotice.FAILED
    if _repeats(memory, now_s):
        return FailureNotice.UNSTABLE
    return FailureNotice.NONE


def next_notice(memory: FailureMemory, notice: FailureNotice, now_s: float, *, escalates: bool) -> FailureNotice | None:
    """What to announce after ``notice``, the last announcement: ``None`` for nothing, ``NONE`` for « rétabli ».

    ``escalates`` says that « en panne » is announced even after « instable ».
    """
    if _lasts(memory, now_s) and (notice == FailureNotice.NONE or (notice == FailureNotice.UNSTABLE and escalates)):
        return FailureNotice.FAILED
    if memory.failed_since_s is not None:
        return FailureNotice.UNSTABLE if notice == FailureNotice.NONE and _repeats(memory, now_s) else None
    if memory.working_since_s is None or notice == FailureNotice.NONE:
        return None
    worked_s = now_s - memory.working_since_s
    single = notice == FailureNotice.FAILED and len(memory.failures) <= 1
    if (single and worked_s >= BACK_AFTER_S) or worked_s >= STEADY_AFTER_S:
        return FailureNotice.NONE
    return None


def _recent(memory: FailureMemory, now_s: float) -> tuple[float, ...]:
    """The starts of the counted failures that are less than ``REPEAT_WINDOW_S`` old."""
    return tuple(start for start in memory.failures if now_s - start < REPEAT_WINDOW_S)


def _lasts(memory: FailureMemory, now_s: float) -> bool:
    """Whether the current failure has lasted ``FAILED_AFTER_S``."""
    return memory.failed_since_s is not None and now_s - memory.failed_since_s >= FAILED_AFTER_S


def _repeats(memory: FailureMemory, now_s: float) -> bool:
    """Whether ``REPEATS`` counted failures started within the window."""
    return len(_recent(memory, now_s)) >= REPEATS
