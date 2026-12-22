"""The "lifespan" of an ASGI server: what runs when it starts and when it stops.

Django does not handle the ``lifespan`` messages of the ASGI protocol (``get_asgi_application()`` refuses that scope),
so ``LifespanApp`` wraps it: it answers them, and passes everything else to Django.
"""

from collections.abc import Awaitable
from collections.abc import Callable
from typing import Literal

from asgiref.typing import ASGI3Application
from asgiref.typing import ASGIReceiveCallable
from asgiref.typing import ASGISendCallable
from asgiref.typing import Scope


class LifespanApp:
    """An ASGI application that runs ``on_startup`` and ``on_shutdown`` for the server, the rest goes to ``app``."""

    def __init__(
        self,
        app: ASGI3Application,
        on_startup: Callable[[], Awaitable[None]],
        on_shutdown: Callable[[], Awaitable[None]],
    ) -> None:
        self._app = app
        self._on_startup = on_startup
        self._on_shutdown = on_shutdown

    async def __call__(self, scope: Scope, receive: ASGIReceiveCallable, send: ASGISendCallable) -> None:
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
    async def _answer(
        step: Literal["startup", "shutdown"], callback: Callable[[], Awaitable[None]], send: ASGISendCallable
    ) -> bool:
        """Run ``callback`` and tell the server how it went; return whether it went well.

        A callback that raises is not an error of the application: the server gets ``lifespan.<step>.failed`` with
        the message (the name of the error if it has none), and decides (Uvicorn stops).
        """
        # Each message is written out in full: asgiref types its "type" as a literal, which an f-string is not.
        try:
            await callback()
        except Exception as error:
            message = str(error) or type(error).__name__
            if step == "startup":
                await send({"type": "lifespan.startup.failed", "message": message})
            else:
                await send({"type": "lifespan.shutdown.failed", "message": message})
            return False
        if step == "startup":
            await send({"type": "lifespan.startup.complete"})
        else:
            await send({"type": "lifespan.shutdown.complete"})
        return True
