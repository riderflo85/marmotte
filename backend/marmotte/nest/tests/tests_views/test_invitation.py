from typing import Any

import pytest
from django.test import Client
from pytest_django import Settings

from marmotte.nest.models import Invitation
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone


def _post(client: Client, body: dict[str, Any]) -> Any:  # noqa: ANN401
    return client.post("/api/nest/invitations", body, "application/json")


def _person_id(phone: Phone) -> int:
    assert phone.person is not None
    return phone.person.pk


@pytest.mark.django_db
class TestInvitationView:
    def test_gives_the_code_its_life_and_the_address(self, phone_client: Client, settings: Settings) -> None:
        """A paired device gets a code for 300 s and the address of the app."""
        # WHEN
        response = _post(phone_client, {"person_name": "Parent B"})
        # THEN
        assert response.status_code == 201
        assert len(response.json()["code"]) == 6
        assert response.json()["expires_in_s"] == 300
        assert response.json()["app_url"] == settings.APP_URL

    @pytest.mark.parametrize(
        "body",
        [{}, {"person_id": 1, "person_name": "Parent B"}, {"person_name": "Parent B", "replaces_id": 1}],
    )
    def test_needs_a_person_or_a_name(self, phone_client: Client, body: dict[str, Any]) -> None:
        """One of the two, and a replacement only for a known person."""
        # WHEN
        response = _post(phone_client, body)
        # THEN
        assert response.status_code == 422
        assert not Invitation.objects.exists()

    @pytest.mark.parametrize("sign", ["\x00", "\n"])
    def test_the_name_of_a_new_person_has_no_control_character(self, phone_client: Client, sign: str) -> None:
        """The invited name is refused like the others."""
        # WHEN
        response = _post(phone_client, {"person_name": f"Parent{sign}B"})
        # THEN
        assert response.status_code == 422
        assert not Invitation.objects.exists()

    @pytest.mark.parametrize("body", [{"person_id": 999}, {"person_id": "own", "replaces_id": 999}])
    def test_unknown_objects_are_404(self, phone_client: Client, admin_phone: Phone, body: dict[str, Any]) -> None:
        """An unknown person or device is not found."""
        # GIVEN
        if body["person_id"] == "own":
            body = body | {"person_id": _person_id(admin_phone)}
        # WHEN
        response = _post(phone_client, body)
        # THEN
        assert (response.status_code, response.json()["code"]) == (404, "not_found")

    def test_a_taken_name_is_409_with_a_free_one(self, phone_client: Client) -> None:
        """The answer carries the name to offer."""
        # GIVEN
        make_person("Guest")
        # WHEN
        response = _post(phone_client, {"person_name": "  GUEST "})
        # THEN
        assert response.status_code == 409
        assert (response.json()["code"], response.json()["suggested_name"]) == ("name_taken", "GUEST (1)")

    def test_a_member_inviting_under_the_admin_is_403(self, admin_phone: Phone, settings: Settings) -> None:
        """The refusal of the rules gets its status."""
        # GIVEN
        make_phone("Member phone", person=make_person("Parent B"), key="member-key")
        client = Client(headers={"sec-fetch-site": "same-origin"})
        client.cookies[settings.DEVICE_COOKIE_NAME] = "member-key"
        # WHEN
        response = _post(client, {"person_id": _person_id(admin_phone)})
        # THEN
        assert (response.status_code, response.json()["code"]) == (403, "admin_only")
