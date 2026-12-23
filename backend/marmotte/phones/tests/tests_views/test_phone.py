import pytest
from django.test import Client

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone

UNKNOWN_ID = 9999
"""Identifier of a phone that does not exist."""


def _calling(admin_phone: Phone) -> dict[str, object]:
    """What the API gives of the device that calls, which is always in the list."""
    return {"id": admin_phone.pk, "name": "Admin phone", "receives_alerts": False, "subscription_valid": False}


@pytest.mark.django_db
class TestPhoneViews:
    def test_list(self, phone_client: Client, admin_phone: Phone) -> None:
        """GET /api/phones gives each phone by identifier, and whether its subscription can still receive."""
        # GIVEN
        recipient = make_phone("iPhone")
        muted = make_phone("Pixel", receives_alerts=False)
        invalid = make_phone("iPad")
        PushSubscription.objects.filter(phone=invalid).update(invalid_at="2026-11-30T14:32:00Z", invalid_reason="410")
        no_subscription = Phone.objects.create(name="Old phone", receives_alerts=True)
        # WHEN
        response = phone_client.get("/api/phones")
        # THEN
        assert response.status_code == 200
        assert response.json() == [
            _calling(admin_phone),
            {"id": recipient.pk, "name": "iPhone", "receives_alerts": True, "subscription_valid": True},
            {"id": muted.pk, "name": "Pixel", "receives_alerts": False, "subscription_valid": True},
            {"id": invalid.pk, "name": "iPad", "receives_alerts": True, "subscription_valid": False},
            {"id": no_subscription.pk, "name": "Old phone", "receives_alerts": True, "subscription_valid": False},
        ]

    def test_list_without_phone(self, phone_client: Client, admin_phone: Phone) -> None:
        """GET /api/phones gives only the calling device when no phone ever subscribed."""
        # WHEN
        response = phone_client.get("/api/phones")
        # THEN
        assert response.status_code == 200
        assert response.json() == [_calling(admin_phone)]

    def test_patch_changes_the_phone(self, phone_client: Client) -> None:
        """PATCH turns the alerts of a phone off, and gives the phone as it is now."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel")
        # WHEN
        response = phone_client.patch(
            f"/api/phones/{phone.pk}", {"receives_alerts": False}, content_type="application/json"
        )
        # THEN
        assert response.status_code == 200
        assert response.json() == {
            "id": phone.pk,
            "name": "iPhone",
            "receives_alerts": False,
            "subscription_valid": True,
        }
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_REMOVED).count() == 1

    def test_patch_returns_409_with_code(self, phone_client: Client) -> None:
        """PATCH refuses to mute the last recipient while the babyphone is in service (409 and its code)."""
        # GIVEN
        phone = make_phone("iPhone")
        state = ModeState.load()
        state.service = Service.SIESTE.value
        state.save()
        # WHEN
        response = phone_client.patch(
            f"/api/phones/{phone.pk}", {"receives_alerts": False}, content_type="application/json"
        )
        # THEN
        assert response.status_code == 409
        body = response.json()
        assert body["code"] == "last_recipient"
        assert isinstance(body["detail"], str)
        phone.refresh_from_db()
        assert phone.receives_alerts is True
        assert Notification.objects.count() == 0

    def test_patch_unknown_phone_is_404(self, phone_client: Client) -> None:
        """PATCH on a phone that does not exist answers 404 with an error that the app can read."""
        # WHEN
        response = phone_client.patch(
            f"/api/phones/{UNKNOWN_ID}", {"receives_alerts": False}, content_type="application/json"
        )
        # THEN
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"

    @pytest.mark.parametrize("body", [{}, {"receives_alerts": None}, {"receives_alerts": "maybe"}])
    def test_patch_rejects_a_missing_or_invalid_value(self, phone_client: Client, body: dict[str, object]) -> None:
        """PATCH needs a boolean ``receives_alerts`` (422), and changes nothing."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        response = phone_client.patch(f"/api/phones/{phone.pk}", body, content_type="application/json")
        # THEN
        assert response.status_code == 422
        phone.refresh_from_db()
        assert phone.receives_alerts is True

    def test_take_alerts(self, phone_client: Client, admin_phone: Phone) -> None:
        """POST take-alerts makes this phone the only recipient and gives every phone as it is now."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        other = make_phone("Pixel")
        # WHEN
        response = phone_client.post(f"/api/phones/{phone.pk}/take-alerts")
        # THEN
        assert response.status_code == 200
        assert response.json() == [
            _calling(admin_phone),
            {"id": phone.pk, "name": "iPhone", "receives_alerts": True, "subscription_valid": True},
            {"id": other.pk, "name": "Pixel", "receives_alerts": False, "subscription_valid": True},
        ]
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_ADDED).count() == 1
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_REMOVED).count() == 1

    def test_take_alerts_unknown_phone_is_404(self, phone_client: Client) -> None:
        """POST take-alerts on a phone that does not exist answers 404 and mutes nobody."""
        # GIVEN
        other = make_phone("Pixel")
        # WHEN
        response = phone_client.post(f"/api/phones/{UNKNOWN_ID}/take-alerts")
        # THEN
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"
        other.refresh_from_db()
        assert other.receives_alerts is True
