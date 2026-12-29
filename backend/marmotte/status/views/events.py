from collections.abc import AsyncIterator
from contextlib import aclosing

from asgiref.sync import sync_to_async
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router
from ninja.streaming import SSE

from marmotte.nest.utils.auth import calling_phone
from marmotte.nest.utils.seen import touch_seen
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime
from marmotte.status.schemas import StateOut
from marmotte.status.utils.state import current_state
from marmotte.status.utils.stream import state_stream

router = Router(tags=["status"])


@router.get("", response=SSE[StateOut])
async def stream_state(request: HttpRequest) -> AsyncIterator[StateOut]:
    """Push the whole state of the babyphone as server-sent events: at once, at each change, and every 15 seconds.

    The durations (``…_remaining_s``) and the ages (``…age_s``) come from the last state of the loop of the web, at
    most 0.5 s old (2 s if the loop is late), and do not count as a change: the app follows them between two events. A
    phone that leaves ends the stream, which holds nothing to clean; a phone removed from the nest has it closed.
    """
    runtime = get_runtime()
    phone = calling_phone(request)

    async def source() -> StateOut:
        # The state of the loop, kept in memory, or built now if the loop is late: this reads the database.
        return await sync_to_async(current_state)(runtime)

    async def still_paired(state: StateOut) -> bool:
        # The state lists the devices of the nest: the database is asked only when this one is not in it, removed or
        # paired after that state was built.
        if any(listed.id == phone.pk for listed in state.recipients):
            return True
        return await Phone.objects.filter(pk=phone.pk).aexists()

    async with aclosing(state_stream(source, still_paired=still_paired)) as states:
        async for state in states:
            # An open stream is a sign of life; written once an hour at most.
            await sync_to_async(touch_seen)(phone, timezone.now())
            yield state
