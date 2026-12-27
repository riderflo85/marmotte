"""The runner of the commands, on harmless programs: never ``nmcli`` nor ``iw``."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

from marmotte.network.utils.command import run_command
from marmotte.network.utils.control import NetworkUnavailable


class TestRunCommand:
    def test_gives_the_input_and_the_variables(self) -> None:
        """Standard input, added variables, both outputs and the exit code."""
        # GIVEN
        script = "import os,sys; print(sys.stdin.read() + os.environ['EXTRA']); print('oops', file=sys.stderr); exit(3)"
        # WHEN
        result = asyncio.run(run_command([sys.executable, "-c", script], "in-", {"EXTRA": "more"}))
        # THEN
        assert (result.code, result.stdout, result.stderr) == (3, "in-more\n", "oops\n")

    def test_a_missing_program_is_unavailable(self, tmp_path: Path) -> None:
        """No ``nmcli`` on the machine."""
        # GIVEN / WHEN / THEN
        with pytest.raises(NetworkUnavailable):
            asyncio.run(run_command([str(tmp_path / "absent"), "secret-value"], None, {}))

    def test_a_cancelled_call_kills_its_process(self, tmp_path: Path) -> None:
        """Nothing is left running behind a cancelled operation."""
        # GIVEN
        pid_file = tmp_path / "pid"
        script = f"import os,time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"

        async def scenario() -> None:
            task = asyncio.create_task(run_command([sys.executable, "-c", script], None, {}))
            async with asyncio.timeout(10):
                while not (pid_file.exists() and pid_file.read_text()):  # noqa: ASYNC110 (another process)
                    await asyncio.sleep(0.01)
            # WHEN
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())
        # THEN
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)
