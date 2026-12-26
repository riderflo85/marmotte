import asyncio
from datetime import datetime
from datetime import timedelta
from typing import Any

import pytest
from django.db import OperationalError
from django.db.models import QuerySet
from django.http import HttpResponse
from django.test import AsyncClient
from django.test import Client
from django.test import RequestFactory
from django.utils import timezone
from pytest_django import DjangoAssertNumQueries
from pytest_django import Settings

from marmotte.api import api
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.conftest import ADMIN_KEY
from marmotte.conftest import SAME_ORIGIN
from marmotte.nest.utils.auth import PublicSameOrigin
from marmotte.nest.utils.auth import calling_phone
from marmotte.nest.utils.auth import require_admin
from marmotte.nest.utils.device_key import make_device_key
from marmotte.nest.utils.device_key import set_device_cookie
from marmotte.nest.utils.seen import touch_seen
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.settings import prod
from marmotte.status.tests.fakes import install_runtime

PUBLIC_ROUTES = {
    ("get", "/api/health"),
    ("get", "/api/pairing"),
    ("post", "/api/pairing/nest"),
    ("post", "/api/pairing/join"),
    ("post", "/api/pairing/recover"),
    ("get", "/api/setup-wifi"),
    ("post", "/api/setup-wifi/scan"),
    ("post", "/api/setup-wifi/touch"),
    ("post", "/api/setup-wifi/join"),
}
"""Every operation of the API that answers without a device key, written out: adding one is a decision."""
CROSS_SITE_HEADERS = [{}, {"sec-fetch-site": "same-site"}, {"sec-fetch-site": "cross-site"}]
"""What a request that does not come from the app carries."""
WAIT_TIMEOUT_S = 15.0
"""Longest wait for the first event, in seconds: a failing test does not hang."""


def _operations() -> list[tuple[str, str]]:
    """Every operation of the OpenAPI schema: its method and its path."""
    return [(method, path) for path, methods in api.get_openapi_schema()["paths"].items() for method in methods]


def _url(path: str) -> str:
    """Return ``path`` of the schema with its parameters filled in."""
    url = path.replace("{phone_id}", "1").replace("{network_id}", "00")
    assert "{" not in url, "give this path parameter a value"
    return url


def _get_stream(client: AsyncClient) -> tuple[int, str]:
    """Open the event stream and close it after its first event; give the status and the start of what it sent."""

    async def first_chunk() -> tuple[int, str]:
        response: Any = await client.get("/api/state/events")
        if not response.streaming:
            return response.status_code, response.json()["code"]
        events = aiter(response.streaming_content)
        try:
            chunk = await asyncio.wait_for(anext(events), WAIT_TIMEOUT_S)
        finally:
            await events.aclose()
        return response.status_code, chunk[:6].decode()

    return asyncio.run(first_chunk())


@pytest.mark.django_db
class TestClosedApi:
    @pytest.mark.parametrize(("method", "path"), [op for op in _operations() if op not in PUBLIC_ROUTES])
    def test_every_route_needs_a_key(self, client: Client, method: str, path: str) -> None:
        """Without a cookie, every operation that is not public answers 401 ``not_paired``."""
        # WHEN
        response: Any = client.generic(method.upper(), _url(path), headers=SAME_ORIGIN)
        # THEN
        assert response.status_code == 401
        assert response.json()["code"] == "not_paired"

    def test_the_public_routes_are_the_listed_ones(self, client: Client) -> None:
        """An operation without authentication in the schema is one of the list."""
        # GIVEN
        paths = api.get_openapi_schema()["paths"]
        # WHEN
        public = {
            (method, path)
            for path, methods in paths.items()
            for method, operation in methods.items()
            if not operation.get("security")
        }
        # THEN
        assert public == PUBLIC_ROUTES

    def test_no_operation_is_hidden_from_the_schema(self) -> None:
        """Every operation is in the schema, so that the walks of these tests see it."""
        # GIVEN
        routers = api._get_bound_routers()
        operations = [op for router in routers for view in router.path_operations.values() for op in view.operations]
        # WHEN
        hidden = [op.view_func.__name__ for op in operations if not op.include_in_schema]
        # THEN
        assert operations
        assert hidden == []

    def test_health_answers_without_a_key(self, client: Client) -> None:
        """The health of the web is public."""
        # WHEN
        response = client.get("/api/health")
        # THEN
        assert response.status_code == 200


