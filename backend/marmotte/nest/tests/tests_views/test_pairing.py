import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client
from pytest_django import Settings

from marmotte.common.enums import NetworkLink
from marmotte.conftest import SAME_ORIGIN
from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.utils.codes import hash_token
from marmotte.nest.utils.label import create_label_code
from marmotte.phones.models import Phone
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import install_runtime

SECURITY_CODE = "test-security-code"


@pytest.fixture
def label_code(settings: Settings, tmp_path: Path) -> str:
    """A label code in a data folder of the test."""
    settings.DATA_DIR = tmp_path
    return create_label_code()


def _create_body(label_code: str, security_code: str = SECURITY_CODE) -> dict[str, str]:
    return {
        "label_code": label_code,
        "nest_name": "Test burrow",
        "security_code": security_code,
        "person_name": "Parent A",
        "device_name": "iPhone",
    }


def _join_body(invitation_code: str = "222222") -> dict[str, str]:
    return {
        "nest_name": "Test burrow",
        "security_code": SECURITY_CODE,
        "invitation_code": invitation_code,
        "device_name": "Tablet",
    }


def _post(client: Client, path: str, body: dict[str, Any], **extra: Any) -> Any:  # noqa: ANN401
    return client.post(path, body, "application/json", headers=SAME_ORIGIN, **extra)


