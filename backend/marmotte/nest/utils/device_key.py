"""The device key: how it is drawn, and the cookie that carries it."""

import secrets

from django.conf import settings
from django.http import HttpResponse

DEVICE_KEY_BYTES = 32
"""Random bytes of a device key."""
COOKIE_MAX_AGE_S = 31_536_000
"""Life of the cookie: a year, renewed each time the app reads the state."""


def make_device_key() -> str:
    """Draw the key of a new device."""
    return secrets.token_urlsafe(DEVICE_KEY_BYTES)


def set_device_cookie(response: HttpResponse, key: str) -> None:
    """Give ``key`` to the browser in a cookie that no script reads and no other site sends."""
    response.set_cookie(
        settings.DEVICE_COOKIE_NAME,
        key,
        max_age=COOKIE_MAX_AGE_S,
        path="/",
        secure=settings.DEVICE_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
    )
