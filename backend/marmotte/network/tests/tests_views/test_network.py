import asyncio
import logging
from collections.abc import Callable
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest
from django.test import AsyncClient

from marmotte.common.boot import BootClock
from marmotte.network.tests.fakes import FakeClock
from marmotte.network.tests.test_watcher import BOX
from marmotte.network.tests.test_watcher import HOME
from marmotte.network.tests.test_watcher import OTHERS
from marmotte.network.tests.test_watcher import PASSWORD
from marmotte.network.tests.test_watcher import Rig
from marmotte.network.utils.nearby import network_id
from marmotte.network.utils.simulated import SimulatedInternetProbe
from marmotte.network.utils.simulated import SimulatedNetworkControl
from marmotte.network.utils.watcher import NetworkWatcher
from marmotte.status.runtime import make_network_watcher
from marmotte.status.tests.fakes import install_runtime

JSON = "application/json"


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    """A watcher on the fake network, installed in the runtime of the web service."""
    rig = Rig(tmp_path)
    plug(rig.watcher)
    return rig


def plug(watcher: NetworkWatcher) -> None:
    """Install a runtime of doubles whose network is ``watcher``."""
    runtime = install_runtime()
    runtime.network = runtime.network_watcher = watcher


def run(scenario: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """Run the requests and the operations they start in one event loop, as the web service does."""

    async def limited() -> None:
        await asyncio.wait_for(scenario(), 10)

    asyncio.run(limited())


async def at_home(rig: Rig) -> None:
    """The Pi joined to HOME, its setup Wi-Fi closed."""
    rig.control.add(HOME, signal=80, saved=True)
    await rig.start()


@pytest.mark.django_db(transaction=True)
class TestGetNetworks:
    def test_is_refused_while_the_network_of_the_pi_is_not_read(
        self, tmp_path: Path, async_phone_client: AsyncClient
    ) -> None:
        """When ``nmcli`` cannot be asked, the saved networks cannot be listed: a refusal, not a crash."""
        # GIVEN
        watcher = make_network_watcher(False, tmp_path, FakeClock())
        plug(watcher)

        async def scenario() -> None:
            await watcher.tick()
            # WHEN
            response: Any = await async_phone_client.get("/api/networks")
            # THEN
            assert response.status_code == 503
            assert response.json()["code"] == "network_unavailable"

        run(scenario)

    def test_lists_the_one_in_use_first_then_by_name(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """The saved networks, the one the Pi is on first, then by name."""
        # GIVEN
        rig.control.save("Zoo")
        rig.control.save("abri")

        async def scenario() -> None:
            await at_home(rig)
            # WHEN
            response: Any = await async_phone_client.get("/api/networks")
            # THEN
            assert response.status_code == 200
            assert response.json() == {
                "saved": [
                    {"id": network_id(HOME), "ssid": HOME, "in_use": True},
                    {"id": network_id("abri"), "ssid": "abri", "in_use": False},
                    {"id": network_id("Zoo"), "ssid": "Zoo", "in_use": False},
                ],
                "setup_open": False,
                "joining": None,
                "last_failure": None,
            }

        run(scenario)

    def test_tells_the_setup_wifi_the_try_and_its_failure(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """While a network is tried its name is given, then why it failed."""
        # GIVEN
        rig.control.add(BOX)

        async def scenario() -> None:
            await rig.open_setup()
            held = rig.control.hold("activate")
            await async_phone_client.post("/api/networks", {"ssid": BOX, "password": "wrong-password"}, JSON)
            await held.entered.wait()
            # WHEN
            during: Any = await async_phone_client.get("/api/networks")
            held.release.set()
            await rig.idle()
            after: Any = await async_phone_client.get("/api/networks")
            # THEN
            assert during.json()["joining"] == BOX
            assert after.json()["setup_open"] is True
            assert after.json()["last_failure"] == {"ssid": BOX, "reason": "wrong_password"}

        run(scenario)


@pytest.mark.django_db(transaction=True)
class TestNearbyScanAndTouch:
    def test_scan_answers_at_once_and_nearby_follows_it(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """The search goes on after the 202; ``scanning`` says so, then the networks are there."""

        async def scenario() -> None:
            await at_home(rig)
            rig.control.add(OTHERS, signal=40)
            held = rig.control.hold("scan")
            # WHEN
            started: Any = await async_phone_client.post("/api/networks/scan")
            await held.entered.wait()
            during: Any = await async_phone_client.get("/api/networks/nearby")
            held.release.set()
            await rig.idle()
            after: Any = await async_phone_client.get("/api/networks/nearby")
            # THEN
            assert started.status_code == 202
            assert during.json()["scanning"] is True
            assert after.json()["scanning"] is False
            assert after.json()["networks"][1] == {
                "id": network_id(OTHERS),
                "ssid": OTHERS,
                "signal": 40,
                "has_5ghz": True,
                "channel": 36,
                "rate": "270 Mbit/s",
                "security": "WPA2",
                "kind": "password",
                "saved": False,
            }

        run(scenario)

    def test_only_a_touch_counts(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """Reading the lists is not a gesture of a parent; the touch is."""

        async def scenario() -> None:
            await at_home(rig)
            rig.clock.uptime_s += 100
            before = rig.watcher._last_touch_s
            # WHEN
            await async_phone_client.get("/api/networks")
            await async_phone_client.get("/api/networks/nearby")
            read = rig.watcher._last_touch_s
            touched: Any = await async_phone_client.post("/api/networks/touch")
            # THEN
            assert read == before
            assert touched.status_code == 204
            assert rig.watcher._last_touch_s == rig.clock.uptime_s

        run(scenario)


@pytest.mark.django_db(transaction=True)
class TestChooseNetwork:
    def test_saves_without_joining_outside_the_setup_wifi(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """The network is saved before the answer, and the password given untouched."""

        async def scenario() -> None:
            await at_home(rig)
            # WHEN
            response: Any = await async_phone_client.post("/api/networks", {"ssid": BOX, "password": PASSWORD}, JSON)
            # THEN
            assert (response.status_code, response.json()) == (202, {"joining": False})
            assert {p.password for p in rig.control.profiles.values() if p.ssid == BOX} == {PASSWORD}

        run(scenario)

    @pytest.mark.parametrize(
        ("case", "status", "code"),
        [
            ("known", 409, "network_known"),
            ("busy", 409, "network_busy"),
            ("before the first round", 503, "network_unavailable"),
            ("refused by the system", 503, "network_unavailable"),
        ],
    )
    def test_refusals(self, rig: Rig, async_phone_client: AsyncClient, case: str, status: int, code: str) -> None:
        """Each refusal of the watcher has its status and its code."""

        async def scenario() -> None:
            if case != "before the first round":
                await at_home(rig)
            body = {"ssid": HOME if case == "known" else BOX, "password": PASSWORD}
            other = None
            if case == "busy":
                # Another choice, stopped half way.
                held = rig.control.hold("create")
                first = asyncio.create_task(async_phone_client.post("/api/networks", body, JSON))
                await held.entered.wait()
                other = held, first
            if case == "refused by the system":
                rig.control.failing.add("create")
            # WHEN
            response: Any = await async_phone_client.post("/api/networks", body, JSON)
            if other:
                other[0].release.set()
                await other[1]
            # THEN
            assert (response.status_code, response.json()["code"]) == (status, code)

        run(scenario)

    @pytest.mark.parametrize(
        ("ssid", "password"),
        [
            ("a" * 32, None),
            ("é" * 16, "a" * 8),
            (BOX, "a" * 63),
            (BOX, "0123456789abcdefABCD" * 3 + "0123"),
            ("📶 l\u2019abri", "        "),
        ],
    )
    def test_accepted_values(self, rig: Rig, async_phone_client: AsyncClient, ssid: str, password: str | None) -> None:
        """The longest and shortest values a network may have are accepted."""

        async def scenario() -> None:
            await at_home(rig)
            # WHEN
            response: Any = await async_phone_client.post("/api/networks", {"ssid": ssid, "password": password}, JSON)
            # THEN
            assert response.status_code == 202

        run(scenario)

    @pytest.mark.parametrize(
        ("ssid", "password"),
        [
            ("", None),
            ("a" * 33, "s3cr3t-pass"),
            ("é" * 17, "s3cr3t-pass"),
            ("a\nb", "s3cr3t-pass"),
            ("a\ud800", "s3cr3t-pass"),
            (BOX, "s3cr3t!"),
            (BOX, ""),
            (BOX, "s3cr3t-" * 10),
            (BOX, "g" * 64),
            (BOX, "s3cr3t\x00pass"),
            (BOX, "s3cr3t\x7fpass"),
            (BOX, "s3cr3t\ud800pass"),
            (BOX, ["s3cr3t-pass"]),
        ],
    )
    def test_a_refused_password_is_not_echoed(
        self,
        rig: Rig,
        async_phone_client: AsyncClient,
        ssid: str,
        password: object,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A value out of the rules is a 422 that says neither the password sent nor writes it in the log."""
        caplog.set_level(logging.DEBUG)

        async def scenario() -> None:
            await at_home(rig)
            rig.control.calls.clear()
            # WHEN
            response: Any = await async_phone_client.post("/api/networks", {"ssid": ssid, "password": password}, JSON)
            # THEN
            assert response.status_code == 422
            assert "s3cr3t" not in response.content.decode() + caplog.text
            assert "g" * 64 not in response.content.decode()
            assert rig.control.names() == []

        run(scenario)

    def test_leaves_the_password_in_no_log_nor_file(
        self, async_phone_client: AsyncClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Saved or tried, on the simulated network of the PC, a password is written nowhere."""
        caplog.set_level(logging.DEBUG)
        clock: BootClock = FakeClock()
        run_dir = tmp_path / "network-run"

        async def in_service() -> bool:
            return False

        watcher = NetworkWatcher(
            SimulatedNetworkControl(run_dir),
            SimulatedInternetProbe(run_dir),
            clock,
            run_dir,
            in_service,
            FakeClock().sleep,
        )
        plug(watcher)

        async def scenario() -> None:
            await watcher.tick()
            while watcher._operation is not None:
                await asyncio.wait({watcher._operation})
            # WHEN
            response: Any = await async_phone_client.post(
                "/api/networks", {"ssid": BOX, "password": "s3cr3t-pass"}, JSON
            )
            listed: Any = await async_phone_client.get("/api/networks")
            # THEN
            assert response.status_code == 202
            assert BOX in listed.content.decode()
            written = [path.read_bytes() for path in run_dir.rglob("*") if path.is_file()]
            assert written
            assert b"s3cr3t" not in b"".join(written) + response.content + listed.content
            assert "s3cr3t" not in caplog.text

        run(scenario)


@pytest.mark.django_db(transaction=True)
class TestNetworkRemoval:
    def test_removes_a_saved_network(self, rig: Rig, async_phone_client: AsyncClient) -> None:
        """A network the Pi is not on is deleted; unknown is 404 and the one in use is refused."""
        # GIVEN
        rig.control.save(BOX)

        async def scenario() -> None:
            await at_home(rig)
            # WHEN
            removed: Any = await async_phone_client.post(f"/api/networks/{network_id(BOX)}/remove")
            unknown: Any = await async_phone_client.post(f"/api/networks/{network_id(BOX)}/remove")
            in_use: Any = await async_phone_client.post(f"/api/networks/{network_id(HOME)}/remove")
            # THEN
            assert removed.status_code == 204
            assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
            assert (in_use.status_code, in_use.json()["code"]) == (409, "network_in_use")
            assert BOX not in {p.ssid for p in rig.control.profiles.values()}

        run(scenario)


@pytest.mark.django_db(transaction=True)
class TestWithoutAWatcher:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/api/networks"),
            ("get", "/api/networks/nearby"),
            ("post", "/api/networks/scan"),
            ("post", "/api/networks/touch"),
            ("post", "/api/networks"),
            ("post", "/api/networks/00/remove"),
        ],
    )
    def test_every_route_says_unavailable(self, async_phone_client: AsyncClient, method: str, path: str) -> None:
        """A runtime without a network watcher answers 503."""
        # GIVEN
        install_runtime()

        async def scenario() -> None:
            # WHEN
            call = getattr(async_phone_client, method)
            response: Any = await (
                call(path, {"ssid": BOX}, JSON) if path == "/api/networks" and method == "post" else call(path)
            )
            # THEN
            assert (response.status_code, response.json()["code"]) == (503, "network_unavailable")

        run(scenario)
