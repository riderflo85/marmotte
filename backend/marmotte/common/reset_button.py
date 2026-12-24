"""The hidden reset button: between GPIO 27 (pin 13 of the header) and the ground, pulled up, so pressed reads low.

``config.txt`` sets the pin (``gpio=27=ip,pu``, ``system/prepare-pi.sh``): it is only ever read here, never written. Its
neighbour GPIO 17 drives the IR-cut filter. A held button wipes the nest, which cannot be recovered: anything but a
clear answer raises ``ButtonError``, and never counts as pressed.
"""

import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from marmotte.common.simulation import read_simulation

RESET_GPIO = 27
"""Number of the GPIO pin of the Pi that the reset button is wired to."""

BUTTON_TIMEOUT_S = 2.0
"""Seconds ``pinctrl`` is given to answer."""

_ANSWER = re.compile(rf"{RESET_GPIO}: ip\s+pu \| (?P<level>lo|hi) //[^\n]*")
"""The only line of ``pinctrl get`` that counts: the pin is the input pulled up that ``config.txt`` makes it."""

type ReadButton = Callable[[], bool]
"""A reading of the button: true while it is pressed; raises ``ButtonError`` when it cannot tell."""


class ButtonError(Exception):
    """The button could not be read: ``pinctrl`` is missing, fails, does not answer or says something else."""


def read_reset_button() -> bool:
    """Read the button of the Pi with ``pinctrl get``; raise ``ButtonError`` when it cannot tell."""
    command = ("pinctrl", "get", str(RESET_GPIO))
    try:
        done = subprocess.run(command, check=True, capture_output=True, text=True, timeout=BUTTON_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as error:
        raise ButtonError(f"cannot read GPIO {RESET_GPIO}: {error}") from error
    answer = _ANSWER.fullmatch(done.stdout.strip())
    if answer is None:
        raise ButtonError(
            f"GPIO {RESET_GPIO} is not an input pulled up: {done.stdout.strip()!r}; "
            "run `just prepare-pi`, then reboot the Pi"
        )
    return answer["level"] == "lo"


def simulated_reset_button(run_dir: Path, monotonic: Callable[[], float] = time.monotonic) -> ReadButton:
    """Return the button of the PC: held until the instant ``manage.py simulate reset-button`` wrote down."""

    def read() -> bool:
        until_s = read_simulation(run_dir).reset_button_until_s
        return until_s is not None and monotonic() < until_s

    return read
