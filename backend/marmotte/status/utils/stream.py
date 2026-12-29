"""The stream of the state of the babyphone: what one phone gets over its connection of server-sent events."""

import asyncio
import time
from collections.abc import AsyncGenerator
from collections.abc import Awaitable
from collections.abc import Callable

from marmotte.status.schemas import StateOut
from marmotte.status.utils.web_loop import LOOP_EVERY_S

KEEPALIVE_S = 15.0
"""Seconds after which the state is sent again even if it did not change: the sign of life that keeps the connection
open through the box, and shows the app that the babyphone answers."""


def comparable(state: StateOut) -> dict[str, object]:
    """Return what makes a state a different one: all of it but the durations that change at every round.

    ``countdown_remaining_s``, ``startup_remaining_s`` and ``mic_test.remaining_s`` go down at every look, the ages
    (``camera.last_image_age_s``, ``climate.age_s``, ``last_repaired.age_s``) go up, and the app follows them by
    itself; they are left out here, and sent fresh with each state that is sent.
    """
    return state.model_dump(
        exclude={
            "countdown_remaining_s": True,
            "startup_remaining_s": True,
            "mic_test": {"remaining_s": True},
            "camera": {"last_image_age_s": True},
            "climate": {"age_s": True},
            "last_repaired": {"age_s": True},
        }
    )


async def state_stream(
    source: Callable[[], Awaitable[StateOut]],
    *,
    still_paired: Callable[[StateOut], Awaitable[bool]],
    every_s: float = LOOP_EVERY_S,
    keepalive_s: float = KEEPALIVE_S,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> AsyncGenerator[StateOut]:
    """Give the state at once, then each time it changes and at least every ``keepalive_s`` seconds.

    The state is read from ``source`` every ``every_s`` seconds. It ends only when ``still_paired``, asked at each look
    with the state just read, says no (the device was removed); otherwise it stops where it waits when the consumer is
    cancelled (the phone left), and holds nothing that needs cleaning. ``monotonic`` and ``sleep`` are
    injected for the tests.
    """
    state = await source()
    if not await still_paired(state):
        return
    last_sent = comparable(state)
    last_sent_at_s = monotonic()
    yield state
    while True:
        await sleep(every_s)
        state = await source()
        if not await still_paired(state):
            return
        now_s = monotonic()
        current = comparable(state)
        if current != last_sent or now_s - last_sent_at_s >= keepalive_s:
            last_sent = current
            last_sent_at_s = now_s
            yield state
