"""Computation of the mode of the babyphone, shared by the web service and the detection (no Django here)."""

from dataclasses import dataclass

from marmotte.common.boot import BootReading
from marmotte.common.enums import Mode
from marmotte.common.enums import Service

STARTUP_MAX_S = 120.0
"""Longest wait for the network, the camera and the micro after the boot (D100)."""


@dataclass(frozen=True)
class ModeSnapshot:
    """The fields of the mode state that the mode is computed from (the detection keeps it in memory)."""

    service: Service
    """What the parents launched, kept across a reboot."""
    boot_id: str
    """Boot whose start the web service has already done; empty before the first one."""
    countdown_ends_at_s: float | None
    """End of the countdown, in seconds since the boot ``boot_id`` started; ``None`` outside a launch of the sieste."""
    countdown_s: int
    """Length of the countdown of the current launch, in seconds (for the fallback of the detection)."""
    maintenance: bool
    """Whether an update is running."""


def effective_mode(state: ModeSnapshot, boot: BootReading) -> Mode:
    """Return the mode the babyphone is in, from the state written by the web service and from the boot clock."""
    if state.maintenance:
        return Mode.MAINTENANCE
    if state.boot_id != boot.boot_id:  # this boot is not handled by the web yet
        match state.service:
            case Service.SILENT:
                return Mode.SILENT  # resumes at once (D106)
            case Service.SIESTE if boot.uptime_s >= STARTUP_MAX_S + state.countdown_s:
                return Mode.SIESTE  # the web never came: resume alone (anti-objective)
            case _:
                return Mode.STARTING
    match state.service:
        case Service.NONE:
            return Mode.SETUP
        case Service.SILENT:
            return Mode.SILENT
        case Service.SIESTE if state.countdown_ends_at_s is not None and boot.uptime_s < state.countdown_ends_at_s:
            return Mode.COUNTDOWN
        case Service.SIESTE:
            return Mode.SIESTE


def countdown_remaining_s(state: ModeSnapshot, boot: BootReading) -> float | None:
    """Return the seconds left of the countdown, or ``None`` when the mode is not the countdown."""
    ends_at_s = state.countdown_ends_at_s
    if ends_at_s is None or effective_mode(state, boot) != Mode.COUNTDOWN:
        return None
    return ends_at_s - boot.uptime_s


def startup_remaining_s(state: ModeSnapshot, boot: BootReading) -> float | None:
    """Return the seconds left of the wait after the boot, or ``None`` when the mode is not ``starting``."""
    if effective_mode(state, boot) != Mode.STARTING:
        return None
    return max(0.0, STARTUP_MAX_S - boot.uptime_s)


def in_service(state: ModeSnapshot) -> bool:
    """Return whether the parents have launched a mode (the sieste or the monitoring)."""
    return state.service != Service.NONE
