from collections.abc import AsyncIterator
from contextlib import aclosing

from asgiref.sync import sync_to_async
from django.http import HttpRequest
from ninja import Router
from ninja.streaming import SSE

from marmotte.status.runtime import get_runtime
from marmotte.status.schemas import StateOut
from marmotte.status.utils.state import current_state
from marmotte.status.utils.stream import state_stream

router = Router(tags=["status"])


@router.get("", response=SSE[StateOut])
async def stream_state(request: HttpRequest) -> AsyncIterator[StateOut]:
    """Push the whole state of the babyphone as server-sent events: at once, at each change, and every 15 seconds.

    The durations (``…_remaining_s``) come from the last state of the loop of the web, at most 0.5 s old (2 s if the
    loop is late), and do not count as a change: the app counts them down by itself between two events. A phone that
    leaves ends the stream, which holds nothing to clean.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    runtime = get_runtime()

    async def source() -> StateOut:
        # The state of the loop, kept in memory, or built now if the loop is late: this reads the database.
        return await sync_to_async(current_state)(runtime)

    async with aclosing(state_stream(source)) as states:
        async for state in states:
            yield state
