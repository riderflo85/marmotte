"""Sending of a Web Push message to one subscription, behind the ``PushSender`` interface (D96).

``PywebpushSender`` sends for real with pywebpush; the tests use ``FakePushSender`` (``tests/fakes.py``). The endpoint
of a subscription identifies the phone: nothing here writes it in an error beyond its host.
"""

import base64
import logging
import re
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from typing import Self
from typing import cast
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from py_vapid import Vapid
from py_vapid import VapidException
from pywebpush import WebPushException
from pywebpush import webpush
from requests.adapters import HTTPAdapter
from urllib3.util import Timeout

from marmotte.notifications.models import PushSubscription
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.endpoints import is_push_service_endpoint
from marmotte.notifications.utils.push_connection import PushConnectionPool
from marmotte.notifications.utils.vapid import VapidKey
from marmotte.notifications.utils.vapid import load_or_create_vapid_key
from marmotte.notifications.utils.vapid import read_private_key

SEND_TIMEOUT_S = 8.0
"""Longest time of a send, the connection and the answer together, in seconds.

It is a total (``urllib3.util.Timeout(total=…)``), below the 10 s reservation of the delivery (``RESERVATION``): past
it, another sender takes the delivery over and sends it again (two copies on an iPhone). The DNS can make a send last
longer (``getaddrinfo`` has no timeout), but then nothing is sent. Each read of the answer can wait for the time left
again, so a push service that trickles bytes slowly can still exceed 8 s a little."""
CONNECTION_TIMEOUT_S = 6.0
"""Longest time to connect, in seconds: DNS, every address tried and TLS together (``PushConnection``).

Past it the message does not leave. Sent earlier, it leaves 2 s at least for the answer, without which a message that
arrived would be sent again. The addresses of a DNS that answers too late serve the next tries."""
RAISED_ERROR_MAX_CHARS = 300
"""Characters kept of the text of an error that a sender raised (``send_or_retry``): ``Delivery.last_error`` size."""
ERROR_BODY_MAX_CHARS = 200
"""Characters kept from the body of a refusal ({"reason":"BadJwtToken"} from Apple): enough to say why."""
P256DH_BYTES = 65
"""Length of the browser's public key: an uncompressed P-256 point, ``0x04`` then its two coordinates."""
AUTH_BYTES = 16
"""Length of the browser's authentication secret."""
BASE64URL_PATTERN = re.compile(r"[A-Za-z0-9_-]*={0,2}")
"""A base64url text, as the browsers write the keys of a subscription (with or without its ``=``)."""


@dataclass(frozen=True)
class PushTarget:
    """Where a message goes: the subscription of a phone, as the browser gave it."""

    endpoint: str
    """Address of the push service (Apple, Google, Mozilla) for this phone; it identifies the phone."""
    p256dh: str
    """Public key of the browser, in base64url: the message is encrypted for it."""
    auth: str
    """Authentication secret of the browser, in base64url."""

    @classmethod
    def of(cls, subscription: PushSubscription) -> Self:
        """Return the target of a stored subscription."""
        return cls(endpoint=subscription.endpoint, p256dh=subscription.p256dh, auth=subscription.auth)


@dataclass(frozen=True)
class PushMessage:
    """What is sent, and how the push service handles it."""

    payload: str
    """JSON content, encrypted for the phone: the declarative message (``payload.build_message``)."""
    urgency: Urgency
    """``Urgency`` header: ``high`` wakes the phone up at once."""
    ttl_s: int
    """``TTL`` header: how long the push service keeps the message for an unreachable phone, in seconds (never 0)."""
    topic: str
    """``Topic`` header: a message with the same topic, still waiting at the push service, is replaced by this one."""


class SendOutcome(StrEnum):
    """What a send gives, and so what to do with the delivery."""

    SENT = "sent"
    """The push service took the message."""
    RETRY = "retry"
    """Not sent this time (network, push service busy, token refused): try again later."""
    GONE = "gone"
    """The subscription no longer exists: never send to it again."""
    FAILED = "failed"
    """The message itself is refused: sending it again would not help."""


@dataclass(frozen=True)
class SendResult:
    """The result of one send."""

    outcome: SendOutcome
    """What to do with the delivery."""
    http_status: int | None
    """HTTP status of the push service; ``None`` when it gave none (network error, invalid subscription keys)."""
    retry_after_s: float | None
    """Delay asked by the push service (``Retry-After``, in seconds only), or ``None``."""
    duration_s: float
    """How long the send took, in seconds."""
    error: str = ""
    """Why it was not sent; empty when it was. Never holds the endpoint, only the host of the push service."""


def outcome_for_status(status: int) -> SendOutcome:
    """Return what an HTTP status of the push service means for the delivery.

    403 is tried again: a VAPID token signed by a clock still late (Pi just switched on, time not yet synchronised)
    is refused until the clock is right. A redirect (3xx) is final: it is never followed (the address was checked, not
    the one it points to), and a push service that redirects once would do it again.
    """
    match status:
        case 200 | 201 | 202:
            return SendOutcome.SENT
        case 404 | 410:
            return SendOutcome.GONE
        case 400 | 413:
            return SendOutcome.FAILED
        case _ if 300 <= status < 400:
            return SendOutcome.FAILED
        case _:
            return SendOutcome.RETRY


