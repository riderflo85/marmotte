"""Test of the reset button on the real Pi: GPIO 27, once ``just prepare-pi`` and a reboot have set its pull-up.

It runs on the Pi only (``uv run pytest -m hardware marmotte/nest``), with the button released. It only reads the pin.
"""

import subprocess

import pytest

from marmotte.common.reset_button import RESET_GPIO
from marmotte.common.reset_button import read_reset_button
from marmotte.live.tests.pinctrl_state import parse_pinctrl_line


@pytest.mark.hardware
class TestHardware:
    def test_gpio27_is_an_input_pulled_up_and_released(self) -> None:
        """GPIO 27 is an input with its pull-up, and the button reads released."""
        # WHEN
        answer = subprocess.run(
            ["pinctrl", "get", str(RESET_GPIO)], check=True, capture_output=True, text=True, timeout=5
        ).stdout
        state = parse_pinctrl_line(answer.strip())
        # THEN
        assert (state.pin, state.function, state.pull, state.level) == (RESET_GPIO, "ip", "pu", "hi")
        assert read_reset_button() is False
