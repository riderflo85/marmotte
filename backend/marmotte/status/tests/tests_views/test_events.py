import asyncio

import pytest
from django.test import AsyncClient
from django.test import Client

from marmotte.status.tests.fakes import install_runtime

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

    def test_is_documented(self, client: Client) -> None:
        """The OpenAPI schema lists the stream, with the state as the data of each event."""
        # WHEN
        response = client.get("/api/openapi.json")
        # THEN
        operation = response.json()["paths"]["/api/state/events"]["get"]
        schema = operation["responses"]["200"]["content"]["text/event-stream"]["schema"]
        assert operation["tags"] == ["status"]
        assert schema["properties"]["data"] == {"$ref": "#/components/schemas/StateOut"}
