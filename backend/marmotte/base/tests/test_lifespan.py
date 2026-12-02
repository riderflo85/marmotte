import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from marmotte.base.utils.lifespan import LifespanApp
from marmotte.base.utils.lifespan import Receive
from marmotte.base.utils.lifespan import Scope
from marmotte.base.utils.lifespan import Send


class Server:
    """The end of the ASGI protocol a test plays: it says what the application receives and keeps what it sends."""

    def __init__(self, *incoming: str) -> None:
        self.incoming = [{"type": kind} for kind in incoming]
        self.events: list[str] = []
        """What happened, in order: the callbacks called and the types of the messages sent."""
        self.sent: list[Mapping[str, Any]] = []

    async def receive(self) -> Mapping[str, Any]:
        return self.incoming.pop(0)

    async def send(self, message: Mapping[str, Any]) -> None:
        self.events.append(message["type"])
        self.sent.append(message)

    async def callback(self, name: str, error: Exception | None = None) -> None:
        """Stand for a start-up or shut-down callback: note that it was called, and raise ``error`` if given."""
        self.events.append(name)
        if error is not None:
            raise error


class Django:
    """A wrapped application that keeps the calls it gets."""

    def __init__(self) -> None:
        self.calls: list[Scope] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls.append(scope)


def _make_app(server: Server, django: Django, *, startup_error: Exception | None = None) -> LifespanApp:
    """Build the application on callbacks that note their calls in ``server.events``."""

    async def on_startup() -> None:
        await server.callback("startup", startup_error)

    async def on_shutdown() -> None:
        await server.callback("shutdown")

    return LifespanApp(django, on_startup, on_shutdown)


class TestLifespanApp:
    def test_startup_and_shutdown(self) -> None:
        """Each callback is called once, before its answer, in the order of the messages."""
        # GIVEN
        server = Server("lifespan.startup", "lifespan.shutdown")
        django = Django()
        app = _make_app(server, django)
        # WHEN
        asyncio.run(app({"type": "lifespan"}, server.receive, server.send))
        # THEN
        assert server.events == ["startup", "lifespan.startup.complete", "shutdown", "lifespan.shutdown.complete"]
        assert django.calls == []

    def test_startup_failure_is_reported(self) -> None:
        """A start-up that raises is answered by ``lifespan.startup.failed`` with the message, and nothing follows."""
        # GIVEN
        server = Server("lifespan.startup", "lifespan.shutdown")
        app = _make_app(server, Django(), startup_error=RuntimeError("no run folder"))
        # WHEN
        asyncio.run(app({"type": "lifespan"}, server.receive, server.send))
        # THEN
        assert server.sent == [{"type": "lifespan.startup.failed", "message": "no run folder"}]
        assert server.events == ["startup", "lifespan.startup.failed"]

    def test_shutdown_failure_is_reported(self) -> None:
        """A shut-down that raises is answered by ``lifespan.shutdown.failed`` with the message."""
        # GIVEN
        server = Server("lifespan.startup", "lifespan.shutdown")

        async def on_shutdown() -> None:
            raise RuntimeError("the loop is stuck")

        async def on_startup() -> None:
            return None

        app = LifespanApp(Django(), on_startup, on_shutdown)
        # WHEN
        asyncio.run(app({"type": "lifespan"}, server.receive, server.send))
        # THEN
        assert server.sent[-1] == {"type": "lifespan.shutdown.failed", "message": "the loop is stuck"}

    @pytest.mark.parametrize("kind", ["http", "websocket"])
    def test_http_goes_to_django(self, kind: str) -> None:
        """A request, which is not about the life of the server, goes to the wrapped application as it came."""
        # GIVEN
        server = Server()
        django = Django()
        app = _make_app(server, django)
        scope: Scope = {"type": kind, "path": "/api/health"}
        # WHEN
        asyncio.run(app(scope, server.receive, server.send))
        # THEN
        assert django.calls == [scope]
        assert server.events == []
