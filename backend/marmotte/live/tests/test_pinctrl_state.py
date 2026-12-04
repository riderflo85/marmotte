import pytest

from marmotte.live.tests.pinctrl_state import PinState
from marmotte.live.tests.pinctrl_state import parse_pinctrl_line


class TestParsePinctrlLine:
    def test_output_driven_low(self) -> None:
        """The line printed after ``pinctrl set 17 op dl`` is an output at the low level (its drive reads ``--``)."""
        # WHEN
        state = parse_pinctrl_line("17: op -- pn | lo // GPIO17 = output")
        # THEN
        assert state == PinState(pin=17, function="op", pull="pn", level="lo")

    def test_input_without_pull(self) -> None:
        """The line printed after ``pinctrl set 17 ip pn`` is an input without pull, at the level the camera sets."""
        # WHEN
        state = parse_pinctrl_line("17: ip    pn | hi // GPIO17 = input\n")
        # THEN
        assert state == PinState(pin=17, function="ip", pull="pn", level="hi")

    def test_pull_up(self) -> None:
        """A pull-up is read as such."""
        # WHEN
        state = parse_pinctrl_line("4: ip    pu | hi // GPIO4 = input")
        # THEN
        assert state == PinState(pin=4, function="ip", pull="pu", level="hi")

    def test_line_without_pull(self) -> None:
        """A line that names no pull gives ``None``, not a made-up one."""
        # WHEN
        state = parse_pinctrl_line("17: ip | lo // GPIO17 = input")
        # THEN
        assert state.pull is None

    @pytest.mark.parametrize("line", ["", "17: op dl", "op -- pn | lo", "17: | lo", "17: op -- pn | "])
    def test_other_lines_are_refused(self, line: str) -> None:
        """A line without a pin, a function or a level is an error, not a state."""
        # WHEN / THEN
        with pytest.raises(ValueError, match="not a line of pinctrl get"):
            parse_pinctrl_line(line)