@pytest.mark.django_db(transaction=True)
class TestDeviceKeyAuth:
    def test_right_key_opens_a_sync_view_and_the_stream(
        self, phone_client: Client, async_phone_client: AsyncClient
    ) -> None:
        """The key of a paired device opens the synchronous views and the asynchronous stream."""
        # GIVEN
        install_runtime()
        # WHEN
        response = phone_client.get("/api/preferences")
        stream = _get_stream(async_phone_client)
        # THEN
        assert response.status_code == 200
        assert stream == (200, "data: ")

    @pytest.mark.parametrize("case", ["unknown", "removed", "empty"])
    def test_other_keys_are_refused_alike(
        self,
        case: str,
        admin_phone: Phone,
        phone_client: Client,
        async_phone_client: AsyncClient,
        settings: Settings,
    ) -> None:
        """An unknown key, the key of a removed device and an empty one get the same 401."""
        # GIVEN
        install_runtime()
        if case == "removed":
            # The hash is kept on purpose: the date of the removal alone must close the door.
            Phone.all_objects.filter(pk=admin_phone.pk).update(revoked_at=timezone.now())
        else:
            key = make_device_key() if case == "unknown" else ""
            phone_client.cookies[settings.DEVICE_COOKIE_NAME] = key
            async_phone_client.cookies[settings.DEVICE_COOKIE_NAME] = key
        # WHEN
        response = phone_client.get("/api/preferences")
        stream = _get_stream(async_phone_client)
        # THEN
        assert response.status_code == 401
        assert response.json() == {
            "code": "not_paired",
            "detail": "This device is not paired.",
            "retry_after_s": None,
            "phone_name": None,
            "suggested_name": None,
        }
        assert stream == (401, "not_paired")


