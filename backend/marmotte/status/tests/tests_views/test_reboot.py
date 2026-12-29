import asyncio
import logging
from typing import Any

import pytest
from django.test import AsyncClient
from django.test import Client

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Service
from marmotte.modes.tests.factories import set_mode_state
from marmotte.phones.models import Phone
from marmotte.status.runtime import WebRuntime
from marmotte.status.runtime import get_runtime
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.utils.systemctl import SystemctlFailed

REBOOT_LOGGER = "marmotte.status.views.reboot"
"""The logger of the view, whose lines the tests read."""


class FakeReboot:
    """A reboot that only counts, fails when the test says so, and waits when the test gives it something to wait."""

    def __init__(self) -> None:
        self.calls = 0
        self.error: BaseException | None = None
        self.entered = asyncio.Event()
        self.release: asyncio.Event | None = None

    async def __call__(self) -> None:
        self.calls += 1
        self.entered.set()
        if self.release is not None:
            await self.release.wait()
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error


@pytest.fixture
def reboot() -> FakeReboot:
    """The reboot of the runtime of the test, whose boot ``b`` is started and where everything works."""
    reboot = FakeReboot()
    runtime = install_runtime(uptime_s=300.0)
    runtime.reboot = reboot
    observe(runtime, 100.0)
    return reboot


@pytest.fixture
def runtime(reboot: FakeReboot) -> WebRuntime:
    """The runtime of ``reboot``."""
    return get_runtime()


def observe(
    runtime: WebRuntime,
    uptime_s: float,
    *,
    detection: bool = True,
    sending: bool = True,
    camera: CameraStatus = CameraStatus.OK,
    mic: MicStatus = MicStatus.OK,
) -> None:
    """One round of the loop of the web, at ``uptime_s``."""
    runtime.failures.observe(
        BootReading("b", uptime_s),
        boot_done=True,
        maintenance=False,
        detection=detection,
        sending=sending,
        camera=camera,
        mic=mic,
    )


def fail(runtime: WebRuntime, **parts: Any) -> None:  # noqa: ANN401
    """Make ``parts`` fail long enough to be told."""
    for at_s in (200.0, 300.0):
        observe(runtime, at_s, **parts)


def post(client: Client) -> Any:  # noqa: ANN401
    """Ask for the reboot."""
    return client.post("/api/reboot")


