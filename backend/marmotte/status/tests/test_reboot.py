import asyncio
from collections.abc import Mapping
from collections.abc import Sequence
from pathlib import Path

import pytest
from pytest_django import Settings

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.network.utils.command import CommandResult
from marmotte.status import runtime as runtime_module
from marmotte.status.runtime import get_runtime
from marmotte.status.runtime import set_runtime
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.utils.systemctl import SystemctlFailed


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The commands that the runtime of ``_create_runtime`` would run; none is run."""
    commands: list[list[str]] = []

    async def run(args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
        commands.append(list(args))
        return CommandResult(0, "", "")

    monkeypatch.setattr(runtime_module, "run_command", run)
    # The clock of the system can only be read on Linux.
    monkeypatch.setattr(runtime_module, "make_boot_clock", lambda simulation, run_dir: FakeBootClock())
    return commands


class TestRebootOfTheRuntime:
    def test_asks_systemd_on_the_pi(self, settings: Settings, commands: list[list[str]]) -> None:
        """Outside simulation the reboot is ``systemctl reboot``."""
        # GIVEN
        set_runtime(None)
        # WHEN
        asyncio.run(get_runtime().reboot())
        # THEN
        assert commands == [["systemctl", "reboot"]]

    def test_starts_a_new_boot_in_simulation(
        self, settings: Settings, commands: list[list[str]], tmp_path: Path
    ) -> None:
        """In simulation the reboot only writes a new boot in the simulation file."""
        # GIVEN
        settings.SIMULATION = True
        set_runtime(None)
        run_dir = settings.RUN_DIR
        write_simulation(run_dir, read_simulation(run_dir))
        before = read_simulation(run_dir)
        # WHEN
        asyncio.run(get_runtime().reboot())
        # THEN
        after = read_simulation(run_dir)
        assert after.boot_id != before.boot_id
        assert after.camera == ComponentStatus.OK
        assert commands == []

    def test_a_runtime_built_by_hand_reboots_nothing(self) -> None:
        """Without a way to reboot given to it, a runtime fails: a test never reboots the machine."""
        # GIVEN
        runtime = make_runtime()
        # WHEN / THEN
        with pytest.raises(SystemctlFailed):
            asyncio.run(runtime.reboot())
