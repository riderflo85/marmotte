import asyncio
from typing import Any

import pytest
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.http import HttpRequest
from django.test import Client
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.nest.models import Nest
from marmotte.nest.utils.auth import calling_phone
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.phones.utils.edit import edit_phone
from marmotte.phones.views import phone as phone_view
from marmotte.status.tests.fakes import install_runtime

SAME_ORIGIN = {"sec-fetch-site": "same-origin"}
"""The header of a request of the app."""
UNKNOWN_ID = 9999
"""Identifier of a phone that does not exist."""


def _out(phone: Phone, receives_alerts: bool, subscription_valid: bool = True) -> dict[str, object]:
    """What the API gives of ``phone``."""
    phone.refresh_from_db()
    return {
        "id": phone.pk,
        "name": phone.name,
        "person_id": phone.person_id,
        "last_seen_at": phone.last_seen_at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "receives_alerts": receives_alerts,
        "subscription_valid": subscription_valid,
    }


def _calling(admin_phone: Phone) -> dict[str, object]:
    """What the API gives of the device that calls, which is always in the list."""
    return _out(admin_phone, False, False)


def _patch(client: Client, phone_id: int, body: dict[str, object]) -> Any:  # noqa: ANN401
    return client.patch(f"/api/phones/{phone_id}", body, content_type="application/json")


