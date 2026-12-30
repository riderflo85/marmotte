import base64
import io
import json
import logging
import os
import threading
import time
from datetime import UTC
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import http_ece
import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from py_vapid import Vapid
from py_vapid import Vapid01
from pytest_django import Settings
from pywebpush import WebPushException
from requests.adapters import HTTPAdapter
from urllib3.util import Timeout

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import sent_result
from marmotte.notifications.utils import push
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.push import RAISED_ERROR_MAX_CHARS
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import PywebpushSender
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.push import outcome_for_status
from marmotte.notifications.utils.push import send_or_retry
from marmotte.notifications.utils.texts import notification_content
from marmotte.notifications.utils.vapid import VAPID_KEY_FILE
from marmotte.notifications.utils.vapid import load_or_create_vapid_key

EVENT_AT = datetime(2026, 1, 15, 13, 32, tzinfo=UTC)
"""A winter event: 14:32 in Paris."""
DEVICE_ID = "QGxDeviceIdentifier"
"""The part of the endpoint that identifies the phone: it must never show in an error."""
PHONE_P256DH = "B" + "A" * 86
"""A browser public key of the right form (65 bytes, 0x04 first): enough where webpush is replaced."""
PHONE_AUTH = "A" * 22
"""A browser authentication secret of the right form (16 bytes)."""
TARGET = PushTarget(endpoint=f"https://web.push.apple.com/{DEVICE_ID}", p256dh=PHONE_P256DH, auth=PHONE_AUTH)
"""A subscription of an iPhone."""
PUSH_LOGGER = "marmotte.test.push"
"""Logger given to ``send_or_retry`` by its tests."""


def _response(status: int, body: str = "", headers: dict[str, str] | None = None) -> requests.Response:
    """Return an HTTP response of a push service, as requests builds it."""
    response = requests.Response()
    response.status_code = status
    response.reason = HTTPStatus(status).phrase
    response.headers.update(headers or {})
    response._content = body.encode()
    return response


class FakeWebpush:
    """Stands for ``pywebpush.webpush``: records each call, then answers or raises like the push service would."""

    def __init__(self, answer: requests.Response | Exception | None = None) -> None:
        self.answer = answer if answer is not None else _response(201)
        self.calls: list[dict[str, object]] = []

    def __call__(self, **kwargs: object) -> requests.Response:
        claims = kwargs["vapid_claims"]
        assert isinstance(claims, dict)
        # Recorded as received: pywebpush then writes "aud" and "exp" into the dictionary it was given.
        self.calls.append({**kwargs, "vapid_claims": dict(claims)})
        claims |= {"aud": "https://web.push.apple.com", "exp": 1}
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class FakePost:
    """Stands for ``requests.Session.post``: records the HTTP request that the real pywebpush makes, and answers 201.

    Set on the class, it receives no session: an object, unlike a function, is not bound to the instance.
    """

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, object]]] = []

    def __call__(self, url: str, **kwargs: object) -> requests.Response:
        self.requests.append((url, kwargs))
        return _response(201)


class FakeAdapterSend:
    """Stands for ``HTTPAdapter.send``: records each request that would leave the Pi, and answers like a push service.

    The first request gets ``first_status`` (with a ``Location`` towards another host when it is a redirect), any other
    gets 201: a client that follows a redirect would be seen making a second request.
    """

    def __init__(self, first_status: int, location: str = "") -> None:
        self.urls: list[str] = []
        self._first_status = first_status
        self._location = location

    def __call__(self, request: requests.PreparedRequest, **kwargs: object) -> requests.Response:
        assert request.url is not None
        self.urls.append(request.url)
        first = len(self.urls) == 1
        headers = {"Location": self._location} if first and self._location else None
        response = _response(self._first_status if first else 201, headers=headers)
        response.url = request.url
        response.request = request
        response.raw = io.BytesIO()
        return response