def vapid_subject(app_url: str) -> str:
    """Return the ``sub`` of the VAPID tokens: scheme and host of ``app_url``, without its port nor path.

    The ``sub`` only says who sends; py_vapid refuses an https address with a port (``https://marmotte.example:4443``).
    """
    parts = urlsplit(app_url)
    return f"{parts.scheme}://{parts.hostname}"


class PushSender(Protocol):
    """Sends one Web Push message to one subscription."""

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Send ``message`` to ``target``; a refusal or a network error is a result, not an exception."""
        ...


def send_or_retry(
    sender: PushSender, target: PushTarget, message: PushMessage, log: logging.Logger, description: str
) -> SendResult:
    """Send ``message`` with ``sender``; an error it raises becomes a ``RETRY`` result instead of stopping the sends.

    A sender reports a refusal or a network error as a result: an exception is a bug, or something nobody foresaw. It is
    logged by ``log`` with its traceback, the attempt being named by ``description`` (which holds no endpoint), and the
    send is tried again later, like a network error. The error text of the result has the endpoint removed and is cut
    at ``RAISED_ERROR_MAX_CHARS``.
    """
    started = time.monotonic()
    try:
        return sender.send(target, message)
    except Exception as error:
        log.exception("Push attempt %s raised an unexpected error, tried again", description)
        error_text = _without_endpoint(f"{type(error).__name__}: {error}", target)[:RAISED_ERROR_MAX_CHARS]
        return SendResult(SendOutcome.RETRY, None, None, time.monotonic() - started, error_text)


class PywebpushSender:
    """Sends with pywebpush, signed with the VAPID key of the babyphone; a new connection for each send."""

    def __init__(self, vapid_key: VapidKey, subject: str, timeout_s: float = SEND_TIMEOUT_S) -> None:
        """Load the private key once; ``subject`` is ``settings.VAPID_SUBJECT`` (the address of the app by default).

        The ``sub`` of the VAPID tokens is ``subject`` without its port nor path (``vapid_subject``); a ``subject``
        that gives no valid ``sub`` raises ``ImproperlyConfigured``.
        """
        self._vapid = Vapid(read_private_key(vapid_key.private_key_path))
        self._subject = vapid_subject(subject)
        try:
            # Signed once now: an address that py_vapid refuses stops the start-up instead of every send.
            self._vapid.sign({"sub": self._subject, "aud": "https://push.example"})
        except VapidException as error:
            raise ImproperlyConfigured(
                f"py_vapid refuses {self._subject} as the VAPID subject, taken from {subject} (MARMOTTE_VAPID_SUBJECT, "
                "or MARMOTTE_APP_URL without it): an https address whose host has a dot (or localhost) is expected."
            ) from error
        self._timeout_s = timeout_s

    @classmethod
    def from_settings(cls) -> Self:
        """Return the sender of the babyphone, from its settings: the VAPID key of ``DATA_DIR``, and ``VAPID_SUBJECT``.

        The key is created at the first call (``load_or_create_vapid_key``). Both services that send (notifications,
        detection) build their sender this way; a wrong ``VAPID_SUBJECT`` raises ``ImproperlyConfigured``.
        """
        return cls(load_or_create_vapid_key(settings.DATA_DIR), settings.VAPID_SUBJECT)

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Encrypt, sign and send ``message`` to ``target``, then say what the push service answered."""
        started = time.monotonic()
        # A row written another way than by the API must not make the Pi call an arbitrary host (SSRF).
        if not is_push_service_endpoint(target.endpoint):
            error_text = "endpoint is not the address of a known push service"
            return SendResult(SendOutcome.FAILED, None, None, time.monotonic() - started, error_text)
        unusable = unusable_keys(target.p256dh, target.auth)
        if unusable:
            # Checked here: pywebpush raises IndexError, not WebPushException, on an empty p256dh.
            return SendResult(SendOutcome.FAILED, None, None, time.monotonic() - started, unusable)
        try:
            # A new connection each time: a kept one looks open but may hang until the timeout (seen with Apple).
            with requests.Session() as session:
                # A redirect is never followed: the first one raises TooManyRedirects, before any request goes to the
                # address it points to (the endpoint was checked by ``is_push_service_endpoint``, that address was not).
                session.max_redirects = 0
                adapter = HTTPAdapter()
                adapter.poolmanager.pool_classes_by_scheme = {"https": PushConnectionPool}
                session.mount("https://", adapter)
                # A string only with curl=True.
                response = cast(
                    requests.Response,
                    webpush(
                        subscription_info={
                            "endpoint": target.endpoint,
                            "keys": {"p256dh": target.p256dh, "auth": target.auth},
                        },
                        data=message.payload,
                        vapid_private_key=self._vapid,
                        # A new dictionary each time: pywebpush writes the "aud" of this push service and "exp" into it.
                        vapid_claims={"sub": self._subject},
                        ttl=message.ttl_s,
                        headers={"Urgency": message.urgency.value, "Topic": message.topic},
                        # requests hands a Timeout to urllib3 as it is; pywebpush annotates the parameter as a float.
                        timeout=Timeout(total=self._timeout_s, connect=CONNECTION_TIMEOUT_S),  # pyright: ignore[reportArgumentType]
                        requests_session=session,
                    ),
                )
        except WebPushException as error:
            if isinstance(error.response, requests.Response):
                return _result_of(error.response, target, time.monotonic() - started)
            # Raised before sending: the keys of the subscription cannot be used.
            error_text = _without_endpoint(str(error.message), target)
            return SendResult(SendOutcome.FAILED, None, None, time.monotonic() - started, error_text)
        except requests.TooManyRedirects as error:
            # Raised by the session at the first redirect (max_redirects is 0); its response is the redirect itself.
            if isinstance(error.response, requests.Response):
                return _result_of(error.response, target, time.monotonic() - started)
            # Defensive: requests always attaches the response to this error, so this branch should not be reached. If
            # it ever is, ``http_status`` is None, which the logs of the processing and of the last resort read as a
            # local refusal although a request was made.
            error_text = _redirect_error(None, urlsplit(target.endpoint).hostname)
            return SendResult(SendOutcome.FAILED, None, None, time.monotonic() - started, error_text)
        except requests.RequestException as error:
            # The message of requests holds the whole address: only the host of the push service is kept.
            error_text = f"{type(error).__name__} ({urlsplit(target.endpoint).hostname})"
            return SendResult(SendOutcome.RETRY, None, None, time.monotonic() - started, error_text)
        except ValueError as error:
            # Safety net: a key of the right length that is still not a point of the curve.
            error_text = _without_endpoint(f"{type(error).__name__}: {error}", target)
            return SendResult(SendOutcome.FAILED, None, None, time.monotonic() - started, error_text)
        return _result_of(response, target, time.monotonic() - started)


