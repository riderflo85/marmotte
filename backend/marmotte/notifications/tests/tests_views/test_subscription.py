import base64
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone

APPLE_ENDPOINT = "https://web.push.apple.com/abc"


def _b64url(data: bytes) -> str:
    """Return ``data`` in base64url without ``=``, as browsers write the keys of a subscription."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _p256dh(fill: int = 1) -> str:
    """Return a browser public key of the right form (0x04 then 64 bytes); ``fill`` tells the keys apart."""
    return _b64url(b"\x04" + bytes([fill]) * 64)


def _auth(fill: int = 1) -> str:
    """Return a browser authentication secret of the right form (16 bytes); ``fill`` tells the secrets apart."""
    return _b64url(bytes([fill]) * 16)


def _body(
    name: str = "iPhone", endpoint: str = APPLE_ENDPOINT, p256dh: str | None = None, auth: str | None = None
) -> dict[str, Any]:
    """Return the JSON a phone sends to subscribe."""
    keys = {"p256dh": _p256dh() if p256dh is None else p256dh, "auth": _auth() if auth is None else auth}
    return {"name": name, "endpoint": endpoint, "keys": keys}


@pytest.mark.django_db
class TestSubscriptionView:
    def test_creates_then_updates_a_subscription(self, phone_client: Client) -> None:
        """The first POST creates the phone and its subscription (201), the next one refreshes them (200)."""
        # WHEN
        created = phone_client.post("/api/notifications/subscriptions", _body(), content_type="application/json")
        updated = phone_client.post(
            "/api/notifications/subscriptions",
            _body(name="iPhone de test", p256dh=_p256dh(2), auth=_auth(2)),
            content_type="application/json",
        )
        # THEN
        phone = Phone.objects.get(person=None)
        subscription = PushSubscription.objects.get()
        assert created.status_code == 201
        assert updated.status_code == 200
        assert created.json() == updated.json() == {"phone_id": phone.pk, "receives_alerts": True}
        assert phone.name == "iPhone de test"
        assert (subscription.endpoint, subscription.p256dh, subscription.auth) == (
            APPLE_ENDPOINT,
            _p256dh(2),
            _auth(2),
        )

    def test_revalidates_an_invalid_subscription(self, phone_client: Client) -> None:
        """A phone that subscribes again after the push service refused it becomes a valid recipient again."""
        # GIVEN
        phone = make_phone("iPhone", endpoint=APPLE_ENDPOINT)
        PushSubscription.objects.filter(phone=phone).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        response = phone_client.post("/api/notifications/subscriptions", _body(), content_type="application/json")
        # THEN
        subscription = PushSubscription.objects.get()
        assert response.status_code == 200
        assert response.json() == {"phone_id": phone.pk, "receives_alerts": True}
        assert subscription.invalid_at is None
        assert subscription.invalid_reason == ""

    def test_reports_whether_the_phone_receives_the_alerts(self, phone_client: Client) -> None:
        """A phone muted by the parents stays muted when it subscribes again, and the answer says so."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False, endpoint=APPLE_ENDPOINT)
        # WHEN
        response = phone_client.post("/api/notifications/subscriptions", _body(), content_type="application/json")
        # THEN
        assert response.status_code == 200
        assert response.json() == {"phone_id": phone.pk, "receives_alerts": False}

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://192.168.1.10/x",
            "http://fcm.googleapis.com/x",
            "https://evil.example/web.push.apple.com",
            "https://evil.example\\.push.apple.com/x",
            "https://127.0.0.1\\.push.apple.com/x",
            "https://[::1%25.push.apple.com]/x",
        ],
    )
    def test_rejects_non_push_hosts(self, phone_client: Client, endpoint: str) -> None:
        """An endpoint that is not a push service is refused (422), nothing is written, and it is not echoed."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(endpoint=endpoint), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert endpoint not in response.content.decode()
        assert not Phone.objects.filter(person=None).exists()
        assert not PushSubscription.objects.exists()

    def test_rejects_a_too_long_name(self, phone_client: Client) -> None:
        """A phone name of more than 40 characters is refused (422)."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(name="x" * 41), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert not Phone.objects.filter(person=None).exists()

    def test_rejects_a_too_long_endpoint(self, phone_client: Client) -> None:
        """An endpoint of more than 2048 characters is refused (422), and the answer does not repeat it."""
        # GIVEN
        endpoint = "https://web.push.apple.com/" + "a" * 2048
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(endpoint=endpoint), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert "web.push.apple.com" not in response.content.decode()
        assert not Phone.objects.filter(person=None).exists()

    @pytest.mark.parametrize(
        ("p256dh", "auth"),
        [
            pytest.param("client-key", None, id="p256dh-not-a-key"),
            pytest.param("", None, id="p256dh-empty"),
            pytest.param(_b64url(b"\x04" + bytes(10)), None, id="p256dh-of-the-wrong-length"),
            pytest.param(_b64url(b"\x02" + bytes(64)), None, id="p256dh-not-uncompressed"),
            pytest.param(_p256dh()[:40] + " " + _p256dh()[40:], None, id="p256dh-with-a-space"),
            pytest.param(_p256dh()[:40] + "+" + _p256dh()[41:], None, id="p256dh-in-plain-base64"),
            pytest.param(None, "", id="auth-empty"),
            pytest.param(None, _b64url(bytes(8)), id="auth-of-the-wrong-length"),
            pytest.param(None, "auth secret!", id="auth-not-base64url"),
        ],
    )
    def test_rejects_unusable_keys(self, phone_client: Client, p256dh: str | None, auth: str | None) -> None:
        """Keys that cannot encrypt a message are refused (422), nothing is written, and the endpoint is not echoed."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(p256dh=p256dh, auth=auth), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert "unusable subscription keys" in response.json()["detail"]
        assert APPLE_ENDPOINT not in response.content.decode()
        assert not Phone.objects.filter(person=None).exists()
        assert not PushSubscription.objects.exists()

    def test_unusable_keys_leave_the_known_subscription_as_it_is(self, phone_client: Client) -> None:
        """A refused refresh does not change what the phone is subscribed with."""
        # GIVEN
        phone_client.post("/api/notifications/subscriptions", _body(), content_type="application/json")
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions",
            _body(name="Other", p256dh="client-key", auth=_auth(2)),
            content_type="application/json",
        )
        # THEN
        subscription = PushSubscription.objects.select_related("phone").get()
        assert response.status_code == 422
        assert (subscription.p256dh, subscription.auth, subscription.phone.name) == (_p256dh(), _auth(), "iPhone")

    @pytest.mark.parametrize("name", [" ", "   ", "\t\n"])
    def test_rejects_a_blank_name(self, phone_client: Client, name: str) -> None:
        """A name that is empty once its spaces are stripped is refused (422)."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(name=name), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert not Phone.objects.filter(person=None).exists()

    def test_strips_the_name(self, phone_client: Client) -> None:
        """The spaces around the name of the phone are not kept."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(name="  iPhone \n"), content_type="application/json"
        )
        # THEN
        assert response.status_code == 201
        assert Phone.objects.get(person=None).name == "iPhone"

    def test_rejects_an_empty_name(self, phone_client: Client) -> None:
        """A phone must have a name (422)."""
        # WHEN
        response = phone_client.post(
            "/api/notifications/subscriptions", _body(name=""), content_type="application/json"
        )
        # THEN
        assert response.status_code == 422
        assert not Phone.objects.filter(person=None).exists()