@pytest.mark.django_db
class TestPairingViews:
    def test_says_only_whether_a_nest_exists(self, client: Client) -> None:
        """The public read gives a boolean, never the name."""
        # GIVEN
        install_runtime()
        before = client.get("/api/pairing")
        Nest.objects.create(name="Test burrow", security_code_hash="hash")
        # WHEN
        after = client.get("/api/pairing")
        # THEN
        assert (before.status_code, before.json()) == (200, {"nest_exists": False, "setup_open": False})
        assert (after.status_code, after.json()) == (200, {"nest_exists": True, "setup_open": False})

    def test_says_that_the_setup_wifi_is_open(self, client: Client) -> None:
        """A device that is not paired is told to choose the Wi-Fi first."""
        # GIVEN
        install_runtime(network=FakeProbe(link=NetworkLink.SETUP))
        # WHEN
        response = client.get("/api/pairing")
        # THEN
        assert response.json() == {"nest_exists": False, "setup_open": True}

    def test_create_join_and_recover_set_the_cookie_and_log_no_secret(
        self, label_code: str, settings: Settings, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The three ways in answer 201 with the cookie of a key that opens the API, and write no code in the log."""
        # GIVEN
        caplog.set_level(logging.DEBUG)
        admin = Client()
        # WHEN
        created = _post(admin, "/api/pairing/nest", _create_body(label_code))
        invitation = _post(admin, "/api/nest/invitations", {"person_name": "Parent B"}).json()
        joined = _post(Client(), "/api/pairing/join", _join_body(invitation["code"]))
        recovered = _post(
            Client(),
            "/api/pairing/recover",
            {"label_code": label_code, "security_code": SECURITY_CODE, "device_name": "PC"},
        )
        # THEN
        secrets = [label_code, SECURITY_CODE, invitation["code"]]
        for response in (created, joined, recovered):
            assert response.status_code == 201, response.content
            assert Phone.all_objects.filter(pk=response.json()["phone_id"]).exists()
            assert response.json()["receives_alerts"] is False
            cookie = response.cookies[settings.DEVICE_COOKIE_NAME]
            assert cookie["httponly"]
            assert cookie["samesite"] == "Strict"
            secrets.append(cookie.value)
        assert [secret for secret in secrets if secret in caplog.text] == []

    @pytest.mark.parametrize(
        ("path", "body", "status", "code"),
        [
            ("/api/pairing/nest", _create_body("AAAAAAAAAA"), 409, "pairing_refused"),
            ("/api/pairing/join", _join_body(), 409, "pairing_refused"),
            (
                "/api/pairing/recover",
                {"label_code": "AAAAAAAAAA", "security_code": SECURITY_CODE, "device_name": "PC"},
                409,
                "pairing_refused",
            ),
        ],
    )
    def test_refusals_set_no_cookie(
        self, label_code: str, client: Client, path: str, body: dict[str, str], status: int, code: str
    ) -> None:
        """A refused entry gets no cookie."""
        # WHEN
        response = _post(client, path, body)
        # THEN
        assert (response.status_code, response.json()["code"]) == (status, code)
        assert not response.cookies

    def test_an_existing_nest_is_409(self, label_code: str, client: Client) -> None:
        """A second nest is refused."""
        # GIVEN
        Nest.objects.create(name="Test burrow", security_code_hash="hash")
        # WHEN
        response = _post(client, "/api/pairing/nest", _create_body(label_code))
        # THEN
        assert (response.status_code, response.json()["code"]) == (409, "nest_exists")
        assert not response.cookies

    @pytest.mark.parametrize("security_code", ["1234567", "x" * 129])
    def test_a_security_code_out_of_bounds_is_422(self, label_code: str, client: Client, security_code: str) -> None:
        """7 or 129 characters are refused, without quoting them."""
        # WHEN
        response = _post(client, "/api/pairing/nest", _create_body(label_code, security_code))
        # THEN
        assert response.status_code == 422
        assert security_code not in response.content.decode()
        assert Nest.current() is None

    @pytest.mark.parametrize("name", ["   ", "x" * 41])
    def test_names_have_1_to_40_characters(self, label_code: str, client: Client, name: str) -> None:
        """A blank or too long name is refused."""
        # WHEN
        response = _post(client, "/api/pairing/nest", _create_body(label_code) | {"person_name": name})
        # THEN
        assert response.status_code == 422

    @pytest.mark.parametrize("field", ["nest_name", "person_name", "device_name"])
    @pytest.mark.parametrize("sign", ["\x00", "\n", "\x7f", "\u2028"])
    def test_names_have_no_control_character(self, label_code: str, client: Client, field: str, sign: str) -> None:
        """A name that would break a notification or a log line is refused."""
        # WHEN
        response = _post(client, "/api/pairing/nest", _create_body(label_code) | {field: f"a{sign}b"})
        # THEN
        assert response.status_code == 422
        assert Nest.current() is None

    def test_names_keep_accents_apostrophes_and_emoji(self, label_code: str, client: Client) -> None:
        """What a parent writes in a name is accepted, joined emoji included."""
        # GIVEN
        name = "L'été à Zoë \U0001f469\u200d\U0001f37c"
        # WHEN
        response = _post(client, "/api/pairing/nest", _create_body(label_code) | {"device_name": name})
        # THEN
        assert response.status_code == 201
        assert Phone.objects.get().name == name

    def test_the_sixth_failure_waits_but_not_another_address(self, client: Client) -> None:
        """Five wrong attempts, then 429 with the seconds left, for that address only."""
        # GIVEN
        for _ in range(5):
            assert _post(client, "/api/pairing/join", _join_body()).status_code == 409
        # WHEN
        blocked = _post(client, "/api/pairing/join", _join_body())
        other = _post(client, "/api/pairing/join", _join_body(), REMOTE_ADDR="192.0.2.9")
        # THEN
        assert (blocked.status_code, blocked.json()["code"]) == (429, "too_many_attempts")
        assert 0 < blocked.json()["retry_after_s"] <= 300
        assert not blocked.cookies
        assert other.status_code == 409

    def test_only_wrong_codes_count_and_a_success_forgets_them(self, client: Client) -> None:
        """A full nest counts no attempt, and a success starts the count over."""
        # GIVEN
        Nest.objects.create(name="Test burrow", security_code_hash=make_password(SECURITY_CODE))
        phones = [Phone.objects.create(name=f"Phone {number}") for number in range(5)]
        Invitation.objects.create(
            code_hash=hash_token("333333"),
            expires_at=phones[0].created_at + timedelta(minutes=5),
            inviter=phones[0],
            person_name="Parent B",
        )
        for _ in range(4):
            _post(client, "/api/pairing/join", _join_body())
        sixth = Phone.objects.create(name="Phone 5")
        # WHEN
        full = [_post(client, "/api/pairing/join", _join_body("333333")) for _ in range(3)]
        sixth.delete()
        entered = _post(client, "/api/pairing/join", _join_body("333333"))
        after = [_post(client, "/api/pairing/join", _join_body()).status_code for _ in range(5)]
        # THEN
        assert [response.json()["code"] for response in full] == ["nest_full"] * 3
        assert entered.status_code == 201
        assert after == [409] * 5
