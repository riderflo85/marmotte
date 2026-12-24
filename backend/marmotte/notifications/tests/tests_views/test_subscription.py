import base64
from typing import Any

import pytest
from django.db import transaction
from django.test import Client
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.subscriptions import subscribe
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


def _body(endpoint: str = APPLE_ENDPOINT, p256dh: str | None = None, auth: str | None = None) -> dict[str, Any]:
    """Return the JSON a phone sends to subscribe."""
    keys = {"p256dh": _p256dh() if p256dh is None else p256dh, "auth": _auth() if auth is None else auth}
    return {"endpoint": endpoint, "keys": keys}


OTHER_ENDPOINT = "https://web.push.apple.com/def"


def _subscribe(client: Client, body: dict[str, Any]) -> Any:  # noqa: ANN401
    return client.post("/api/notifications/subscriptions", body, "application/json")


@pytest.mark.django_db
class TestSubscriptionView:
    def test_creates_then_updates_a_subscription(self, phone_client: Client, admin_phone: Phone) -> None:
        """The first POST subscribes the calling device (201), the next one refreshes its keys (200)."""
        # WHEN
        created = _subscribe(phone_client, _body())
        updated = _subscribe(phone_client, _body(p256dh=_p256dh(2), auth=_auth(2)))
        # THEN
        subscription = PushSubscription.objects.get()
        assert (created.status_code, updated.status_code) == (201, 200)
        assert created.json() == updated.json() == {"phone_id": admin_phone.pk, "receives_alerts": True}
        assert subscription.phone_id == admin_phone.pk
        assert Phone.objects.count() == 1
        assert (subscription.endpoint, subscription.p256dh, subscription.auth) == (
            APPLE_ENDPOINT,
            _p256dh(2),
            _auth(2),
        )

    def test_sending_it_again_leaves_the_choice_of_the_alerts(self, phone_client: Client, admin_phone: Phone) -> None:
        """A device muted after its first subscription stays muted when it sends it again."""
        # GIVEN
        _subscribe(phone_client, _body())
        Phone.objects.filter(pk=admin_phone.pk).update(receives_alerts=False)
        # WHEN
        response = _subscribe(phone_client, _body())
        # THEN
        assert response.json() == {"phone_id": admin_phone.pk, "receives_alerts": False}

    def test_a_new_address_replaces_the_one_of_the_device(self, phone_client: Client, admin_phone: Phone) -> None:
        """A browser that renews its subscription keeps one row, and its choice (200)."""
        # GIVEN
        _subscribe(phone_client, _body())
        Phone.objects.filter(pk=admin_phone.pk).update(receives_alerts=False)
        PushSubscription.objects.update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        response = _subscribe(phone_client, _body(endpoint=OTHER_ENDPOINT))
        # THEN
        subscription = PushSubscription.objects.get()
        assert response.status_code == 200
        assert response.json() == {"phone_id": admin_phone.pk, "receives_alerts": False}
        assert (subscription.endpoint, subscription.invalid_at) == (OTHER_ENDPOINT, None)

    def test_revalidates_an_invalid_subscription(self, phone_client: Client, admin_phone: Phone) -> None:
        """A device that subscribes again after the push service refused it is valid again."""
        # GIVEN
        _subscribe(phone_client, _body())
        PushSubscription.objects.update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        response = _subscribe(phone_client, _body())
        # THEN
        subscription = PushSubscription.objects.get()
        assert response.status_code == 200
        assert (subscription.invalid_at, subscription.invalid_reason) == (None, "")

    @pytest.mark.parametrize("old_receives", [True, False])
    def test_an_old_device_of_the_same_person_is_removed(
        self, phone_client: Client, admin_phone: Phone, old_receives: bool
    ) -> None:
        """The same phone paired twice: the old line loses the address and leaves, with no notification."""
        # GIVEN
        old = make_phone("Old", receives_alerts=old_receives, endpoint=APPLE_ENDPOINT, person=admin_phone.person)
        # WHEN
        response = _subscribe(phone_client, _body())
        # THEN
        old = Phone.all_objects.get(pk=old.pk)
        assert response.status_code == 201
        assert response.json() == {"phone_id": admin_phone.pk, "receives_alerts": True}
        assert old.revoked_at is not None
        assert old.receives_alerts is False
        assert PushSubscription.objects.get().phone_id == admin_phone.pk
        assert Notification.objects.count() == 0

    def test_the_muted_caller_takes_over_the_alerts_of_the_address(
        self, phone_client: Client, admin_phone: Phone
    ) -> None:
        """Whoever was alerted at that address still is, even a caller that was muted with another subscription."""
        # GIVEN
        _subscribe(phone_client, _body(endpoint=OTHER_ENDPOINT))
        Phone.objects.filter(pk=admin_phone.pk).update(receives_alerts=False)
        old = make_phone("Old", endpoint=APPLE_ENDPOINT, person=admin_phone.person)
        now = timezone.now()
        waiting = enqueue(NotificationKind.TEST, now, now=now, to=[old])
        # WHEN
        response = _subscribe(phone_client, _body())
        # THEN
        subscription = PushSubscription.objects.get()
        assert response.status_code == 200
        assert response.json() == {"phone_id": admin_phone.pk, "receives_alerts": True}
        assert (subscription.phone_id, subscription.endpoint) == (admin_phone.pk, APPLE_ENDPOINT)
        # What waited for the address still goes there.
        assert Delivery.objects.get(notification=waiting).subscription_id == subscription.pk

    def test_an_address_of_another_person_moves_without_removing_their_device(
        self, phone_client: Client, admin_phone: Phone
    ) -> None:
        """The device of the other person stays in the nest, and is no recipient without a subscription."""
        # GIVEN
        other = make_phone("Other", endpoint=APPLE_ENDPOINT)
        # WHEN
        response = _subscribe(phone_client, _body())
        # THEN
        other.refresh_from_db()
        assert response.json() == {"phone_id": admin_phone.pk, "receives_alerts": True}
        assert other.revoked_at is None
        assert other.receives_alerts is False
        assert PushSubscription.objects.get().phone_id == admin_phone.pk

    @pytest.mark.parametrize("has_own", [True, False])
    @pytest.mark.parametrize("same_person", [True, False])
    def test_the_address_of_a_removed_device_passes_and_the_device_stays_removed(
        self, phone_client: Client, admin_phone: Phone, same_person: bool, has_own: bool
    ) -> None:
        """Nothing of the removed device comes back; what waits for the browser still goes, but not « removed »."""
        # GIVEN
        if has_own:
            _subscribe(phone_client, _body(endpoint=OTHER_ENDPOINT))
        old = make_phone("Old", endpoint=APPLE_ENDPOINT, person=admin_phone.person if same_person else None)
        now = timezone.now()
        waiting = enqueue(NotificationKind.CRY, now, now=now, to=[old])
        with transaction.atomic():
            revoke_phone(old, now, notify=NotificationKind.DEVICE_REMOVED)
        removed_at = Phone.all_objects.get(pk=old.pk).revoked_at
        # WHEN
        _subscribe(phone_client, _body())
        # THEN
        old = Phone.all_objects.get(pk=old.pk)
        subscription = PushSubscription.objects.get()
        assert (subscription.phone_id, subscription.endpoint) == (admin_phone.pk, APPLE_ENDPOINT)
        assert (old.revoked_at, old.receives_alerts, old.key_hash) == (removed_at, False, None)
        assert list(Delivery.objects.values_list("notification_id", "subscription_id")) == [
            (waiting.pk, subscription.pk)
        ]

    @pytest.mark.parametrize("status", [DeliveryStatus.GONE, DeliveryStatus.FAILED, DeliveryStatus.EXPIRED])
    def test_what_still_waits_for_the_address_wins_over_a_failure_on_the_old_one(
        self, phone_client: Client, admin_phone: Phone, status: DeliveryStatus
    ) -> None:
        """The same notification gave up on the caller's former address and waits for the one it takes back."""
        # GIVEN
        _subscribe(phone_client, _body(endpoint=OTHER_ENDPOINT))
        old = make_phone("Old", endpoint=APPLE_ENDPOINT, person=admin_phone.person)
        now = timezone.now()
        alert = enqueue(NotificationKind.CRY, now, now=now, to=[old, admin_phone])
        Delivery.objects.filter(subscription__phone=admin_phone).update(status=status)
        # WHEN
        _subscribe(phone_client, _body())
        # THEN
        delivery = Delivery.objects.get(notification=alert)
        assert delivery.status == DeliveryStatus.PENDING
        assert delivery.subscription_id == PushSubscription.objects.get().pk

    def test_a_device_removed_meanwhile_is_not_paired(self, admin_phone: Phone) -> None:
        """Removed between its authentication and the write: nothing is written."""
        # GIVEN
        with transaction.atomic():
            revoke_phone(Phone.objects.get(pk=admin_phone.pk), timezone.now(), notify=None)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            subscribe(admin_phone, APPLE_ENDPOINT, _p256dh(), _auth())
        assert refusal.value.code == RefusalCode.NOT_PAIRED
        assert not PushSubscription.objects.exists()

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
        assert not PushSubscription.objects.exists()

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
        assert not PushSubscription.objects.exists()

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
        assert not PushSubscription.objects.exists()

    def test_unusable_keys_leave_the_known_subscription_as_it_is(self, phone_client: Client) -> None:
        """A refused refresh does not change what the device is subscribed with."""
        # GIVEN
        _subscribe(phone_client, _body())
        # WHEN
        response = _subscribe(phone_client, _body(p256dh="client-key", auth=_auth(2)))
        # THEN
        subscription = PushSubscription.objects.get()
        assert response.status_code == 422
        assert (subscription.p256dh, subscription.auth) == (_p256dh(), _auth())
