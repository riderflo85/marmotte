import inspect
import logging
import subprocess
import sys
from collections.abc import Sequence

import pytest

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.enums import DayNight
from marmotte.live.utils import ircut
from marmotte.live.utils.ircut import DAY_COMMAND
from marmotte.live.utils.ircut import IRCUT_GPIO
from marmotte.live.utils.ircut import NIGHT_COMMAND
from marmotte.live.utils.ircut import PINCTRL_TIMEOUT_S
from marmotte.live.utils.ircut import IrCutError
from marmotte.live.utils.ircut import PinctrlIrCutFilter
from marmotte.live.utils.ircut import SimulatedIrCutFilter
from marmotte.live.utils.ircut import make_ircut_filter
from marmotte.live.utils.ircut import run_pinctrl

IRCUT_LOGGER = "marmotte.live.utils.ircut"
"""The logger of the filter, whose lines the tests read."""


class Recorder:
    """A stand-in for ``run_pinctrl`` that keeps the commands it was given and runs nothing."""

    def __init__(self) -> None:
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, command: Sequence[str]) -> None:
        self.commands.append(tuple(command))


class TestCommands:
    def test_the_two_commands_are_the_ones_of_the_board(self) -> None:
        """Night is ``pinctrl set 17 op dl`` and day is ``pinctrl set 17 ip pn``: the pin is never driven high."""
        # WHEN / THEN
        assert IRCUT_GPIO == 17
        assert NIGHT_COMMAND == ("pinctrl", "set", "17", "op", "dl")
        assert DAY_COMMAND == ("pinctrl", "set", "17", "ip", "pn")


class TestPinctrlIrCutFilter:
    def test_night_command(self) -> None:
        """Night drives the pin low: the filter goes out and the camera sees in the dark."""
        # GIVEN
        recorder = Recorder()
        # WHEN
        PinctrlIrCutFilter(recorder).apply(DayNight.NIGHT)
        # THEN
        assert recorder.commands == [NIGHT_COMMAND]

    def test_day_command(self) -> None:
        """Day releases the pin as an input without pull: the pull-up of the camera, not the Pi, puts the filter in."""
        # GIVEN
        recorder = Recorder()
        # WHEN
        PinctrlIrCutFilter(recorder).apply(DayNight.DAY)
        # THEN
        assert recorder.commands == [DAY_COMMAND]

    def test_only_two_commands_ever(self) -> None:
        """Whatever the position, the commands run are exactly the two above, and none drives the pin high (``dh``)."""
        # GIVEN
        recorder = Recorder()
        ircut_filter = PinctrlIrCutFilter(recorder)
        # WHEN
        for day_night in DayNight:
            ircut_filter.apply(day_night)
        # THEN
        assert recorder.commands == [DAY_COMMAND, NIGHT_COMMAND]
        assert all("dh" not in command for command in recorder.commands)

    @pytest.mark.parametrize(
        "error",
        [
            subprocess.CalledProcessError(1, NIGHT_COMMAND),
            subprocess.TimeoutExpired("pinctrl", 2),
            FileNotFoundError("pinctrl"),
            PermissionError("pinctrl"),
        ],
    )
    def test_failure_raises_ircut_error(self, error: Exception) -> None:
        """A command that fails, or a program that cannot be run, is an ``IrCutError``, whichever way it fails."""

        # GIVEN
        def failing(command: Sequence[str]) -> None:
            raise error

        # WHEN / THEN
        with pytest.raises(IrCutError):
            PinctrlIrCutFilter(failing).apply(DayNight.NIGHT)

    def test_runs_pinctrl_by_default(self) -> None:
        """Without a runner given, the filter runs its commands with ``run_pinctrl``."""
        # WHEN
        runner = inspect.signature(PinctrlIrCutFilter).parameters["run"]
        # THEN
        assert runner.default is run_pinctrl


class TestRunPinctrl:
    def test_success_returns_nothing(self) -> None:
        """A command that exits with 0 is done."""
        # WHEN / THEN
        assert run_pinctrl([sys.executable, "-c", "pass"]) is None

    def test_failing_command_is_ircut_error_with_its_message(self) -> None:
        """A non-zero exit is an ``IrCutError`` that tells the status and what the command wrote on its error output."""
        # WHEN / THEN
        with pytest.raises(IrCutError, match=r"status 3.*not in the gpio group"):
            run_pinctrl([sys.executable, "-c", "import sys; sys.stderr.write('not in the gpio group'); sys.exit(3)"])

    def test_missing_program_is_ircut_error(self) -> None:
        """``pinctrl`` that is not installed (a PC outside the simulation) is an ``IrCutError``."""
        # WHEN / THEN
        with pytest.raises(IrCutError, match="cannot run"):
            run_pinctrl(["marmotte-no-such-program", "set", "17"])

    def test_waits_two_seconds_at_most_and_captures_the_output(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The command is checked, its output captured, and it is given 2 s: a timeout is an ``IrCutError``."""
        # GIVEN
        calls: list[dict[str, object]] = []

        def hanging(command: Sequence[str], **kwargs: object) -> None:
            calls.append(kwargs)
            raise subprocess.TimeoutExpired(command, PINCTRL_TIMEOUT_S)

        monkeypatch.setattr(ircut.subprocess, "run", hanging)
        # WHEN / THEN
        with pytest.raises(IrCutError, match="did not answer"):
            run_pinctrl(NIGHT_COMMAND)
        assert PINCTRL_TIMEOUT_S == 2.0
        assert calls == [{"check": True, "capture_output": True, "text": True, "timeout": 2.0}]


class TestSimulatedIrCutFilter:
    def test_position_is_unknown_at_first(self) -> None:
        """Like the real board before the first command, the position is not known."""
        # WHEN / THEN
        assert SimulatedIrCutFilter().position is None

    def test_keeps_the_position_and_logs_it(self, caplog: pytest.LogCaptureFixture) -> None:
        """Each position asked is kept in memory and written as one INFO line."""
        # GIVEN
        ircut_filter = SimulatedIrCutFilter()
        # WHEN
        with caplog.at_level(logging.INFO, logger=IRCUT_LOGGER):
            ircut_filter.apply(DayNight.NIGHT)
            night = ircut_filter.position
            ircut_filter.apply(DayNight.DAY)
        # THEN
        assert night == DayNight.NIGHT
        assert ircut_filter.position == DayNight.DAY
        assert log_lines(caplog, IRCUT_LOGGER) == [
            (logging.INFO, "Simulated IR-cut filter set to night"),
            (logging.INFO, "Simulated IR-cut filter set to day"),
        ]


class TestMakeIrCutFilter:
    def test_simulated_in_simulation(self) -> None:
        """On the PC in simulation, the filter is the simulated one: no command is ever run."""
        # WHEN / THEN
        assert isinstance(make_ircut_filter(True), SimulatedIrCutFilter)

    def test_pinctrl_otherwise(self) -> None:
        """Outside the simulation, the filter is the one of the board, which runs ``pinctrl``."""
        # WHEN / THEN
        assert isinstance(make_ircut_filter(False), PinctrlIrCutFilter)