class ForgetfulPushService(BaseHTTPRequestHandler):
    """A push service that takes one message per connection, then drops the connection without an answer.

    A kept connection behaves this way once the network has forgotten it: the client sees it open until it writes to it.
    One instance serves one connection.
    """

    protocol_version = "HTTP/1.1"  # Keeps the connection open after the first answer.
    answered = False

    def do_POST(self) -> None:
        if self.answered:
            self.close_connection = True
            return
        self.answered = True
        self.send_response(HTTPStatus.CREATED)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        """Keep the test output clean."""


def _b64url(data: bytes) -> str:
    """Return ``data`` in base64url without ``=``, as browsers write the keys of a subscription."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    """Return the bytes of a base64url text written without ``=``."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _phone_public_key() -> str:
    """Return the public key of a new phone, as its browser gives it: uncompressed P-256 point in base64url."""
    point = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    return _b64url(point)


def _alert() -> PushMessage:
    """Return the message of a cry alert."""
    return build_message(uuid4(), notification_content(NotificationKind.CRY, EVENT_AT), settings.APP_URL)


@pytest.fixture
def sender(tmp_path: Path) -> PywebpushSender:
    """A real sender, with a VAPID key of its own."""
    return PywebpushSender(load_or_create_vapid_key(tmp_path), settings.APP_URL)


class TestOutcomeForStatus:
    @pytest.mark.parametrize(
        ("status", "outcome"),
        [
            (201, SendOutcome.SENT),
            (200, SendOutcome.SENT),
            (202, SendOutcome.SENT),
            (404, SendOutcome.GONE),
            (410, SendOutcome.GONE),
            (400, SendOutcome.FAILED),
            (413, SendOutcome.FAILED),
            (301, SendOutcome.FAILED),
            (307, SendOutcome.FAILED),
            (403, SendOutcome.RETRY),
            (429, SendOutcome.RETRY),
            (500, SendOutcome.RETRY),
            (503, SendOutcome.RETRY),
        ],
    )
    def test_maps_the_http_status(self, status: int, outcome: SendOutcome) -> None:
        """Each HTTP status of the push service gives what to do with the delivery."""
        # WHEN
        result = outcome_for_status(status)
        # THEN
        assert result == outcome


@pytest.mark.django_db
class TestPushTarget:
    def test_of_copies_the_subscription(self) -> None:
        """The target of a subscription has its endpoint and its keys."""
        # GIVEN
        phone = make_phone(endpoint="https://web.push.apple.com/abc")
        # WHEN
        target = PushTarget.of(PushSubscription.objects.get(phone=phone))
        # THEN
        assert target == PushTarget(endpoint="https://web.push.apple.com/abc", p256dh="client-key", auth="auth-secret")


class _Raising:
    """A ``PushSender`` whose every send raises ``error``."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Raise the error."""
        raise self._error


class TestSendOrRetry:
    def test_returns_what_the_sender_returns(self, caplog: pytest.LogCaptureFixture) -> None:
        """A sender that answers is not touched: its result comes back as it is, and nothing is logged."""
        # GIVEN
        sender = FakePushSender()
        # WHEN
        with caplog.at_level(logging.DEBUG, logger=PUSH_LOGGER):
            result = send_or_retry(sender, TARGET, _alert(), logging.getLogger(PUSH_LOGGER), "alert=1")
        # THEN
        assert result == sent_result()
        assert len(sender.sent) == 1
        assert caplog.records == []

    def test_an_error_becomes_a_retry_without_the_endpoint(self, caplog: pytest.LogCaptureFixture) -> None:
        """An error raised by the sender is logged with its description, and the delivery is tried again."""
        # GIVEN
        sender = _Raising(RuntimeError(f"connection to {TARGET.endpoint} lost"))
        # WHEN
        with caplog.at_level(logging.ERROR, logger=PUSH_LOGGER):
            result = send_or_retry(sender, TARGET, _alert(), logging.getLogger(PUSH_LOGGER), "alert=1 phone=7")
        # THEN
        [record] = caplog.records
        assert result.outcome == SendOutcome.RETRY
        assert result.http_status is None
        assert result.retry_after_s is None
        assert result.duration_s >= 0
        assert result.error == "RuntimeError: connection to web.push.apple.com lost"
        assert record.getMessage() == "Push attempt alert=1 phone=7 raised an unexpected error, tried again"
        assert record.exc_info is not None

    def test_cuts_a_long_error(self) -> None:
        """The text of the error is cut: it ends in the database and in the log, a bug may make it huge."""
        # GIVEN
        sender = _Raising(RuntimeError("x" * 1000))
        # WHEN
        result = send_or_retry(sender, TARGET, _alert(), logging.getLogger(PUSH_LOGGER), "alert=1")
        # THEN
        assert result.error == ("RuntimeError: " + "x" * 1000)[:RAISED_ERROR_MAX_CHARS]


