import asyncio
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.common import reset_button
from marmotte.common.reset_button import ButtonError
from marmotte.common.reset_button import read_reset_button
from marmotte.common.reset_button import simulated_reset_button
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.nest.utils.button_watch import ResetButtonWatcher

DOWN, UP = True, False
"""A reading of the button held, and of the button released."""


class Bench:
    """A watcher of a scripted button, run round by round, that counts the wipes."""

    def __init__(self, *, failures: int = 0) -> None:
        self.resets = 0
        """Calls to ``reset``, failed ones included."""
        self.failures = failures
        self.next: bool | Exception = UP
        self.watcher = ResetButtonWatcher(self._read, self._reset)

    def _read(self) -> bool:
        if isinstance(self.next, Exception):
            raise self.next
        return self.next

    async def _reset(self) -> None:
        self.resets += 1
        if self.resets <= self.failures:
            raise RuntimeError("database is locked")

    def run(self, *readings: bool | Exception) -> None:
        async def rounds() -> None:
            for reading in readings:
                self.next = reading
                await self.watcher.tick()

        asyncio.run(rounds())


class TestResetButtonWatcher:
    def test_a_hold_too_short_does_nothing(self) -> None:
        """Nine readings pressed then a release: nothing is erased."""
        # GIVEN
        bench = Bench()
        # WHEN
        bench.run(UP, *[DOWN] * 9, UP, DOWN)
        # THEN
        assert bench.resets == 0

    @pytest.mark.parametrize("held", [10, 30])
    def test_a_long_hold_erases_once(self, held: int) -> None:
        """Ten readings pressed erase the nest, and holding on does not erase it again."""
        # GIVEN
        bench = Bench()
        # WHEN
        bench.run(UP, *[DOWN] * held)
        # THEN
        assert bench.resets == 1

    def test_a_release_allows_a_second_wipe(self) -> None:
        """Released then held ten readings again, the button erases a second time."""
        # GIVEN
        bench = Bench()
        # WHEN
        bench.run(UP, *[DOWN] * 10, UP, *[DOWN] * 10)
        # THEN
        assert bench.resets == 2

    def test_pressed_since_the_start_does_nothing(self) -> None:
        """A wire in short circuit never erases: the button was never seen released."""
        # GIVEN
        bench = Bench()
        # WHEN
        bench.run(*[DOWN] * 100)
        # THEN
        assert bench.resets == 0

    def test_a_failed_reading_starts_the_count_again(self) -> None:
        """A reading that fails goes out to the task, and the hold starts again from zero."""
        # GIVEN
        bench = Bench()
        bench.run(UP, *[DOWN] * 9)
        # WHEN
        with pytest.raises(ButtonError):
            bench.run(ButtonError("no answer"))
        bench.run(*[DOWN] * 9)
        before = bench.resets
        bench.run(DOWN)
        # THEN
        assert (before, bench.resets) == (0, 1)

    def test_a_failed_wipe_is_tried_again_after_a_release(self) -> None:
        """The error of the wipe goes out; only a release and a new hold try again."""
        # GIVEN
        bench = Bench(failures=1)
        # WHEN
        with pytest.raises(RuntimeError):
            bench.run(UP, *[DOWN] * 10)
        bench.run(*[DOWN] * 30)
        held_on = bench.resets
        bench.run(UP, *[DOWN] * 10)
        # THEN
        assert (held_on, bench.resets) == (1, 2)

    def test_forgetting_asks_for_a_new_release(self) -> None:
        """A service that lost its lock must see the button released again, and count again."""
        # GIVEN
        bench = Bench()
        bench.run(UP, *[DOWN] * 9)
        # WHEN
        bench.watcher.forget()
        bench.run(*[DOWN] * 20)
        # THEN
        assert bench.resets == 0


def _pinctrl(monkeypatch: pytest.MonkeyPatch, output: str = "", error: Exception | None = None) -> list[list[str]]:
    """Replace ``pinctrl`` by one that answers ``output`` or raises ``error``; return the commands it was given."""
    commands: list[list[str]] = []

    def run(command: tuple[str, ...], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(list(command))
        assert kwargs["timeout"] == 2.0
        assert kwargs["check"] is True
        if error is not None:
            raise error
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(reset_button.subprocess, "run", run)
    return commands


class TestReadResetButton:
    @pytest.mark.parametrize(
        ("output", "pressed"),
        [
            ("27: ip pu | lo // GPIO27 = input\n", True),
            ("27: ip    pu | hi // GPIO27 = input\n", False),
        ],
    )
    def test_reads_pinctrl(self, monkeypatch: pytest.MonkeyPatch, output: str, pressed: bool) -> None:
        """Low is pressed, high is released; the pin is only read."""
        # GIVEN
        commands = _pinctrl(monkeypatch, output)
        # WHEN
        result = read_reset_button()
        # THEN
        assert result is pressed
        assert commands == [["pinctrl", "get", "27"]]

    @pytest.mark.parametrize(
        "output",
        [
            "",
            "17: ip pu | lo // GPIO17 = input",
            "27: op dh pu | lo // GPIO27 = output",
            "27: ip pn | lo // GPIO27 = input",
            "27: ip pd | lo // GPIO27 = input",
            "27: ip pu | -- // GPIO27 = input",
            "27: ip pu | lo // GPIO27 = input\n27: ip pu | hi // GPIO27 = input",
        ],
    )
    def test_refuses_an_unknown_output(self, monkeypatch: pytest.MonkeyPatch, output: str) -> None:
        """Anything but the input pulled up of GPIO 27, low or high, is an error: it never counts as pressed."""
        # GIVEN
        _pinctrl(monkeypatch, output)
        # WHEN / THEN
        with pytest.raises(ButtonError, match="run `just prepare-pi`, then reboot the Pi"):
            read_reset_button()

    @pytest.mark.parametrize(
        "error",
        [
            subprocess.CalledProcessError(1, "pinctrl"),
            subprocess.TimeoutExpired("pinctrl", 2.0),
            FileNotFoundError("pinctrl"),
        ],
    )
    def test_refuses_a_failed_pinctrl(self, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
        """A pinctrl that fails, does not answer or is missing is an error."""
        # GIVEN
        _pinctrl(monkeypatch, error=error)
        # WHEN / THEN
        with pytest.raises(ButtonError):
            read_reset_button()


def _held_until(run_dir: Path, until_s: float) -> SimulationState:
    return replace(read_simulation(run_dir), reset_button_until_s=until_s)


class TestSimulatedResetButton:
    def test_is_held_until_the_instant_of_the_file(self, tmp_path: Path) -> None:
        """The simulated button is released by default, and held until the instant written in the simulation file."""
        # GIVEN
        now = [100.0]
        read = simulated_reset_button(tmp_path, monotonic=lambda: now[0])
        released = read()
        write_simulation(tmp_path, _held_until(tmp_path, 112.0))
        # WHEN
        held = read()
        now[0] = 112.0
        after = read()
        # THEN
        assert (released, held, after) == (False, True, False)
