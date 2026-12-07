"""The IR-cut filter of the camera: day (filter in, colour) or night (filter out, the infrared lights reach the sensor).

The filter is wired to GPIO 17 of the Pi and works at 1.8 V, while a pin driven high gives 3.3 V: that would damage it.
The pin is therefore never driven high. Night drives it low (``pinctrl set 17 op dl``); day lets it go as an input
without pull (``pinctrl set 17 ip pn``): the camera itself pulls the line up to about 1.8 V, which puts the filter in.
The default pull-down of the Pi would fight that pull-up, which is why the pin is released without pull. These are the
only two commands.

The web loop applies the choice of the parents through ``IrCutFilter``; ``make_ircut_filter`` picks the version for the
Pi (``PinctrlIrCutFilter``) or the one for the PC (``SimulatedIrCutFilter``), as the other hardware of Marmotte.
"""

import logging
import shlex
import subprocess
from collections.abc import Callable
from collections.abc import Sequence
from typing import Protocol

from marmotte.common.enums import DayNight

logger = logging.getLogger(__name__)

IRCUT_GPIO = 17
"""Number of the GPIO pin of the Pi that the IR-cut filter is wired to."""

NIGHT_COMMAND = ("pinctrl", "set", str(IRCUT_GPIO), "op", "dl")
"""Night: the pin is an output driven low (``dl``); the filter goes out. It is never driven high."""

DAY_COMMAND = ("pinctrl", "set", str(IRCUT_GPIO), "ip", "pn")
"""Day: the pin is an input without pull (``ip``, ``pn``); the pull-up of the camera puts the filter in."""

PINCTRL_TIMEOUT_S = 2.0
"""Seconds ``pinctrl`` is given to answer: it only writes a register, so it never takes that long when it works."""


class IrCutError(Exception):
    """The filter could not be set: ``pinctrl`` is missing, is refused, fails or does not answer."""


class IrCutFilter(Protocol):
    """The IR-cut filter of the camera."""

    def apply(self, day_night: DayNight) -> None:
        """Put the filter in the position ``day_night``; raise ``IrCutError`` if it could not be done."""
        ...


def run_pinctrl(command: Sequence[str]) -> None:
    """Run ``command``, waiting ``PINCTRL_TIMEOUT_S`` seconds at most; raise ``IrCutError`` if it did not succeed.

    The output is captured, not shown: what ``pinctrl`` says on its error output goes into the message of the error.
    """
    shown = shlex.join(command)
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=PINCTRL_TIMEOUT_S)
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or "").strip()
        raise IrCutError(f"{shown} ended with status {error.returncode}: {detail}") from error
    except subprocess.TimeoutExpired as error:
        raise IrCutError(f"{shown} did not answer in {PINCTRL_TIMEOUT_S:g} s") from error
    except OSError as error:
        raise IrCutError(f"cannot run {shown}: {error}") from error


class PinctrlIrCutFilter:
    """The filter of the Pi: it runs one of the two ``pinctrl`` commands, and no other."""

    def __init__(self, run: Callable[[Sequence[str]], None] = run_pinctrl) -> None:
        """``run`` runs a command and raises when it fails; a test gives one that runs nothing."""
        self._run = run

    def apply(self, day_night: DayNight) -> None:
        command = NIGHT_COMMAND if day_night == DayNight.NIGHT else DAY_COMMAND
        try:
            self._run(command)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
            # ``run_pinctrl`` already says it with an IrCutError; another runner may let the raw error through.
            raise IrCutError(f"{shlex.join(command)} failed: {error}") from error


class SimulatedIrCutFilter:
    """The filter of the PC: it keeps the position in memory and writes it in the log, and drives nothing."""

    def __init__(self) -> None:
        self.position: DayNight | None = None
        """The position last asked; ``None`` until the first one, like the real board before the first command."""

    def apply(self, day_night: DayNight) -> None:
        self.position = day_night
        logger.info("Simulated IR-cut filter set to %s", day_night.value)


def make_ircut_filter(simulation: bool) -> IrCutFilter:
    """Return the filter: the simulated one when ``simulation`` is on, the one of the Pi otherwise."""
    if simulation:
        return SimulatedIrCutFilter()
    return PinctrlIrCutFilter()