class TestPywebpushSender:
    def test_passes_ttl_urgency_and_topic(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """The message goes out with its TTL, its Urgency and Topic headers, the VAPID claims and the timeout."""
        # GIVEN
        webpush = FakeWebpush()
        monkeypatch.setattr(push, "webpush", webpush)
        message = _alert()
        # WHEN
        result = sender.send(TARGET, message)
        # THEN
        assert result.outcome == SendOutcome.SENT
        assert result.http_status == 201
        assert result.error == ""
        assert result.duration_s >= 0
        [call] = webpush.calls
        assert call["subscription_info"] == {
            "endpoint": TARGET.endpoint,
            "keys": {"p256dh": PHONE_P256DH, "auth": PHONE_AUTH},
        }
        assert call["data"] == message.payload
        assert call["ttl"] == 600
        assert call["headers"] == {"Urgency": "high", "Topic": message.topic}
        assert call["vapid_claims"] == {"sub": "https://marmotte.example"}
        assert isinstance(call["vapid_private_key"], Vapid01)
        assert isinstance(call["requests_session"], requests.Session)

    def test_the_send_limit_is_a_total(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """The 8 s limit covers the connection and the answer together, not each of them: a send ends within 10 s."""
        # GIVEN
        webpush = FakeWebpush()
        monkeypatch.setattr(push, "webpush", webpush)
        # WHEN
        sender.send(TARGET, _alert())
        # THEN
        [call] = webpush.calls
        timeout = call["timeout"]
        assert isinstance(timeout, Timeout)
        assert timeout.total == 8.0
        assert timeout.connect_timeout == 6.0

    def test_from_settings_loads_the_key_of_the_data_folder_and_the_subject(
        self, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The sender of the services signs with the VAPID key of ``DATA_DIR`` (made if missing) for the subject."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.VAPID_SUBJECT = "https://marmotte.example:8443/contact"
        webpush = FakeWebpush()
        monkeypatch.setattr(push, "webpush", webpush)
        # WHEN
        sender = PywebpushSender.from_settings()
        sender.send(TARGET, _alert())
        # THEN
        [call] = webpush.calls
        assert (tmp_path / VAPID_KEY_FILE).exists()
        assert call["vapid_claims"] == {"sub": "https://marmotte.example"}
        assert isinstance(call["vapid_private_key"], Vapid01)

    def test_from_settings_refuses_a_subject_that_cannot_sign(self, settings: Settings, tmp_path: Path) -> None:
        """A wrong ``VAPID_SUBJECT`` stops the start-up, as it does with the constructor."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.VAPID_SUBJECT = "https://marmotte"
        # WHEN / THEN
        with pytest.raises(ImproperlyConfigured, match="MARMOTTE_VAPID_SUBJECT"):
            PywebpushSender.from_settings()

    @pytest.mark.parametrize("app_url", ["https://marmotte.example:8443", "https://marmotte.example:8443/"])
    def test_subject_drops_the_port_of_the_app(
        self, app_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The sub of the VAPID tokens is the scheme and host of the app: py_vapid refuses a port."""
        # GIVEN
        webpush = FakeWebpush()
        monkeypatch.setattr(push, "webpush", webpush)
        sender = PywebpushSender(load_or_create_vapid_key(tmp_path), app_url)
        # WHEN
        sender.send(TARGET, _alert())
        # THEN
        [call] = webpush.calls
        assert call["vapid_claims"] == {"sub": "https://marmotte.example"}

    def test_gives_fresh_claims_to_each_send(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """The claims that pywebpush fills in for one push service never reach the next send."""
        # GIVEN
        webpush = FakeWebpush()
        monkeypatch.setattr(push, "webpush", webpush)
        sender.send(TARGET, _alert())
        # WHEN
        sender.send(PushTarget("https://fcm.googleapis.com/fcm/send/xyz", PHONE_P256DH, PHONE_AUTH), _alert())
        # THEN
        assert webpush.calls[1]["vapid_claims"] == {"sub": "https://marmotte.example"}

    def test_a_forgotten_connection_does_not_fail_the_next_send(
        self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A send does not depend on the connection of the one before, which the network may have forgotten."""
        # GIVEN
        with ThreadingHTTPServer(("127.0.0.1", 0), ForgetfulPushService) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def post_to_server(*, requests_session: requests.Session, **_: object) -> requests.Response:
                return requests_session.post(f"http://127.0.0.1:{server.server_port}/", timeout=5)

            monkeypatch.setattr(push, "webpush", post_to_server)
            # WHEN
            results = [sender.send(TARGET, _alert()) for _ in range(2)]
            server.shutdown()
        # THEN
        assert [(result.outcome, result.error) for result in results] == [(SendOutcome.SENT, "")] * 2

    def test_maps_webpush_exception_to_result(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """A refusal of the push service gives its status, and the delay it asks for in seconds."""
        # GIVEN
        refusal = _response(429, '{"reason":"TooManyRequests"}', {"Retry-After": "30"})
        monkeypatch.setattr(push, "webpush", FakeWebpush(WebPushException("Push failed", response=refusal)))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.RETRY
        assert result.http_status == 429
        assert result.retry_after_s == 30
        assert result.error == 'HTTP 429 Too Many Requests: {"reason":"TooManyRequests"}'

    @pytest.mark.parametrize("retry_after", ["Wed, 21 Oct 2026 07:28:00 GMT", "soon", "-5", "1.5", ""])
    def test_ignores_a_retry_after_that_is_not_seconds(
        self, retry_after: str, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only a whole number of seconds is kept from Retry-After: a date or anything else is left out."""
        # GIVEN
        refusal = _response(503, headers={"Retry-After": retry_after})
        monkeypatch.setattr(push, "webpush", FakeWebpush(WebPushException("Push failed", response=refusal)))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.RETRY
        assert result.http_status == 503
        assert result.retry_after_s is None

    def test_unknown_subscription_is_gone(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """A subscription that the push service no longer knows is gone, with the reason it gave."""
        # GIVEN
        refusal = _response(410, '{"reason":"Unregistered"}')
        monkeypatch.setattr(push, "webpush", FakeWebpush(WebPushException("Push failed", response=refusal)))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.GONE
        assert result.http_status == 410
        assert "Unregistered" in result.error

    def test_network_error_is_retried(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """A push service that cannot be reached is tried again later, without any HTTP status."""
        # GIVEN
        refusal = requests.ConnectionError(
            f"HTTPSConnectionPool(host='web.push.apple.com', port=443): Max retries exceeded with url: /{DEVICE_ID}"
        )
        monkeypatch.setattr(push, "webpush", FakeWebpush(refusal))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.RETRY
        assert result.http_status is None
        assert result.retry_after_s is None
        assert result.error == "ConnectionError (web.push.apple.com)"

    def test_error_never_shows_the_endpoint(self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch) -> None:
        """A push service that repeats the endpoint in its answer does not get it into the error."""
        # GIVEN
        refusal = _response(400, f"Bad request for {TARGET.endpoint}, token {DEVICE_ID}")
        monkeypatch.setattr(push, "webpush", FakeWebpush(WebPushException("Push failed", response=refusal)))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.FAILED
        assert DEVICE_ID not in result.error
        assert "web.push.apple.com" in result.error

    def test_real_pywebpush_encrypts_for_the_phone_and_signs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With the real pywebpush, the phone can decrypt the request, signed for the host of an app with a port."""
        # GIVEN
        phone_key = ec.generate_private_key(ec.SECP256R1())
        phone_point = phone_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        auth_secret = os.urandom(16)
        target = PushTarget(f"https://web.push.apple.com/{DEVICE_ID}", _b64url(phone_point), _b64url(auth_secret))
        vapid_key = load_or_create_vapid_key(tmp_path)
        sender = PywebpushSender(vapid_key, "https://marmotte.example:8443")
        post = FakePost()
        monkeypatch.setattr(requests.Session, "post", post)
        message = _alert()
        # WHEN
        result = sender.send(target, message)
        # THEN
        assert result.outcome == SendOutcome.SENT, result.error
        [(url, request)] = post.requests
        assert url == target.endpoint
        timeout = request["timeout"]
        assert isinstance(timeout, Timeout)
        assert timeout.total == 8.0
        headers = request["headers"]
        assert isinstance(headers, dict)
        assert headers["ttl"] == "600"
        assert headers["urgency"] == "high"
        assert headers["topic"] == message.topic
        assert headers["content-encoding"] == "aes128gcm"
        body = request["data"]
        assert isinstance(body, bytes)
        decrypted = http_ece.decrypt(body, private_key=phone_key, auth_secret=auth_secret, version="aes128gcm")
        assert decrypted.decode() == message.payload
        authorization = headers["authorization"]
        assert Vapid.verify(authorization)
        fields = dict(field.split("=", 1) for field in authorization.removeprefix("vapid ").split(","))
        assert fields["k"] == vapid_key.public_key
        claims = json.loads(_b64url_decode(fields["t"].split(".")[1]))
        assert claims["sub"] == "https://marmotte.example"
        assert claims["aud"] == "https://web.push.apple.com"
        assert claims["exp"] > time.time() + 11 * 3600

    def test_a_redirect_without_a_response_is_refused(
        self, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A redirect error that carries no response is still final, and names only the host of the push service."""
        # GIVEN
        monkeypatch.setattr(push, "webpush", FakeWebpush(requests.TooManyRedirects("Exceeded 0 redirects.")))
        # WHEN
        result = sender.send(TARGET, _alert())
        # THEN
        assert result.outcome == SendOutcome.FAILED
        assert result.http_status is None
        assert result.error == "push service answered a redirect (from web.push.apple.com), not followed"

    @pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
    def test_a_redirect_is_refused_not_followed(
        self, status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A push service that redirects is not followed to another host: one request, FAILED, no address shown."""
        # GIVEN
        phone_key = ec.generate_private_key(ec.SECP256R1())
        phone_point = phone_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        target = PushTarget(f"https://web.push.apple.com/{DEVICE_ID}", _b64url(phone_point), _b64url(os.urandom(16)))
        adapter_send = FakeAdapterSend(status, location="https://evil.example/collect")
        monkeypatch.setattr(HTTPAdapter, "send", adapter_send)
        sender = PywebpushSender(load_or_create_vapid_key(tmp_path), settings.APP_URL)
        # WHEN
        result = sender.send(target, _alert())
        # THEN
        assert adapter_send.urls == [target.endpoint]
        assert result.outcome == SendOutcome.FAILED
        assert result.http_status == status
        assert result.retry_after_s is None
        assert result.error == f"push service answered a redirect (HTTP {status} from web.push.apple.com), not followed"
        assert "evil.example" not in result.error
        assert DEVICE_ID not in result.error

    @pytest.mark.parametrize(
        ("p256dh", "auth"),
        [
            pytest.param("client-key", _b64url(bytes(16)), id="not-a-key"),
            pytest.param("", _b64url(bytes(16)), id="empty"),
            pytest.param(_b64url(b"\x04" + bytes(10)), _b64url(bytes(16)), id="key-of-the-wrong-length"),
            pytest.param(_b64url(b"\x04" + bytes(64)), _b64url(bytes(16)), id="not-a-point-of-the-curve"),
            pytest.param(PHONE_P256DH[:40] + "+" + PHONE_P256DH[41:], _b64url(bytes(16)), id="not-base64url"),
            pytest.param(_phone_public_key(), "", id="empty-auth"),
            pytest.param(_phone_public_key(), _b64url(bytes(8)), id="auth-of-the-wrong-length"),
        ],
    )
    def test_unusable_subscription_keys_fail(
        self, p256dh: str, auth: str, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A subscription whose keys cannot be used fails at once, without any request."""
        # GIVEN
        post = FakePost()
        monkeypatch.setattr(requests.Session, "post", post)
        target = PushTarget(f"https://web.push.apple.com/{DEVICE_ID}", p256dh, auth)
        # WHEN
        result = sender.send(target, _alert())
        # THEN
        assert result.outcome == SendOutcome.FAILED
        assert result.http_status is None
        assert result.error
        assert post.requests == []

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://192.168.1.10/x",
            "http://web.push.apple.com/x",
            "https://evil.example\\.push.apple.com/x",
            "https://127.0.0.1\\.push.apple.com/x",
        ],
    )
    def test_endpoint_that_is_not_a_push_service_fails(
        self, endpoint: str, sender: PywebpushSender, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A row that did not come through the API cannot make the Pi call an arbitrary host: no request, FAILED."""
        # GIVEN
        webpush = FakeWebpush()
        post = FakePost()
        monkeypatch.setattr(push, "webpush", webpush)
        monkeypatch.setattr(requests.Session, "post", post)
        target = PushTarget(endpoint, PHONE_P256DH, PHONE_AUTH)
        # WHEN
        result = sender.send(target, _alert())
        # THEN
        assert result.outcome == SendOutcome.FAILED
        assert result.http_status is None
        assert result.error == "endpoint is not the address of a known push service"
        assert endpoint not in result.error
        assert webpush.calls == []
        assert post.requests == []

    @pytest.mark.parametrize("app_url", ["https://marmotte:8443", "marmotte.example:8443"])
    def test_refuses_an_app_url_that_cannot_sign(self, app_url: str, tmp_path: Path) -> None:
        """An address of the app that gives no valid VAPID subject stops the sender at once, naming the settings."""
        # GIVEN
        vapid_key = load_or_create_vapid_key(tmp_path)
        # WHEN / THEN
        with pytest.raises(ImproperlyConfigured, match="MARMOTTE_VAPID_SUBJECT, or MARMOTTE_APP_URL without it"):
            PywebpushSender(vapid_key, app_url)

    @pytest.mark.hardware
    def test_real_send(self) -> None:
        """A test notification reaches a real phone subscribed with the key of the data folder."""
        # GIVEN
        subscription = os.environ.get("MARMOTTE_TEST_PUSH_SUBSCRIPTION")
        if not subscription:
            pytest.skip("MARMOTTE_TEST_PUSH_SUBSCRIPTION is not set (JSON of a subscription made with this key)")
        data = json.loads(subscription)
        target = PushTarget(endpoint=data["endpoint"], p256dh=data["keys"]["p256dh"], auth=data["keys"]["auth"])
        sender = PywebpushSender(load_or_create_vapid_key(settings.DATA_DIR), settings.APP_URL)
        content = notification_content(NotificationKind.TEST, timezone.now())
        # WHEN
        result = sender.send(target, build_message(uuid4(), content, settings.APP_URL))
        # THEN
        assert result.outcome == SendOutcome.SENT, result.error
