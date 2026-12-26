from datetime import UTC
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings as django_settings
from django.test import AsyncClient
from django.test import Client
from pytest_django import Settings

from marmotte.conftest import ADMIN_KEY
from marmotte.conftest import SAME_ORIGIN
from marmotte.naming.utils.certificate import Certificate
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.network.tests.test_watcher import BOX
from marmotte.network.tests.test_watcher import HOME
from marmotte.network.tests.test_watcher import OTHERS
from marmotte.network.tests.test_watcher import PASSWORD
from marmotte.network.tests.test_watcher import Rig
from marmotte.network.tests.tests_views.test_network import JSON
from marmotte.network.tests.tests_views.test_network import at_home
from marmotte.network.tests.tests_views.test_network import plug
from marmotte.network.tests.tests_views.test_network import run
from marmotte.phones.models import Phone
from marmotte.status.runtime import get_runtime
from marmotte.status.tests.fakes import install_runtime

PAGE = {"x-marmotte-setup": "1"}
"""The header nginx adds on the setup Wi-Fi."""
PAGE_WRITE = {**PAGE, "origin": "http://10.42.0.1"}
"""What a write of the setup page carries."""
WRITES = ["/api/setup-wifi/scan", "/api/setup-wifi/touch", "/api/setup-wifi/join"]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    """A watcher on the fake network, installed in the runtime of the web service."""
    rig = Rig(tmp_path)
    plug(rig.watcher)
    return rig


async def send(path: str, headers: dict[str, str]) -> Any:  # noqa: ANN401
    """Post to a write of the page."""
    body = {"ssid": BOX, "password": PASSWORD} if path.endswith("join") else {}
    return await AsyncClient().post(path, body, JSON, headers=headers)


class TestSetupWifiAuth:
    @pytest.mark.parametrize("path", WRITES)
    @pytest.mark.parametrize(
        ("is_open", "headers", "code"),
        [
            (True, {"origin": "http://10.42.0.1"}, "setup_wifi_closed"),
            (True, PAGE_WRITE | {"x-marmotte-setup": "0"}, "setup_wifi_closed"),
            (False, PAGE_WRITE, "setup_wifi_closed"),
            (True, PAGE, "cross_site"),
            (True, PAGE | {"origin": "http://marmotte.example"}, "cross_site"),
            (True, PAGE | SAME_ORIGIN, "cross_site"),
            (True, PAGE_WRITE, None),
        ],
    )
    def test_writes(self, rig: Rig, path: str, is_open: bool, headers: dict[str, str], code: str | None) -> None:
        """A write needs the header of nginx, the open setup Wi-Fi and the origin of the page."""

        async def scenario() -> None:
            await (rig.open_setup() if is_open else at_home(rig))
            rig.control.calls.clear()
            # WHEN
            response = await send(path, headers)
            await rig.idle()
            # THEN
            if code is None:
                assert response.status_code in (202, 204)
            else:
                assert (response.status_code, response.json()["code"]) == (403, code)
                assert rig.control.calls == []

        run(scenario)

    def test_read_needs_no_origin(self, rig: Rig) -> None:
        """The page reads its own address: no ``Origin``, only the header and the open Wi-Fi."""

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            passed: Any = await AsyncClient().get("/api/setup-wifi", headers=PAGE)
            refused: Any = await AsyncClient().get("/api/setup-wifi")
            # THEN
            assert passed.status_code == 200
            assert (refused.status_code, refused.json()["code"]) == (403, "setup_wifi_closed")

        run(scenario)

    @pytest.mark.django_db
    def test_a_device_key_does_not_open_these_routes(self, rig: Rig, admin_phone: Phone) -> None:
        """A paired device is nobody here."""
        # GIVEN
        client = Client(headers=SAME_ORIGIN)
        client.cookies[django_settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
        # WHEN
        response = client.get("/api/setup-wifi")
        # THEN
        assert (response.status_code, response.json()["code"]) == (403, "setup_wifi_closed")

    def test_without_a_watcher(self) -> None:
        """A runtime without a network watcher answers 503."""
        # GIVEN
        install_runtime()
        # WHEN
        response = Client().get("/api/setup-wifi", headers=PAGE)
        # THEN
        assert (response.status_code, response.json()["code"]) == (503, "network_unavailable")


class TestSetupWifi:
    def test_shows_only_nearby_saved_networks(self, rig: Rig, settings: Settings) -> None:
        """A saved network out of range is not shown, and nothing about the nest nor the devices."""
        # GIVEN
        settings.APP_URL = "https://sentinelle.example"
        rig.control.save("Loin")
        rig.control.add(OTHERS, signal=40)
        rig.control.add(HOME, signal=30)

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            response: Any = await AsyncClient().get("/api/setup-wifi", headers=PAGE)
            # THEN
            body = response.json()
            assert [network["ssid"] for network in body.pop("networks")] == [OTHERS, HOME]
            assert body == {
                "scanning": False,
                "joining": None,
                "last_failure": None,
                "app_url": "https://sentinelle.example",
                "certificate_ends_at": None,
            }

        run(scenario)

    def test_gives_the_end_of_the_certificate(self, rig: Rig) -> None:
        """The end of the certificate last read is given, for the clock of the phone to judge."""
        # GIVEN
        end = datetime(2027, 3, 1, tzinfo=UTC)

        async def read() -> Certificate:
            return Certificate(not_before=end - timedelta(days=90), not_after=end)

        watcher = CertificateWatcher(read, rig.clock, now=lambda: end - timedelta(days=60), quiet_s=0)
        get_runtime().certificate_watcher = watcher

        async def scenario() -> None:
            await watcher.tick()
            await rig.open_setup()
            # WHEN
            response: Any = await AsyncClient().get("/api/setup-wifi", headers=PAGE)
            # THEN
            assert response.json()["certificate_ends_at"] == "2027-03-01T00:00:00Z"

        run(scenario)

    def test_join_answers_then_tries(self, rig: Rig) -> None:
        """On the setup Wi-Fi the chosen network is joined, after the answer; a second choice is refused."""
        # GIVEN
        rig.control.add(BOX, PASSWORD)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            # WHEN
            first = await send("/api/setup-wifi/join", PAGE_WRITE)
            await held.entered.wait()
            second = await send("/api/setup-wifi/join", PAGE_WRITE)
            held.release.set()
            await rig.idle()
            # THEN
            assert (first.status_code, first.json()) == (202, {"joining": True})
            assert (second.status_code, second.json()["code"]) == (409, "network_busy")
            assert rig.control.joined == BOX

        run(scenario)

    def test_reading_is_not_a_touch(self, rig: Rig) -> None:
        """Reading the page does not count as a gesture; its touch does."""

        async def scenario() -> None:
            await rig.open_setup()
            rig.clock.uptime_s += 100
            before = rig.watcher._last_touch_s
            # WHEN
            await AsyncClient().get("/api/setup-wifi", headers=PAGE)
            read = rig.watcher._last_touch_s
            await send("/api/setup-wifi/touch", PAGE_WRITE)
            # THEN
            assert read == before
            assert rig.watcher._last_touch_s == rig.clock.uptime_s

        run(scenario)

    def test_a_refused_password_is_not_echoed(self, rig: Rig) -> None:
        """The 422 of the page does not repeat the password either."""

        async def scenario() -> None:
            await rig.open_setup()
            # WHEN
            response: Any = await AsyncClient().post(
                "/api/setup-wifi/join", {"ssid": BOX, "password": "s3cr3t!"}, JSON, headers=PAGE_WRITE
            )
            # THEN
            assert response.status_code == 422
            assert b"s3cr3t" not in response.content

        run(scenario)
