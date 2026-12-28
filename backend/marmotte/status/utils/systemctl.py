"""Asking ``systemctl`` without blocking the loop of the web service. Which verbs and units is up to polkit."""

import asyncio

from marmotte.network.utils.command import RunCommand
from marmotte.network.utils.control import NetworkUnavailable

SYSTEMCTL_TIMEOUT_S = 10.0
"""Longest time of a call of ``systemctl``."""

ERROR_TAIL_LENGTH = 200
"""Characters of the end of the error output kept in the message of ``SystemctlFailed``."""


# Read as an outcome ("failed"), like the errors of go2rtc.
class SystemctlFailed(Exception):  # noqa: N818
    """``systemctl`` could not be run, did not end in time, or ended with an error."""


async def systemctl(run: RunCommand, *args: str) -> None:
    """Run ``systemctl`` with ``args`` through ``run``, or raise ``SystemctlFailed``."""
    try:
        # The runner kills its process when it is cancelled.
        async with asyncio.timeout(SYSTEMCTL_TIMEOUT_S):
            result = await run(("systemctl", *args), None, {})
    except TimeoutError:
        raise SystemctlFailed(f"systemctl did not end in {SYSTEMCTL_TIMEOUT_S:g} s") from None
    except (NetworkUnavailable, OSError) as error:
        raise SystemctlFailed("systemctl could not be run") from error
    if result.code != 0:
        tail = " ".join(result.stderr.split())[-ERROR_TAIL_LENGTH:]
        raise SystemctlFailed(f"systemctl exited with {result.code}: {tail}")