@pytest.mark.django_db
class TestSameOrigin:
    @pytest.mark.parametrize("headers", CROSS_SITE_HEADERS)
    def test_write_from_elsewhere_is_403(self, admin_phone: Phone, settings: Settings, headers: dict) -> None:
        """A write with a good key that does not come from the app is refused and changes nothing."""
        # GIVEN
        client = Client(headers=headers)
        client.cookies[settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
        # WHEN
        response = client.patch(f"/api/phones/{admin_phone.pk}", {"receives_alerts": True}, "application/json")
        # THEN
        assert response.status_code == 403
        assert response.json()["code"] == "cross_site"
        assert Phone.objects.get().receives_alerts is False

    @pytest.mark.parametrize(
        ("method", "path"),
        # The writes of the setup page check ``Origin`` instead (``network/tests/tests_views/test_setup_wifi.py``).
        [op for op in _operations() if op[0] != "get" and not op[1].startswith("/api/setup-wifi")],
    )
    def test_every_write_needs_the_header(
        self, admin_phone: Phone, client: Client, settings: Settings, method: str, path: str
    ) -> None:
        """Every operation other than a read, public ones included, refuses a request that does not say its origin."""
        # GIVEN
        client.cookies[settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
        # WHEN
        response: Any = client.generic(method.upper(), _url(path))
        # THEN
        assert response.status_code == 403
        assert response.json()["code"] == "cross_site"

    def test_read_needs_no_header(self, admin_phone: Phone, client: Client, settings: Settings) -> None:
        """A GET passes without ``Sec-Fetch-Site``."""
        # GIVEN
        client.cookies[settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
        # WHEN
        response = client.get("/api/preferences")
        # THEN
        assert response.status_code == 200

    @pytest.mark.parametrize("headers", CROSS_SITE_HEADERS)
    def test_public_write_from_elsewhere_is_refused(self, rf: RequestFactory, headers: dict) -> None:
        """A public write is refused too when it does not come from the app."""
        # GIVEN
        request = rf.post("/", headers=headers)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            PublicSameOrigin()(request)
        assert refusal.value.code == RefusalCode.CROSS_SITE

    def test_public_write_from_the_app_passes(self, rf: RequestFactory) -> None:
        """A public write of the app needs no key."""
        # WHEN
        passed = PublicSameOrigin()(rf.post("/", headers=SAME_ORIGIN))
        # THEN
        assert passed is True


@pytest.mark.django_db
class TestCallingPhone:
    def test_gives_the_device_of_the_request(self, rf: RequestFactory, admin_phone: Phone) -> None:
        """The device that the authentication found is the calling one."""
        # GIVEN
        request = rf.get("/")
        request.auth = admin_phone  # pyright: ignore[reportAttributeAccessIssue]
        # WHEN / THEN
        assert calling_phone(request) == admin_phone


@pytest.mark.django_db
class TestRequireAdmin:
    def test_admin_passes(self, admin_phone: Phone) -> None:
        """A device of the super admin passes."""
        # WHEN / THEN
        require_admin(admin_phone)

    @pytest.mark.parametrize("member", [True, False])
    def test_others_are_refused(self, member: bool) -> None:
        """A member, or a device without a person, is refused."""
        # GIVEN
        phone = make_phone(person=make_person("Parent B") if member else None)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            require_admin(phone)
        assert refusal.value.code == RefusalCode.ADMIN_ONLY


@pytest.mark.django_db
class TestTouchSeen:
    def _seen(self, phone: Phone, ago: timedelta) -> datetime:
        """Date the last sign of life of ``phone`` to ``ago`` before now, with its absence told; give now."""
        now = timezone.now()
        phone.last_seen_at = now - ago
        phone.absence_notified_at = now
        phone.save()
        return now

    def test_no_write_within_the_hour(
        self, admin_phone: Phone, django_assert_num_queries: DjangoAssertNumQueries
    ) -> None:
        """59 minutes after the last sign of life, nothing is written."""
        # GIVEN
        now = self._seen(admin_phone, timedelta(minutes=59))
        # WHEN / THEN
        with django_assert_num_queries(0):
            touch_seen(admin_phone, now)

    def test_one_write_after_the_hour(
        self, admin_phone: Phone, django_assert_num_queries: DjangoAssertNumQueries
    ) -> None:
        """61 minutes after, one update dates the sign of life and forgets the absence; asking again writes nothing."""
        # GIVEN
        now = self._seen(admin_phone, timedelta(minutes=61))
        # WHEN
        with django_assert_num_queries(1):
            touch_seen(admin_phone, now)
            touch_seen(admin_phone, now)
        # THEN
        written = Phone.objects.get()
        assert written.last_seen_at == now
        assert written.absence_notified_at is None

    def test_parallel_requests_write_once(self, admin_phone: Phone) -> None:
        """Two requests that both loaded the device before either wrote give one write."""
        # GIVEN
        now = self._seen(admin_phone, timedelta(minutes=61))
        first, second = Phone.objects.get(), Phone.objects.get()
        # WHEN
        touch_seen(first, now)
        touch_seen(second, now + timedelta(seconds=1))
        # THEN
        assert Phone.objects.get().last_seen_at == now

    def test_busy_database_does_not_refuse_the_request(
        self,
        phone_client: Client,
        admin_phone: Phone,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A write that fails on a busy database is logged, and the request is answered."""
        # GIVEN
        self._seen(admin_phone, timedelta(hours=2))

        def busy(*args: object, **kwargs: object) -> int:
            raise OperationalError("database is locked")

        monkeypatch.setattr(QuerySet, "update", busy)
        # WHEN
        response = phone_client.get("/api/preferences")
        # THEN
        assert response.status_code == 200
        assert "database is locked" in caplog.text
        assert ADMIN_KEY not in caplog.text

    def test_authenticated_request_is_a_sign_of_life(self, phone_client: Client, admin_phone: Phone) -> None:
        """Any recognised request dates the sign of life."""
        # GIVEN
        now = self._seen(admin_phone, timedelta(days=8))
        # WHEN
        phone_client.get("/api/preferences")
        # THEN
        assert Phone.objects.get().last_seen_at >= now


class TestDeviceKey:
    def test_keys_are_long_and_distinct(self) -> None:
        """A key holds 32 random bytes."""
        # WHEN
        first, second = make_device_key(), make_device_key()
        # THEN
        assert len(first) == 43
        assert first != second

    def test_sets_the_development_cookie(self) -> None:
        """On the PC the cookie has no ``Secure`` nor ``__Host-`` prefix."""
        # GIVEN
        response = HttpResponse()
        # WHEN
        set_device_cookie(response, "k")
        # THEN
        cookie = response.cookies["marmotte-device"]
        assert cookie["secure"] == ""


@pytest.mark.django_db
class TestStateCookie:
    def test_state_sets_the_cookie_again(self, phone_client: Client, settings: Settings) -> None:
        """GET /api/state renews the cookie, with all its attributes."""
        # GIVEN
        install_runtime()
        # WHEN
        response = phone_client.get("/api/state")
        # THEN
        cookie = response.cookies[settings.DEVICE_COOKIE_NAME]
        assert cookie.value == ADMIN_KEY
        assert cookie["max-age"] == 31_536_000
        assert cookie["path"] == "/"
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "Strict"
        assert cookie["domain"] == ""

    def test_production_cookie_is_host_only_and_secure(self, admin_phone: Phone, settings: Settings) -> None:
        """With the settings of production, the cookie is ``__Host-marmotte-device``, ``Secure``, without domain."""
        # GIVEN
        install_runtime()
        settings.DEVICE_COOKIE_NAME = prod.DEVICE_COOKIE_NAME
        settings.DEVICE_COOKIE_SECURE = prod.DEVICE_COOKIE_SECURE
        client = Client()
        client.cookies["__Host-marmotte-device"] = ADMIN_KEY
        # WHEN
        response = client.get("/api/state")
        # THEN
        cookie = response.cookies["__Host-marmotte-device"]
        assert cookie["secure"] is True
        assert cookie["path"] == "/"
        assert cookie["domain"] == ""
