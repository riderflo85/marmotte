"""Running a command of the network (``nmcli``, ``iw``) without blocking the loop of the web service."""

import asyncio
import os
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Mapping
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from dataclasses import field

from marmotte.network.utils.control import NetworkUnavailable


@dataclass(frozen=True)
class CommandResult:
    """What a command that ended said."""

    code: int
    """Its exit code."""
    stdout: str = field(repr=False)
    """Its output; hidden from ``repr``, as ``nmcli`` may repeat a password."""
    stderr: str = field(repr=False)
    """Its error output, hidden too."""


type RunCommand = Callable[[Sequence[str], str | None, Mapping[str, str]], Awaitable[CommandResult]]
"""Runs a command from its arguments, its standard input and the variables added to the environment."""


async def run_command(args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
    """Run a command to its end; a cancelled call kills it first. ``NetworkUnavailable`` when it cannot be started."""
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **env},
        )
    except OSError:
        # The program alone: the arguments hold names of networks.
        raise NetworkUnavailable(f"cannot run {args[0]}") from None
    try:
        stdout, stderr = await process.communicate(None if stdin is None else stdin.encode())
    except BaseException:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise
    # "replace": never a surrogate, which the identifier of a network name could not encode.
    return CommandResult(await process.wait(), stdout.decode(errors="replace"), stderr.decode(errors="replace"))