@pytest.mark.django_db
class TestRebootView:
    @pytest.mark.parametrize("service", [Service.NONE, Service.SIESTE, Service.SILENT])
    @pytest.mark.parametrize(
        "parts", [{"detection": False}, {"sending": False}, {"mic": MicStatus.SILENT}], ids=["detection", "send", "mic"]
    )
    def test_reboots_when_a_part_fails(
        self,
        phone_client: Client,
        reboot: FakeReboot,
        runtime: WebRuntime,
        service: Service,
        parts: dict[str, Any],
    ) -> None:
        """A failed detection, sending or silent micro allows the reboot, in service or not: 202, no body."""
        # GIVEN
        set_mode_state(service)
        fail(runtime, **parts)
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 202
        assert response.content == b""
        assert reboot.calls == 1

    def test_reboots_when_the_detection_is_unstable(
        self, phone_client: Client, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """A detection that keeps failing allows the reboot, even while it works."""
        # GIVEN
        set_mode_state()
        for at_s in (200.0, 220.0, 240.0):
            observe(runtime, at_s, detection=False)
            observe(runtime, at_s + 10)
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 202
        assert reboot.calls == 1

    def test_refused_once_nothing_is_failing(
        self, phone_client: Client, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """A failure that has just ended leaves nothing to repair: 409, nothing run."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)
        observe(runtime, 310.0)
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "reboot_not_needed"
        assert reboot.calls == 0

    @pytest.mark.parametrize(
        "parts", [{"camera": CameraStatus.FAILED}, {"mic": MicStatus.TEST_FAILED}], ids=["camera", "noise test"]
    )
    def test_refused_for_what_a_reboot_does_not_repair(
        self, phone_client: Client, reboot: FakeReboot, runtime: WebRuntime, parts: dict[str, Any]
    ) -> None:
        """Neither the camera alone nor a failed noise test allows the reboot."""
        # GIVEN
        set_mode_state()
        fail(runtime, **parts)
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "reboot_not_needed"
        assert reboot.calls == 0

    def test_refused_in_maintenance(self, phone_client: Client, reboot: FakeReboot, runtime: WebRuntime) -> None:
        """An update is never cut by a reboot, whatever was seen failing before it."""
        # GIVEN
        set_mode_state(maintenance=True)
        fail(runtime, detection=False)
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "maintenance"
        assert reboot.calls == 0

    def test_failed_command_answers_503_and_can_be_tried_again(
        self,
        phone_client: Client,
        reboot: FakeReboot,
        runtime: WebRuntime,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A reboot that systemd refuses answers 503, is logged, and the next request runs it again."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)
        reboot.error = SystemctlFailed("access denied")
        # WHEN
        first = post(phone_client)
        second = post(phone_client)
        # THEN
        assert (first.status_code, second.status_code) == (503, 503)
        assert first.json()["code"] == "reboot_unavailable"
        assert reboot.calls == 2
        errors = [line for level, line in log_lines(caplog, REBOOT_LOGGER) if level == logging.ERROR]
        assert len(errors) == 2
        assert "access denied" in errors[0]

    def test_repeated_request_is_accepted_without_a_second_command(
        self, phone_client: Client, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """Within 60 s of an accepted request, another one is 202 whatever the failures became, and runs nothing."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)
        post(phone_client)
        observe(runtime, 310.0)
        runtime.boot_clock.uptime_s = 359.0  # pyright: ignore[reportAttributeAccessIssue]
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 202
        assert reboot.calls == 1

    @pytest.mark.parametrize(("boot_id", "uptime_s"), [("b", 360.0), ("c", 301.0)], ids=["60 s later", "new boot"])
    def test_a_request_is_forgotten(
        self,
        phone_client: Client,
        reboot: FakeReboot,
        runtime: WebRuntime,
        boot_id: str,
        uptime_s: float,
    ) -> None:
        """After 60 s, or after a new boot, a request is a new one."""
        # GIVEN
        set_mode_state(boot_id=boot_id)
        fail(runtime, detection=False)
        post(phone_client)
        runtime.boot_clock.boot_id = boot_id  # pyright: ignore[reportAttributeAccessIssue]
        runtime.boot_clock.uptime_s = uptime_s  # pyright: ignore[reportAttributeAccessIssue]
        # WHEN
        response = post(phone_client)
        # THEN
        assert response.status_code == 202
        assert reboot.calls == 2

    def test_accepted_request_is_logged_with_the_device_number_only(
        self,
        phone_client: Client,
        admin_phone: Phone,
        reboot: FakeReboot,
        runtime: WebRuntime,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An accepted request writes one warning, which names no one."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)
        # WHEN
        post(phone_client)
        # THEN
        assert log_lines(caplog, REBOOT_LOGGER) == [(logging.WARNING, f"Reboot asked by device {admin_phone.pk}")]


@pytest.mark.django_db(transaction=True)
class TestRebootViewTogether:
    def test_two_requests_at_once_run_one_command(
        self, async_phone_client: AsyncClient, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """Parents who press at the same time all get 202, and systemd is asked once."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)

        async def both() -> list[int]:
            responses = await asyncio.gather(*[async_phone_client.post("/api/reboot") for _ in range(5)])
            return [response.status_code for response in responses]

        # WHEN
        statuses = asyncio.run(both())
        # THEN
        assert statuses == [202] * 5
        assert reboot.calls == 1

    def test_request_during_the_command_runs_nothing(
        self, async_phone_client: AsyncClient, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """A request that arrives while the command runs is accepted without a second command."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)

        async def one_then_the_other() -> int:
            reboot.release = asyncio.Event()
            first = asyncio.ensure_future(async_phone_client.post("/api/reboot"))
            async with asyncio.timeout(5):
                await reboot.entered.wait()
                second = await async_phone_client.post("/api/reboot")
            reboot.release.set()
            await first
            return second.status_code

        # WHEN
        status = asyncio.run(one_then_the_other())
        # THEN
        assert status == 202
        assert reboot.calls == 1

    def test_cancelled_command_can_be_tried_again(
        self, async_phone_client: AsyncClient, reboot: FakeReboot, runtime: WebRuntime
    ) -> None:
        """A phone that leaves while the command runs cancels it: the next request runs it again."""
        # GIVEN
        set_mode_state()
        fail(runtime, detection=False)

        async def cancel_then_ask_again() -> int:
            reboot.release = asyncio.Event()
            first = asyncio.ensure_future(async_phone_client.post("/api/reboot"))
            async with asyncio.timeout(5):
                await reboot.entered.wait()
            first.cancel()
            await asyncio.wait([first])
            reboot.release = None
            return (await async_phone_client.post("/api/reboot")).status_code

        # WHEN
        status = asyncio.run(cancel_then_ask_again())
        # THEN
        assert status == 202
        assert reboot.calls == 2