def _result_of(response: requests.Response, target: PushTarget, duration_s: float) -> SendResult:
    """Return the result of an answer of the push service."""
    status = response.status_code
    outcome = outcome_for_status(status)
    if outcome == SendOutcome.SENT:
        return SendResult(outcome, status, None, duration_s)
    if 300 <= status < 400:
        # Neither the body nor the Location header: the address it points to is not the push service's.
        host = urlsplit(target.endpoint).hostname
        return SendResult(outcome, status, None, duration_s, _redirect_error(status, host))
    error = " ".join(part for part in (f"HTTP {status}", response.reason or "") if part)
    # Shortened after the endpoint is removed: a cut endpoint would no longer be found.
    body = _without_endpoint(response.text.strip(), target)[:ERROR_BODY_MAX_CHARS]
    if body:
        error += f": {body}"
    return SendResult(outcome, status, _retry_after_s(response), duration_s, error)


def _redirect_error(status: int | None, host: str | None) -> str:
    """Return the error of a redirect: its status and the host of the push service that sent it, nothing else."""
    answer = "push service answered a redirect"
    return f"{answer} (HTTP {status} from {host}), not followed" if status else f"{answer} (from {host}), not followed"


def unusable_keys(p256dh: str, auth: str) -> str:
    """Return why the keys of a subscription cannot encrypt a message, or ``""`` when they have the right form.

    Used when a phone subscribes, to refuse its keys at the door, and before each send. The reason never holds a key.
    """
    point = _b64url_decode(p256dh)
    if point is None or len(point) != P256DH_BYTES or point[0] != 0x04:
        return f"unusable subscription keys: p256dh is not an uncompressed P-256 point ({P256DH_BYTES} bytes)"
    secret = _b64url_decode(auth)
    if secret is None or len(secret) != AUTH_BYTES:
        return f"unusable subscription keys: auth is not a {AUTH_BYTES}-byte secret"
    return ""


def _b64url_decode(text: str) -> bytes | None:
    """Return the bytes of a base64url text, with or without its ``=``; ``None`` if it is not base64url."""
    # b64decode silently drops what is not in its alphabet (a space, a newline) and takes "+" and "/": checked first.
    if BASE64URL_PATTERN.fullmatch(text) is None:
        return None
    unpadded = text.rstrip("=")
    try:
        return base64.urlsafe_b64decode(unpadded + "=" * (-len(unpadded) % 4))
    except ValueError:  # binascii.Error: a length that no base64 text has
        return None


def _retry_after_s(response: requests.Response) -> float | None:
    """Return the ``Retry-After`` delay in seconds; an HTTP date, or anything else, gives ``None``."""
    value = response.headers.get("Retry-After", "").strip()
    return float(value) if value.isascii() and value.isdigit() else None


def _without_endpoint(text: str, target: PushTarget) -> str:
    """Return ``text`` with the endpoint replaced by its host, and the token of the phone at its end removed."""
    parts = urlsplit(target.endpoint)
    text = text.replace(target.endpoint, parts.hostname or "")
    token = parts.path.rsplit("/", 1)[-1]
    return text.replace(token, "…") if token else text
