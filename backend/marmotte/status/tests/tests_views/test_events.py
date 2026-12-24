import asyncio
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from asgiref.sync import sync_to_async
from django.test import AsyncClient
from django.test import Client
from django.utils import timezone

from marmotte.common.boot import BootReading
from marmotte.nest.models import Nest
from marmotte.nest.utils.reset import reset_nest
from marmotte.phones.models import Phone
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.utils.state import build_state
from marmotte.status.views import events as events_view

WAIT_TIMEOUT_S = 15.0
"""Longest wait for the first event, in seconds: a failing test does not hang."""


@pytest.mark.django_db(transaction=True)
class TestEventsView:
    def test_streams_state_as_sse(self, async_phone_client: AsyncClient) -> None:
        """GET /api/state/events answers as an event stream whose first event is the whole state, sent at once."""
        # GIVEN
        install_runtime()

        async def first_event() -> tuple[int, str, bytes]:
            response = await async_phone_client.get("/api/state/events")
            events = aiter(response.streaming_content)  # pyright: ignore[reportAttributeAccessIssue]
            try:
                chunk = await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
            finally:
                # Closes the wrapper of the test client only: the generators under it, down to the stream, are
                # finalised when asyncio.run ends (shutdown_asyncgens), as the server does when a phone leaves.
                await events.aclose()
            return response.status_code, response["Content-Type"], chunk

        # WHEN
        status_code, content_type, chunk = asyncio.run(first_event())
        # THEN
        assert status_code == 200
        assert content_type == "text/event-stream"
        assert chunk.startswith(b"data: {")
        assert b'"mode"' in chunk
        assert chunk.endswith(b"\n\n")

    def test_a_removed_phone_ends_the_stream(self, async_phone_client: AsyncClient, admin_phone: Phone) -> None:
        """A device removed while its stream is open has the stream closed."""
        # GIVEN
        install_runtime()

        async def scenario() -> list[bytes]:
            response = await async_phone_client.get("/api/state/events")
            events = aiter(response.streaming_content)  # pyright: ignore[reportAttributeAccessIssue]
            await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
            await Phone.all_objects.filter(pk=admin_phone.pk).aupdate(revoked_at=timezone.now())

            async def rest() -> list[bytes]:
                return [chunk async for chunk in events]

            return await asyncio.wait_for(rest(), WAIT_TIMEOUT_S)

        # WHEN
        after = asyncio.run(scenario())
        # THEN
        assert after == []

    def test_a_wipe_of_the_nest_ends_the_stream(self, async_phone_client: AsyncClient) -> None:
        """The wipe of the nest closes the streams that were open."""
        # GIVEN
        install_runtime()
        Nest.objects.create(name="Test burrow", security_code_hash="hash")

        async def scenario() -> list[bytes]:
            response = await async_phone_client.get("/api/state/events")
            events = aiter(response.streaming_content)  # pyright: ignore[reportAttributeAccessIssue]
            await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
            await sync_to_async(reset_nest)(BootReading(boot_id="b", uptime_s=100.0))

            async def rest() -> list[bytes]:
                return [chunk async for chunk in events]

            return await asyncio.wait_for(rest(), WAIT_TIMEOUT_S)

        # WHEN
        after = asyncio.run(scenario())
        # THEN
        assert after == []

    def test_an_open_stream_is_a_sign_of_life(
        self, async_phone_client: AsyncClient, admin_phone: Phone, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A state sent hours after the authentication writes the sign of life again."""
        # GIVEN
        install_runtime()
        later = timezone.now() + timedelta(hours=2)
        # The clock of the view only: the authentication keeps the real one.
        monkeypatch.setattr(events_view, "timezone", SimpleNamespace(now=lambda: later))

        async def first_event() -> None:
            response = await async_phone_client.get("/api/state/events")
            events = aiter(response.streaming_content)  # pyright: ignore[reportAttributeAccessIssue]
            try:
                await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
            finally:
                await events.aclose()

        # WHEN
        asyncio.run(first_event())
        # THEN
        admin_phone.refresh_from_db()
        assert admin_phone.last_seen_at == later

    def test_a_phone_paired_after_the_last_state_keeps_its_stream(
        self, async_phone_client: AsyncClient, admin_phone: Phone
    ) -> None:
        """A state built before the pairing does not list the device: the database is asked before closing."""
        # GIVEN
        runtime = install_runtime()
        runtime.latest_state = build_state(runtime).model_copy(update={"recipients": []})
        runtime.latest_at_s = time.monotonic()

        async def first_event() -> bytes:
            response = await async_phone_client.get("/api/state/events")
            events = aiter(response.streaming_content)  # pyright: ignore[reportAttributeAccessIssue]
            try:
                return await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
            finally:
                await events.aclose()

        # WHEN
        chunk = asyncio.run(first_event())
        # THEN
        assert b'"recipients": []' in chunk or b'"recipients":[]' in chunk

    def test_is_documented(self, client: Client) -> None:
        """The OpenAPI schema lists the stream, with the state as the data of each event."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        operation = response.json()["paths"]["/api/state/events"]["get"]
        schema = operation["responses"]["200"]["content"]["text/event-stream"]["schema"]
        assert operation["tags"] == ["status"]
        assert schema["properties"]["data"] == {"$ref": "#/components/schemas/StateOut"}
