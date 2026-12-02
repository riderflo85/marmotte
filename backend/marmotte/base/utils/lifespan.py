"""The "lifespan" of an ASGI server: what runs when it starts and when it stops.

Django does not handle the ``lifespan`` messages of the ASGI protocol (``get_asgi_application()`` refuses that scope),
so ``LifespanApp`` wraps it: it answers them, and passes everything else to Django.
"""

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Mapping
from typing import Any

type Scope = dict[str, Any]
"""The scope of an ASGI connection: its ``type`` (``http``, ``websocket``, ``lifespan``) and what it is about."""
type Receive = Callable[[], Awaitable[Mapping[str, Any]]]
"""The way an ASGI application gets the next message of the server."""
type Send = Callable[[Mapping[str, Any]], Awaitable[None]]
"""The way an ASGI application sends a message to the server."""
type ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]
"""An ASGI application."""


class LifespanApp:
    """An ASGI application that runs ``on_startup`` and ``on_shutdown`` for the server, the rest goes to ``app``."""

    def __init__(
        self,
        app: ASGIApp,
        on_startup: Callable[[], Awaitable[None]],
        on_shutdown: Callable[[], Awaitable[None]],
    ) -> None:
        self._app = app
        self._on_startup = on_startup
        self._on_shutdown = on_shutdown

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Serve the ``lifespan`` scope; any other scope (HTTP, WebSocket) is left to the wrapped application."""
        if scope["type"] != "lifespan":
            await self._app(scope, receive, send)
            return
        while True:
            message = await receive()
            match message["type"]:
                case "lifespan.startup":
                    if not await self._answer("startup", self._on_startup, send):
                        return
                case "lifespan.shutdown":
                    await self._answer("shutdown", self._on_shutdown, send)
                    return

    @staticmethod
    async def _answer(step: str, callback: Callable[[], Awaitable[None]], send: Send) -> bool:
        """Run ``callback`` and tell the server how it went; return whether it went well.

        A callback that raises is not an error of the application: the server gets ``lifespan.<step>.failed`` with
        the message (the name of the error if it has none), and decides (Uvicorn stops).
        """
        try:
            await callback()
        except Exception as error:
            await send({"type": f"lifespan.{step}.failed", "message": str(error) or type(error).__name__})
            return False
        await send({"type": f"lifespan.{step}.complete"})
        return True
