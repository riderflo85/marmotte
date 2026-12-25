from collections.abc import Iterator
from typing import Any

import pytest
from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import make_password
from django.test import Client
from pytest_django import Settings

from marmotte.nest.models import Nest
from marmotte.nest.utils.attempts import limiter
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone

OLD_CODE = "old-security-code"
NEW_CODE = "new-security-code"


@pytest.fixture(autouse=True)
def fresh_limiter() -> Iterator[None]:
    limiter.clear()
    yield
    limiter.clear()


@pytest.fixture
def nest(db: None) -> Nest:
    return Nest.objects.create(name="Test burrow", security_code_hash=make_password(OLD_CODE))


@pytest.fixture
def member_client(settings: Settings, db: None) -> Client:
    """A paired device of a member who is not the super admin."""
    make_phone("Member phone", person=make_person("Parent B"), key="member-key")
    client = Client(headers={"sec-fetch-site": "same-origin"})
    client.cookies[settings.DEVICE_COOKIE_NAME] = "member-key"
    return client


def _patch(client: Client, body: dict[str, Any]) -> Any:  # noqa: ANN401
    return client.patch("/api/nest", body, content_type="application/json")


def _has_code(code: str) -> bool:
    current = Nest.current()
    assert current is not None
    return check_password(code, current.security_code_hash)


@pytest.mark.django_db
class TestNestView:
    def test_gives_the_nest_its_people_and_who_calls(
        self, nest: Nest, phone_client: Client, admin_phone: Phone
    ) -> None:
        """A paired device reads the nest, and which of its people it is."""
        # GIVEN
        member = make_person("Parent B")
        assert admin_phone.person is not None
        # WHEN
        response = phone_client.get("/api/nest")
        # THEN
        assert response.status_code == 200
        assert response.json() == {
            "name": "Test burrow",
            "people": [
                {"id": admin_phone.person.pk, "name": "Parent A", "is_admin": True},
                {"id": member.pk, "name": "Parent B", "is_admin": False},
            ],
            "phone_id": admin_phone.pk,
            "person_id": admin_phone.person.pk,
            "is_admin": True,
        }

    def test_tells_a_member_it_is_not_the_admin(self, nest: Nest, member_client: Client) -> None:
        """A member reads the nest too."""
        # WHEN
        response = member_client.get("/api/nest")
        # THEN
        assert (response.status_code, response.json()["is_admin"]) == (200, False)

    def test_a_member_changes_nothing(self, nest: Nest, member_client: Client) -> None:
        """Only the super admin changes the nest (403), even knowing the security code."""
        # WHEN
        response = _patch(
            member_client, {"name": "Other", "security_code": NEW_CODE, "current_security_code": OLD_CODE}
        )
        # THEN
        assert (response.status_code, response.json()["code"]) == (403, "admin_only")
        nest.refresh_from_db()
        assert nest.name == "Test burrow"
        assert _has_code(OLD_CODE)

    def test_renames_the_nest(self, nest: Nest, phone_client: Client) -> None:
        """The name is stripped, the code stays."""
        # WHEN
        response = _patch(phone_client, {"name": " New burrow "})
        # THEN
        assert (response.status_code, response.json()["name"]) == (200, "New burrow")
        assert _has_code(OLD_CODE)

    @pytest.mark.parametrize("body", [{}, {"name": None}])
    def test_an_empty_patch_changes_nothing(self, nest: Nest, phone_client: Client, body: dict[str, Any]) -> None:
        """Nothing asked, nothing changed."""
        # WHEN
        response = _patch(phone_client, body)
        # THEN
        assert (response.status_code, response.json()["name"]) == (200, "Test burrow")
        assert _has_code(OLD_CODE)

    def test_changes_the_security_code_against_the_current_one(self, nest: Nest, phone_client: Client) -> None:
        """Both fields of one request are applied."""
        # WHEN
        response = _patch(
            phone_client, {"name": "New burrow", "security_code": NEW_CODE, "current_security_code": OLD_CODE}
        )
        # THEN
        assert response.status_code == 200
        assert response.json()["name"] == "New burrow"
        assert _has_code(NEW_CODE)

    def test_a_wrong_current_code_changes_nothing(self, nest: Nest, phone_client: Client) -> None:
        """409, and neither the code nor the name of the same request changes."""
        # WHEN
        response = _patch(
            phone_client, {"name": "Other", "security_code": NEW_CODE, "current_security_code": "wrong-code"}
        )
        # THEN
        assert (response.status_code, response.json()["code"]) == (409, "wrong_security_code")
        nest.refresh_from_db()
        assert nest.name == "Test burrow"
        assert _has_code(OLD_CODE)

    @pytest.mark.parametrize(
        "body",
        [
            {"security_code": NEW_CODE},
            {"security_code": "short", "current_security_code": OLD_CODE},
            {"name": "Bur\nrow"},
            {"name": " "},
        ],
    )
    def test_rejects_an_invalid_request(self, nest: Nest, phone_client: Client, body: dict[str, Any]) -> None:
        """The new code needs the current one; names and codes follow their rules."""
        # WHEN
        response = _patch(phone_client, body)
        # THEN
        assert response.status_code == 422
        nest.refresh_from_db()
        assert nest.name == "Test burrow"
        assert _has_code(OLD_CODE)

    def test_counts_the_wrong_codes_for_the_device(self, nest: Nest, phone_client: Client, admin_phone: Phone) -> None:
        """After 5 wrong codes the device waits, even with the right one; the others are not concerned."""
        # GIVEN
        body = {"security_code": NEW_CODE, "current_security_code": "wrong-code"}
        for _ in range(5):
            assert _patch(phone_client, body).status_code == 409
        # WHEN
        response = _patch(phone_client, body | {"current_security_code": OLD_CODE})
        # THEN
        assert (response.status_code, response.json()["code"]) == (429, "too_many_attempts")
        assert response.json()["retry_after_s"] == 300
        assert _has_code(OLD_CODE)
        limiter.check("phone:0")
        with pytest.raises(Exception, match="too_many_attempts"):
            limiter.check(f"phone:{admin_phone.pk}")
