"""``systemctl`` asked through a runner of the test: nothing is ever run."""

import asyncio
from collections.abc import Mapping
from collections.abc import Sequence

import pytest

from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.status.utils import systemctl as systemctl_module
from marmotte.status.utils.systemctl import SystemctlFailed
from marmotte.status.utils.systemctl import systemctl


class FakeRun:
    """A runner that answers what the test sets, or never ends."""

    def __init__(self, code: int = 0, stderr: str = "", error: Exception | None = None, hangs: bool = False) -> None:
        self.code = code
        self.stderr = stderr
        self.error = error
        self.hangs = hangs
        self.commands: list[list[str]] = []
        self.cancelled = False

    async def __call__(self, args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
        self.commands.append(list(args))
        if self.error is not None:
            raise self.error
        if self.hangs:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        return CommandResult(self.code, "", self.stderr)


class TestSystemctl:
    def test_runs_systemctl_with_the_arguments(self) -> None:
        """The arguments go to ``systemctl`` as they are."""
        # GIVEN
        run = FakeRun()
        # WHEN
        asyncio.run(systemctl(run, "restart", "--no-block", "go2rtc.service"))
        # THEN
        assert run.commands == [["systemctl", "restart", "--no-block", "go2rtc.service"]]

    def test_an_error_code_fails_with_the_end_of_the_error_output(self) -> None:
        """The message is one short line: the code and the end of what was said."""
        # GIVEN
        run = FakeRun(code=4, stderr="start " + "x" * 1000 + "\nAccess denied\n")
        # WHEN / THEN
        with pytest.raises(SystemctlFailed) as failure:
            asyncio.run(systemctl(run, "restart", "go2rtc.service"))
        message = str(failure.value)
        assert "4" in message
        assert message.endswith("Access denied")
        assert "\n" not in message
        assert "start" not in message.removeprefix("systemctl")
        assert len(message) < 250

    def test_a_missing_program_fails(self) -> None:
        """No ``systemctl`` on the machine."""
        # GIVEN
        run = FakeRun(error=NetworkUnavailable("cannot run systemctl"))
        # WHEN / THEN
        with pytest.raises(SystemctlFailed):
            asyncio.run(systemctl(run, "restart", "go2rtc.service"))

    def test_gets_ten_seconds(self) -> None:
        """The limit of its own."""
        # THEN
        assert systemctl_module.SYSTEMCTL_TIMEOUT_S == 10.0

    def test_a_command_that_does_not_end_is_cancelled_and_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Past the limit the runner is cancelled, which kills its process."""
        # GIVEN
        monkeypatch.setattr(systemctl_module, "SYSTEMCTL_TIMEOUT_S", 0.0)
        run = FakeRun(hangs=True)
        # WHEN / THEN
        with pytest.raises(SystemctlFailed):
            asyncio.run(systemctl(run, "restart", "go2rtc.service"))
        assert run.cancelled