def _remove_after_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the calling device leave between its authentication and what the view does with it."""

    def removed(request: HttpRequest) -> Phone:
        phone = calling_phone(request)
        with transaction.atomic():
            revoke_phone(Phone.objects.get(pk=phone.pk), timezone.now(), notify=None)
        return phone

    monkeypatch.setattr(phone_view, "calling_phone", removed)


def _subscribe_caller(admin_phone: Phone, receives_alerts: bool = False) -> None:
    Phone.objects.filter(pk=admin_phone.pk).update(receives_alerts=receives_alerts)
    PushSubscription.objects.create(phone=admin_phone, endpoint="https://web.push.apple.com/admin")


def _in_service() -> None:
    state = ModeState.load()
    state.service = Service.SIESTE.value
    state.save()


@pytest.mark.django_db
class TestPhoneViews:
    def test_list(self, phone_client: Client, admin_phone: Phone) -> None:
        """GET /api/phones gives each phone by identifier, and whether its subscription can still receive."""
        # GIVEN
        recipient = make_phone("iPhone")
        muted = make_phone("Pixel", receives_alerts=False)
        invalid = make_phone("iPad")
        PushSubscription.objects.filter(phone=invalid).update(invalid_at="2026-11-30T14:32:00Z", invalid_reason="410")
        no_subscription = Phone.objects.create(name="Old phone", receives_alerts=True, person=admin_phone.person)
        # WHEN
        response = phone_client.get("/api/phones")
        # THEN
        assert response.status_code == 200
        assert response.json() == [
            _calling(admin_phone),
            _out(recipient, True),
            _out(muted, False),
            _out(invalid, True, False),
            _out(no_subscription, True, False),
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
        assert response.json() == _out(phone, False)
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

    @pytest.mark.parametrize("body", [{}, {"receives_alerts": None}, {"name": None}])
    def test_patch_without_a_value_changes_nothing(self, phone_client: Client, body: dict[str, object]) -> None:
        """An absent or null field is left as it is."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        response = _patch(phone_client, phone.pk, body)
        # THEN
        assert response.status_code == 200
        assert response.json() == _out(phone, True)
        assert phone.name == "iPhone"
        assert Notification.objects.count() == 0

    @pytest.mark.parametrize(
        "body", [{"receives_alerts": "maybe"}, {"name": "  "}, {"name": "x" * 41}, {"name": "Tab\nlet"}]
    )
    def test_patch_rejects_an_invalid_value(self, phone_client: Client, body: dict[str, object]) -> None:
        """A value that cannot be is refused (422), and changes nothing."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        response = _patch(phone_client, phone.pk, body)
        # THEN
        assert response.status_code == 422
        phone.refresh_from_db()
        assert (phone.name, phone.receives_alerts) == ("iPhone", True)

    def test_patch_renames_a_device_of_the_same_person(self, phone_client: Client, admin_phone: Phone) -> None:
        """A person renames any of their devices."""
        # GIVEN
        phone = make_phone("iPhone", person=admin_phone.person)
        # WHEN
        own = _patch(phone_client, admin_phone.pk, {"name": " Laptop "})
        other = _patch(phone_client, phone.pk, {"name": "Tablet"})
        # THEN
        assert (own.status_code, other.status_code) == (200, 200)
        assert (own.json()["name"], other.json()["name"]) == ("Laptop", "Tablet")

    def test_patch_refuses_to_rename_the_device_of_another_person(self, phone_client: Client) -> None:
        """Even the super admin does not rename it (403), and the rest of the request is not applied."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        response = _patch(phone_client, phone.pk, {"name": "Tablet", "receives_alerts": False})
        # THEN
        assert (response.status_code, response.json()["code"]) == (403, "admin_only")
        phone.refresh_from_db()
        assert (phone.name, phone.receives_alerts) == ("iPhone", True)

    def test_patch_is_all_or_nothing(self, phone_client: Client, admin_phone: Phone) -> None:
        """A refused alert change does not rename either."""
        # GIVEN
        phone = make_phone("iPhone", person=admin_phone.person)
        _in_service()
        # WHEN
        response = _patch(phone_client, phone.pk, {"name": "Tablet", "receives_alerts": False})
        # THEN
        assert response.status_code == 409
        phone.refresh_from_db()
        assert phone.name == "iPhone"

    def test_a_device_without_subscription_is_not_a_recipient_left(
        self, phone_client: Client, admin_phone: Phone
    ) -> None:
        """Muting the last subscribed device in service is refused, whatever a device without subscription says."""
        # GIVEN
        Phone.objects.filter(pk=admin_phone.pk).update(receives_alerts=True)
        phone = make_phone("iPhone")
        _in_service()
        # WHEN
        response = _patch(phone_client, phone.pk, {"receives_alerts": False})
        silent = _patch(phone_client, admin_phone.pk, {"receives_alerts": False})
        # THEN
        assert (response.status_code, response.json()["code"]) == (409, "last_recipient")
        # The device without subscription receives nothing: muting it takes nothing away.
        assert silent.status_code == 200

    def test_take_alerts(self, phone_client: Client, admin_phone: Phone) -> None:
        """POST take-alerts makes the calling device the only recipient and gives every device as it is now."""
        # GIVEN
        _subscribe_caller(admin_phone)
        other = make_phone("Pixel")
        # WHEN
        response = phone_client.post("/api/phones/take-alerts")
        # THEN
        assert response.status_code == 200
        assert response.json() == [_out(admin_phone, True), _out(other, False)]
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_ADDED).count() == 1
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_REMOVED).count() == 1

    def test_take_alerts_without_subscription_mutes_nobody_in_service(self, phone_client: Client) -> None:
        """A device that cannot be alerted does not take the alerts from those that can, in service."""
        # GIVEN
        other = make_phone("Pixel")
        _in_service()
        # WHEN
        response = phone_client.post("/api/phones/take-alerts")
        # THEN
        assert (response.status_code, response.json()["code"]) == (409, "last_recipient")
        other.refresh_from_db()
        assert other.receives_alerts is True
        assert Notification.objects.count() == 0

    def test_the_old_take_alerts_route_is_gone(self, phone_client: Client) -> None:
        """No device takes the alerts for another one."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        # WHEN
        response = phone_client.post(f"/api/phones/{phone.pk}/take-alerts")
        # THEN
        assert response.status_code == 404

    def test_a_caller_removed_meanwhile_edits_nothing(self, admin_phone: Phone) -> None:
        """Removed between its authentication and the write."""
        # GIVEN
        phone = make_phone("iPhone")
        with transaction.atomic():
            revoke_phone(Phone.objects.get(pk=admin_phone.pk), timezone.now(), notify=None)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            edit_phone(admin_phone, phone.pk, name=None, receives_alerts=False)
        assert refusal.value.code == RefusalCode.NOT_PAIRED

    @pytest.mark.parametrize("method", ["patch", "take-alerts"])
    def test_a_device_removed_after_its_authentication_is_401(
        self, phone_client: Client, monkeypatch: pytest.MonkeyPatch, method: str
    ) -> None:
        """Both writes answer as they would have at the authentication, and change nothing."""
        # GIVEN
        phone = make_phone("iPhone")
        _remove_after_authentication(monkeypatch)
        # WHEN
        if method == "patch":
            response = _patch(phone_client, phone.pk, {"receives_alerts": False})
        else:
            response = phone_client.post("/api/phones/take-alerts")
        # THEN
        assert (response.status_code, response.json()["code"]) == (401, "not_paired")
        phone.refresh_from_db()
        assert phone.receives_alerts is True


@pytest.mark.django_db
class TestRemovePhoneView:
    def test_removes_the_device_and_cuts_its_live(self, admin_phone: Phone, phone_client: Client) -> None:
        """POST /api/phones/{id}/remove answers 204 and asks to cut the live of that device."""
        # GIVEN
        runtime = install_runtime()
        target = make_phone("Target", receives_alerts=False)
        asyncio.run(runtime.live_sessions.tick())
        # WHEN
        response = _remove(phone_client, target.pk)
        asyncio.run(runtime.live_sessions.tick())
        # THEN
        assert response.status_code == 204
        assert not Phone.objects.filter(pk=target.pk).exists()
        # Unknown at the start, the sessions restart go2rtc at the first cut.
        assert runtime.go2rtc.restarts == 1  # pyright: ignore[reportAttributeAccessIssue]

    def test_unknown_device_is_404(self, phone_client: Client) -> None:
        """An identifier that is not a device of the nest is 404."""
        # GIVEN
        install_runtime()
        # WHEN
        response = _remove(phone_client, UNKNOWN_ID)
        # THEN
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"

    def test_refusals_of_the_rules(self, admin_phone: Phone, phone_client: Client) -> None:
        """The last admin device is 409."""
        # GIVEN
        install_runtime()
        # WHEN
        response = _remove(phone_client, admin_phone.pk)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "last_admin_device"

    def test_wrong_codes_then_429(self, admin_phone: Phone) -> None:
        """A member with a wrong code gets 409, then 429 with the time to wait."""
        # GIVEN
        install_runtime()
        Nest.objects.create(name="Test burrow", security_code_hash=make_password("correct-horse"))
        make_phone("Member phone", key="member-key")
        member = Client(headers=SAME_ORIGIN)
        member.cookies[settings.DEVICE_COOKIE_NAME] = "member-key"
        target = make_phone("Target", receives_alerts=False)
        # WHEN
        responses = [_remove(member, target.pk, "wrong-code") for _ in range(6)]
        # THEN
        assert [response.status_code for response in responses] == [409] * 5 + [429]
        assert responses[-1].json()["retry_after_s"] > 0

    def test_a_caller_removed_after_its_authentication_is_401(
        self, admin_phone: Phone, phone_client: Client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A device removed between its authentication and the removal it asks for is not paired."""
        # GIVEN
        install_runtime()
        target = make_phone("Target", receives_alerts=False)
        _remove_after_authentication(monkeypatch)
        # WHEN
        response = _remove(phone_client, target.pk)
        # THEN
        assert response.status_code == 401
        assert response.json()["code"] == "not_paired"


def _remove(client: Client, phone_id: int, security_code: str | None = None) -> Any:  # noqa: ANN401
    body = {"security_code": security_code}
    return client.post(f"/api/phones/{phone_id}/remove", body, content_type="application/json")
